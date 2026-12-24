import json
import re
from pathlib import Path

import pytest

from helpers import NAMES, FakePrismCentral, exposition, page
from nutscope.network import (
    collect_bgp_routes,
    collect_bgp_sessions,
    collect_controllers,
    collect_gateways,
    collect_ipfix_exporters,
    collect_subnet_usage,
    collect_subnets,
    collect_uplink_bonds,
    collect_virtual_switches,
    collect_vpn_connections,
    controller_metrics,
    subnet_metrics,
    subnet_usage_metrics,
    uplink_bond_metrics,
    virtual_switch_metrics,
)
from nutscope.prism import RequestFailed

REPO = Path(__file__).resolve().parent.parent
A = "00000000-0000-4000-8000-00000000000a"
HOST_1 = "00000000-0000-4000-8000-0000000000c1"
NETWORKING = "/api/networking/v4.2/config"
HOSTS = "/api/clustermgmt/v4.2/config/hosts"
ONE_SUBNET = f"{NETWORKING}/subnets/00000000-0000-4000-8000-0000000000f"
NETWORK = {
    f"{NETWORKING}/subnets": "network_subnets.json",
    f"{NETWORKING}/virtual-switches": "network_virtual_switches.json",
    f"{NETWORKING}/uplink-bonds": "network_uplink_bonds.json",
    HOSTS: "capacity_hosts.json",
    f"{NETWORKING}/controllers": "network_controllers.json",
    f"{NETWORKING}/gateways": "network_empty.json",
    f"{NETWORKING}/vpn-connections": "network_empty.json",
    f"{NETWORKING}/bgp-sessions": "network_empty.json",
    f"{NETWORKING}/ipfix-exporters": "network_ipfix_exporters.json",
    f"{ONE_SUBNET}1": "network_subnet_1.json",
    f"{ONE_SUBNET}4": "network_subnet_4.json",
    f"{ONE_SUBNET}5": "network_subnet_5.json",
}
BGP_SESSION = f"{NETWORKING}/bgp-sessions/00000000-0000-4000-8000-0000000005a"
BGP = {
    f"{NETWORKING}/bgp-sessions": "network_bgp_sessions.json",
    f"{BGP_SESSION}1/bgp-routes": "network_bgp_routes_1.json",
    f"{BGP_SESSION}2/bgp-routes": "network_bgp_routes_2.json",
}
COLLECTORS = (
    collect_subnets,
    collect_subnet_usage,
    collect_virtual_switches,
    collect_uplink_bonds,
    collect_controllers,
    collect_gateways,
    collect_vpn_connections,
    collect_bgp_sessions,
    collect_ipfix_exporters,
)
WITHOUT_CLUSTER = {
    "nutscope_network_controller_info",
    "nutscope_network_controller_up",
    "nutscope_network_controller_service_up",
    "nutscope_network_gateways",
    "nutscope_network_vpn_connections",
    "nutscope_network_bgp_sessions",
    "nutscope_network_ipfix_exporters",
    "nutscope_network_bgp_routes",
}

CLUSTER_A = f'cluster="cluster-a",cluster_ext_id="{A}"'
SUBNET = f'{{{CLUSTER_A},network_id="%s",subnet="%s",type="VLAN"}}'
WITHOUT = 'cluster="",cluster_ext_id="",%s'
SWITCH = f'{{bond_mode="%s",{CLUSTER_A},virtual_switch="%s"}}'


def scrape(collect, answers: dict[str, str | int] = NETWORK) -> str:
    return exposition(collect(FakePrismCentral(answers).client(), NAMES))


def test_each_subnet_is_a_series_with_its_type_and_its_vlan_id():
    output = scrape(collect_subnets)

    assert f"nutscope_network_subnets{SUBNET % (101, 'subnet-example-1')} 1.0" in output
    assert f"nutscope_network_subnets{SUBNET % (104, 'subnet-example-4')} 1.0" in output


def test_two_subnets_with_the_same_name_are_told_apart_by_their_vlan_id():
    output = scrape(collect_subnets)

    assert f"nutscope_network_subnets{SUBNET % (102, 'subnet-example-2')} 1.0" in output
    assert f"nutscope_network_subnets{SUBNET % (103, 'subnet-example-2')} 1.0" in output


def test_two_subnets_with_the_same_name_and_vlan_id_give_one_series_that_counts_them():
    subnet = {"name": "subnet-example-1", "subnetType": "VLAN", "networkId": 101}
    subnet["clusterReference"] = A

    output = exposition(subnet_metrics([subnet, dict(subnet)], NAMES))

    assert f"nutscope_network_subnets{SUBNET % (101, 'subnet-example-1')} 2.0" in output


def test_a_subnet_without_a_cluster_has_empty_cluster_labels():
    output = scrape(collect_subnets)
    overlay = 'cluster="",cluster_ext_id="",network_id="5001",subnet="subnet-example-overlay"'

    assert f'nutscope_network_subnets{{{overlay},type="OVERLAY"}} 1.0' in output


def test_the_address_pools_of_a_subnet_are_counted():
    output = scrape(collect_subnets)

    assert f"nutscope_network_subnet_ip_pools{SUBNET % (101, 'subnet-example-1')} 2.0" in output
    assert "nutscope_network_subnet_ip_pools{" + CLUSTER_A + ',network_id="102"' not in output
    assert "nutscope_network_subnet_ip_pools{" + CLUSTER_A + ',network_id="104"' not in output


def test_a_subnet_without_its_fields_is_still_counted():
    output = exposition(subnet_metrics([{}], NAMES))
    bare = 'cluster="",cluster_ext_id="",network_id="",subnet="",type=""'

    assert f"nutscope_network_subnets{{{bare}}} 1.0" in output
    assert "nutscope_network_subnet_ip_pools{" not in output


def test_each_virtual_switch_is_reported_by_name_with_its_mtu_and_bond_mode():
    output = scrape(collect_virtual_switches)
    name = "nutscope_network_virtual_switch_mtu"

    assert f"{name}{SWITCH % ('BALANCE_TCP', 'vs-example-0')} 1500.0" in output
    assert f"{name}{SWITCH % ('ACTIVE_BACKUP', 'vs-example-1')} 9000.0" in output


def test_a_deployment_error_of_a_virtual_switch_is_1_or_0():
    output = scrape(collect_virtual_switches)
    name = "nutscope_network_virtual_switch_deployment_error"

    assert f"{name}{SWITCH % ('BALANCE_TCP', 'vs-example-0')} 0.0" in output
    assert f"{name}{SWITCH % ('ACTIVE_BACKUP', 'vs-example-1')} 1.0" in output


def test_a_virtual_switch_without_a_field_gives_no_series_for_it():
    output = scrape(collect_virtual_switches)
    name = "nutscope_network_virtual_switch_update_in_progress"

    assert f"{name}{SWITCH % ('BALANCE_TCP', 'vs-example-0')} 0.0" in output
    assert f"{name}{SWITCH % ('ACTIVE_BACKUP', 'vs-example-1')}" not in output

    bare = virtual_switch_metrics([{"name": "vs-example-0", "clusters": [{"extId": A}]}], NAMES)

    assert all(metric.samples == [] for metric in bare)


def test_a_virtual_switch_listed_twice_for_a_cluster_gives_one_series():
    switch = {"name": "vs-example-0", "bondMode": "NONE", "mtu": 1500, "clusters": [{"extId": A}]}

    mtu = virtual_switch_metrics([switch, dict(switch, mtu=9000)], NAMES)[0]

    assert [sample.value for sample in mtu.samples] == [1500]


def test_each_uplink_bond_is_a_series_with_the_name_of_its_host():
    output = scrape(collect_uplink_bonds)
    info = f'nutscope_network_uplink_bond_info{{bond="%s",{CLUSTER_A},host="%s",'

    tcp = 'lacp_status="NEGOTIATED",type="BALANCE_TCP",virtual_switch="vs-example-0"} 1.0'
    backup = 'lacp_status="NIL",type="ACTIVE_BACKUP",virtual_switch="vs-example-1"} 1.0'
    assert info % ("bond-example-0", "host-1") + tcp in output
    assert info % ("bond-example-0", "host-2") + tcp in output
    assert info % ("bond-example-1", "host-1") + backup in output


def test_the_nics_of_an_uplink_bond_are_counted():
    output = scrape(collect_uplink_bonds)

    bond = f'{{bond="bond-example-0",{CLUSTER_A},host="host-2"}}'
    assert f"nutscope_network_uplink_bond_nics{bond} 2.0" in output


def test_a_host_without_a_known_name_is_shown_by_its_identifier():
    bond = {"name": "bond-example-0", "clusterReference": A, "hostReference": HOST_1}

    output = exposition(uplink_bond_metrics([bond], {}, NAMES))

    assert f'host="{HOST_1}"' in output


def test_an_uplink_bond_without_a_nic_list_has_no_nic_count():
    info, nics = uplink_bond_metrics([{"name": "bond-example-0"}], {}, NAMES)

    assert [sample.value for sample in info.samples] == [1]
    assert nics.samples == []


def test_two_uplink_bonds_of_a_host_with_the_same_name_give_one_series():
    bond = {"name": "bond-example-0", "hostReference": HOST_1, "hostNicReferences": ["a", "b"]}
    other = dict(bond, type="ACTIVE_BACKUP", hostNicReferences=["a", "b", "c"])

    info, nics = uplink_bond_metrics([bond, other], {HOST_1: "host-1"}, NAMES)

    assert len(info.samples) == 1
    assert [sample.value for sample in nics.samples] == [2]


def test_the_hosts_list_is_read_for_the_names_of_the_hosts():
    server = FakePrismCentral(NETWORK)

    collect_uplink_bonds(server.client(), NAMES)

    assert server.asked == [
        f"{NETWORKING}/uplink-bonds?$page=0&$limit=100",
        f"{HOSTS}?$page=0&$limit=100",
    ]


def test_the_version_of_the_network_controller_is_a_label():
    output = scrape(collect_controllers)

    assert 'nutscope_network_controller_info{version="1.0.0"} 1.0' in output


def test_a_network_controller_is_up_only_with_the_status_up():
    assert "nutscope_network_controller_up 0.0" in scrape(collect_controllers)

    for status, value in (("UP", 1), ("DOWN", 0)):
        up = controller_metrics([{"controllerStatus": status}], NAMES)[1]

        assert [sample.value for sample in up.samples] == [value]


def test_no_network_controller_gives_no_series():
    metrics = collect_controllers(
        FakePrismCentral({f"{NETWORKING}/controllers": "network_empty.json"}).client(), NAMES
    )

    assert len(metrics) == 5
    assert all(metric.samples == [] for metric in metrics)


def test_each_service_of_the_network_controller_is_up_or_not():
    output = scrape(collect_controllers)
    name = "nutscope_network_controller_service_up"

    assert f'{name}{{service="CONFIGURATION_DATABASE"}} 1.0' in output
    assert f'{name}{{service="CORE_SERVICE"}} 0.0' in output


def test_the_connection_of_the_network_controller_to_each_cluster_is_reported():
    output = scrape(collect_controllers)

    assert f"nutscope_network_controller_cluster_connected{{{CLUSTER_A}}} 1.0" in output

    down = {"controllerHealth": {"clusters": [{"clusterExtId": A, "connectionStatus": "DOWN"}]}}

    assert f"nutscope_network_controller_cluster_connected{{{CLUSTER_A}}} 0.0" in exposition(
        controller_metrics([down], NAMES)
    )


def test_the_services_on_the_hosts_that_are_not_up_are_counted_per_cluster():
    output = scrape(collect_controllers)

    assert f"nutscope_network_controller_node_services_down{{{CLUSTER_A}}} 1.0" in output


def test_hosts_whose_services_are_all_up_give_a_count_of_0():
    up = {"nodeServices": [{"service": "CONTROL_PLANE_AGENT", "state": "UP"}]}
    health = {"clusters": [{"clusterExtId": A, "nodes": [up, up]}]}

    down = controller_metrics([{"controllerHealth": health}], NAMES)[4]

    assert [sample.value for sample in down.samples] == [0]


def test_a_state_that_the_answer_lacks_gives_no_series_and_is_not_counted_as_down():
    cluster = {"clusterExtId": A, "nodes": [{"nodeServices": [{"service": "x"}]}]}
    health = {"sharedServices": [{"service": "CORE_SERVICE"}], "clusters": [cluster]}

    info, up, service_up, connected, down = controller_metrics(
        [{"controllerHealth": health}], NAMES
    )

    assert [sample.value for sample in info.samples] == [1]
    assert up.samples == service_up.samples == connected.samples == []
    assert [sample.value for sample in down.samples] == [0]


def test_a_cluster_without_a_host_list_has_no_count_of_services():
    health = {"clusters": [{"clusterExtId": A, "connectionStatus": "UP"}]}

    down = controller_metrics([{"controllerHealth": health}], NAMES)[4]

    assert down.samples == []


def test_only_the_first_network_controller_is_read():
    up = controller_metrics([{"controllerStatus": "UP"}, {"controllerStatus": "DOWN"}], NAMES)[1]

    assert [sample.value for sample in up.samples] == [1]


def test_undocumented_fields_say_so_in_their_help_text():
    output = scrape(collect_controllers) + scrape(collect_uplink_bonds)
    helps = re.findall(r"^# HELP (\w+) (.*)$", output, re.M)
    undocumented = {name for name, text in helps if "ot in the published specification." in text}

    assert undocumented == {
        "nutscope_network_controller_service_up",
        "nutscope_network_controller_cluster_connected",
        "nutscope_network_controller_node_services_down",
        "nutscope_network_uplink_bond_info",
    }


def test_an_empty_list_is_reported_as_0():
    counted = {
        collect_gateways: "nutscope_network_gateways",
        collect_vpn_connections: "nutscope_network_vpn_connections",
        collect_bgp_sessions: "nutscope_network_bgp_sessions",
    }
    for collect, name in counted.items():
        assert f"{name} 0.0" in scrape(collect)


def test_the_lists_without_a_measured_shape_are_only_counted():
    two = "network_virtual_switches.json"

    for collect, path in (
        (collect_gateways, "gateways"),
        (collect_vpn_connections, "vpn-connections"),
        (collect_bgp_sessions, "bgp-sessions"),
    ):
        metrics = collect(FakePrismCentral({f"{NETWORKING}/{path}": two}).client(), NAMES)

        assert len(metrics) == 1
        assert [sample.value for sample in metrics[0].samples] == [2]


def test_the_ipfix_exporters_are_counted():
    output = scrape(collect_ipfix_exporters)

    assert "nutscope_network_ipfix_exporters 1.0" in output
    assert "Source: networking ipfix-exporters, one per entry." in output
    empty = NETWORK | {f"{NETWORKING}/ipfix-exporters": "network_empty.json"}
    assert "nutscope_network_ipfix_exporters 0.0" in scrape(collect_ipfix_exporters, empty)


def test_nothing_about_an_ipfix_exporter_but_its_existence_is_published():
    output = scrape(collect_ipfix_exporters)

    for word in ("exporter-a", "TLS_TCP", "4739", "{"):
        assert word not in output
    assert "collectorIp" not in (REPO / "tests/fixtures/network_ipfix_exporters.json").read_text()


def test_each_list_costs_one_request():
    server = FakePrismCentral(NETWORK)

    for collect in COLLECTORS:
        if collect is not collect_subnet_usage:
            collect(server.client(), NAMES)

    lists = [path for path in NETWORK if not path.startswith(ONE_SUBNET)]
    assert server.asked == [f"{path}?$page=0&$limit=100" for path in lists]


def test_the_help_text_names_the_field():
    assert "Source: networking virtual-switches, hasDeploymentError." in scrape(
        collect_virtual_switches
    )
    assert "Source: networking gateways, one per entry." in scrape(collect_gateways)


def test_no_label_carries_an_address_or_an_identifier_other_than_the_one_of_the_cluster():
    output = "".join(scrape(collect) for collect in COLLECTORS)

    assert "192.0.2." not in output
    assert set(re.findall(r"[0-9a-f]{8}-[0-9a-f-]{27}", output)) == {A}


def everything() -> str:
    routes = exposition(collect_bgp_routes(FakePrismCentral(NETWORK | BGP).client(), NAMES))
    return "".join(scrape(collect) for collect in COLLECTORS) + routes


def test_the_dashboard_and_the_alerts_use_only_metrics_that_are_exposed():
    exposed = set(re.findall(r"^(nutscope_\w+)", everything(), re.M))
    used = set()
    for path in ("dashboards/network.json", "alerts/network.yaml"):
        used |= set(re.findall(r"nutscope_network_\w+", (REPO / path).read_text()))

    assert used
    assert used <= exposed


def test_every_metric_is_on_a_panel_of_the_dashboard():
    exposed = set(re.findall(r"^(nutscope_\w+)", everything(), re.M))
    dashboard = (REPO / "dashboards/network.json").read_text()

    assert exposed <= set(re.findall(r"nutscope_network_\w+", dashboard))


def test_every_query_on_a_metric_of_a_cluster_filters_by_cluster():
    exposed = set(re.findall(r"^(nutscope_\w+)", everything(), re.M))
    dashboard = json.loads((REPO / "dashboards/network.json").read_text())

    assert exposed > WITHOUT_CLUSTER
    assert "cluster" in [variable["name"] for variable in dashboard["templating"]["list"]]
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            metrics = re.findall(r"nutscope_network_\w+", target["expr"])
            assert metrics, panel["title"]
            for metric in set(metrics) - WITHOUT_CLUSTER:
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]


def test_the_addresses_of_a_subnet_are_read_from_the_answer_about_that_subnet():
    output = scrape(collect_subnet_usage)

    one = SUBNET % ("101", "subnet-example-1")
    assert f"nutscope_network_subnet_assigned_ips{one} 12.0" in output
    assert f"nutscope_network_subnet_free_ips{one} 242.0" in output


def test_the_pools_of_a_subnet_are_added_up():
    output = scrape(collect_subnet_usage)

    one = SUBNET % ("101", "subnet-example-1")
    assert f"nutscope_network_subnet_pool_ips{one} 50.0" in output
    assert f"nutscope_network_subnet_pool_free_ips{one} 5.0" in output


def test_a_subnet_without_a_pool_has_no_pool_figures():
    output = scrape(collect_subnet_usage)

    four = SUBNET % ("104", "subnet-example-4")
    assert f"nutscope_network_subnet_assigned_ips{four} 3.0" in output
    assert f"nutscope_network_subnet_pool_ips{four}" not in output


def test_a_subnet_without_usage_gives_no_series():
    output = exposition(subnet_usage_metrics([{"name": "bare"}], NAMES))

    assert "bare" not in output


def test_only_subnets_with_an_ip_configuration_are_asked_for_one_by_one():
    server = FakePrismCentral(NETWORK)

    collect_subnet_usage(server.client(), NAMES)

    assert server.asked == [
        f"{NETWORKING}/subnets?$page=0&$limit=100",
        f"{ONE_SUBNET}1",
        f"{ONE_SUBNET}4",
        f"{ONE_SUBNET}5",
    ]


def test_a_pool_without_a_free_address_is_a_series_with_the_value_0():
    output = scrape(collect_subnet_usage)

    overlay = 'network_id="5001",subnet="subnet-example-overlay",type="OVERLAY"}'
    assert f"nutscope_network_subnet_pool_free_ips{{{WITHOUT % overlay} 0.0" in output


def test_a_pool_that_lacks_a_figure_is_not_counted_as_0():
    subnet = {"name": "bare", "ipUsage": {"ipPoolUsages": [{"numTotalIPs": 10}]}}

    output = exposition(subnet_usage_metrics([subnet], NAMES))

    assert "nutscope_network_subnet_pool_ips{" in output
    assert "nutscope_network_subnet_pool_free_ips{" not in output


def test_one_subnet_that_does_not_answer_fails_the_collector():
    server = FakePrismCentral(NETWORK | {f"{ONE_SUBNET}4": 404})

    with pytest.raises(RequestFailed):
        collect_subnet_usage(server.client(), NAMES)


def test_bgp_routes_are_counted_per_type_over_the_sessions():
    output = scrape(collect_bgp_routes, NETWORK | BGP)

    assert 'nutscope_network_bgp_routes{type="ADVERTISED"} 3.0' in output
    assert 'nutscope_network_bgp_routes{type="RECEIVED"} 1.0' in output
    assert "192.0.2." not in output
    assert "00000000-0000-4000-8000" not in output


def test_the_bgp_routes_cost_one_request_per_session_and_share_the_list_of_sessions():
    server = FakePrismCentral(NETWORK | BGP)
    client = server.client()

    collect_bgp_sessions(client, NAMES)
    collect_bgp_routes(client, NAMES)

    paging = "?$page=0&$limit=100"
    assert server.asked == [
        f"{NETWORKING}/bgp-sessions{paging}",
        f"{BGP_SESSION}1/bgp-routes{paging}",
        f"{BGP_SESSION}2/bgp-routes{paging}",
    ]


def test_no_bgp_session_gives_no_series_and_asks_for_no_routes():
    server = FakePrismCentral(NETWORK)

    output = exposition(collect_bgp_routes(server.client(), NAMES))

    assert "nutscope_network_bgp_routes{" not in output
    assert server.asked == [f"{NETWORKING}/bgp-sessions?$page=0&$limit=100"]


def test_one_bgp_session_that_does_not_answer_fails_the_collector():
    server = FakePrismCentral(NETWORK | BGP | {f"{BGP_SESSION}2/bgp-routes": 500})

    with pytest.raises(RequestFailed):
        collect_bgp_routes(server.client(), NAMES)


def test_a_refused_list_of_bgp_sessions_fails_the_bgp_routes():
    server = FakePrismCentral(NETWORK | {f"{NETWORKING}/bgp-sessions": 403})

    with pytest.raises(RequestFailed):
        collect_bgp_routes(server.client(), NAMES)


def test_a_bgp_session_without_an_identifier_is_not_asked_for_its_routes():
    class Bare(FakePrismCentral):
        def __call__(self, request):
            self.asked.append(request.selector)
            return page([{}], 1)

    server = Bare({})

    output = exposition(collect_bgp_routes(server.client(), NAMES))

    assert "nutscope_network_bgp_routes{" not in output
    assert server.asked == [f"{NETWORKING}/bgp-sessions?$page=0&$limit=100"]
