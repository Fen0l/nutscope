import json
import re
from pathlib import Path

import pytest

from helpers import EVERYTHING, FakePrismCentral, exposition, fixture, page
from nutscope import flow
from nutscope.app import refresh
from nutscope.prism import CredentialRejected, Reply, RequestFailed

REPO = Path(__file__).parent.parent
PC = 'pc=~"$pc"'
ROUTE_TABLE = f"{flow.ROUTE_TABLES}/00000000-0000-4000-8000-000000000b0"
GROUPS_AND_ROUTES = {
    flow.ROUTE_TABLES: "flow_route_tables.json",
    f"{ROUTE_TABLE}1/routes": "flow_routes_1.json",
    f"{ROUTE_TABLE}2/routes": "flow_routes_2.json",
    f"{ROUTE_TABLE}3/routes": "flow_routes_3.json",
    flow.ADDRESS_GROUPS: "flow_address_groups.json",
    flow.ENTITY_GROUPS: "flow_entity_groups.json",
}


def items(name: str) -> list[dict]:
    return json.loads(fixture(name))["data"]


def collected(server: FakePrismCentral, collect) -> str:
    return exposition(collect(server.client(), {}))


def test_security_policies_are_counted_per_type_and_state():
    output = collected(FakePrismCentral(dict(EVERYTHING)), flow.collect_security_policies)

    assert "nutscope_flow_network_security_enabled 1.0" in output
    series = "nutscope_flow_security_policies"
    assert f'{series}{{state="ENFORCE",system_defined="false",type="APPLICATION"}} 2.0' in output
    assert 'state="MONITOR",system_defined="true",type="QUARANTINE"} 1.0' in output
    assert "nutscope_flow_security_policies_with_hitlog 2.0" in output


class FlowNotEnabled(FakePrismCentral):
    def __call__(self, request) -> Reply:
        if request.selector.startswith(flow.POLICIES):
            self.asked.append(request.selector)
            return Reply(403, {}, fixture("flow_not_enabled.json"), 0.0)
        return super().__call__(request)


def test_flow_not_enabled_is_a_figure_and_not_a_failing_collector():
    output = exposition(refresh(FlowNotEnabled(dict(EVERYTHING)).client()))

    assert "nutscope_flow_network_security_enabled 0.0" in output
    assert 'nutscope_collector_success{collector="flow_security_policies"} 1.0' in output
    assert "nutscope_flow_security_policies{" not in output


def test_another_403_on_the_policies_still_fails_the_collector():
    output = exposition(refresh(FakePrismCentral(EVERYTHING | {flow.POLICIES: 403}).client()))

    assert 'nutscope_collector_success{collector="flow_security_policies"} 0.0' in output
    assert "nutscope_flow_network_security_enabled" not in output


def test_a_vpc_shows_its_type_its_external_subnets_and_its_gateways():
    output = exposition(flow.vpc_metrics(items("flow_vpcs.json")))

    assert 'nutscope_flow_vpc_info{type="TRANSIT",vpc="transit"} 1.0' in output
    assert 'nutscope_flow_vpc_external_subnets{vpc="vpc-lab"} 0.0' in output
    assert 'nutscope_flow_vpc_active_gateways{vpc="transit"} 3.0' in output


def test_two_vpcs_with_one_name_are_told_apart():
    vpcs = [{"extId": "id-1", "name": "same"}, {"extId": "id-2", "name": "same"}]

    output = exposition(flow.vpc_metrics(vpcs))

    assert 'vpc="same id-1"' in output
    assert 'vpc="same id-2"' in output


def test_floating_ips_are_counted_per_status_without_any_address():
    output = exposition(flow.floating_ip_metrics(items("flow_floating_ips.json")))

    assert 'nutscope_flow_floating_ips{status="ASSOCIATED_TO_VNIC"} 3.0' in output
    assert 'nutscope_flow_floating_ips{status="NOT_ASSOCIATED"} 2.0' in output


def test_routing_policies_are_counted_per_vpc_by_name():
    output = collected(FakePrismCentral(dict(EVERYTHING)), flow.collect_routing_policies)

    assert 'nutscope_flow_routing_policies{vpc="vpc-prod"} 3.0' in output
    assert (
        'nutscope_flow_routing_policies{vpc="00000000-0000-4000-8000-0000000008ff"} 1.0' in output
    )


def test_routing_policies_and_vpcs_share_one_reading_of_the_vpcs():
    server = FakePrismCentral(dict(EVERYTHING))
    client = server.client()

    flow.collect_vpcs(client, {})
    flow.collect_routing_policies(client, {})

    assert sum(1 for asked in server.asked if asked.startswith(flow.VPCS)) == 1


def test_a_layer2_stretch_counts_its_remote_interfaces_per_state():
    output = exposition(flow.layer2_stretch_metrics(items("flow_layer2_stretches.json")))

    series = "nutscope_flow_layer2_stretch_remote_interfaces"
    assert f'{series}{{connection_type="VXLAN",state="UP",stretch="stretch-prod"}} 2.0' in output
    assert f'{series}{{connection_type="VXLAN",state="DOWN",stretch="stretch-prod"}} 1.0' in output


def exposed_metrics() -> set[str]:
    output = exposition(refresh(FakePrismCentral(dict(EVERYTHING)).client()))
    return set(re.findall(r"^# TYPE (nutscope_flow_\w+)", output, re.M))


def test_every_metric_is_on_a_panel_of_the_dashboard():
    dashboard = (REPO / "dashboards/flow.json").read_text()

    assert exposed_metrics() <= set(re.findall(r"nutscope_flow_\w+", dashboard))


def test_every_query_of_the_dashboard_filters_on_the_prism_central():
    dashboard = json.loads((REPO / "dashboards/flow.json").read_text())

    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            for selector in re.findall(r"nutscope_\w+\{[^}]*\}", target["expr"]):
                assert PC in selector, panel["title"]


def test_the_alert_rules_use_only_metrics_that_are_exposed():
    rules = (REPO / "alerts/flow.yaml").read_text()

    assert set(re.findall(r"nutscope_flow_\w+", rules)) <= exposed_metrics()


def with_groups_and_routes(answers: dict | None = None) -> FakePrismCentral:
    return FakePrismCentral(EVERYTHING | GROUPS_AND_ROUTES | (answers or {}))


def test_routes_are_counted_per_vpc_by_name_type_and_whether_they_are_active():
    output = collected(with_groups_and_routes(), flow.collect_routes)

    series = "nutscope_flow_vpc_routes"
    assert f'{series}{{active="true",type="LOCAL",vpc="vpc-prod"}} 2.0' in output
    assert f'{series}{{active="true",type="STATIC",vpc="vpc-prod"}} 1.0' in output
    assert f'{series}{{active="false",type="STATIC",vpc="vpc-prod"}} 1.0' in output
    assert f'{series}{{active="true",type="LOCAL",vpc="transit"}} 1.0' in output
    assert "nutscope_flow_route_tables 3.0" in output


def test_a_route_that_does_not_say_whether_it_is_active_is_not_counted():
    routes = [{"vpcReference": "id-1", "routeType": "STATIC"}]

    output = exposition(flow.route_metrics([{}], routes, []))

    assert "nutscope_flow_vpc_routes{" not in output


def test_the_routes_of_a_vpc_that_is_not_listed_are_shown_by_its_identifier():
    output = collected(with_groups_and_routes(), flow.collect_routes)

    unknown = 'vpc="00000000-0000-4000-8000-0000000008ff"'
    assert f'nutscope_flow_vpc_routes{{active="true",type="STATIC",{unknown}}} 1.0' in output


def test_no_address_of_a_route_is_in_a_label():
    output = collected(with_groups_and_routes(), flow.collect_routes)

    assert "192.0.2." not in output
    assert "subnet-example" not in output


def test_the_routes_cost_one_request_per_route_table_after_the_two_lists():
    server = with_groups_and_routes()

    flow.collect_routes(server.client(), {})

    paging = "?$page=0&$limit=100"
    assert server.asked == [
        flow.ROUTE_TABLES + paging,
        f"{ROUTE_TABLE}1/routes{paging}",
        f"{ROUTE_TABLE}2/routes{paging}",
        f"{ROUTE_TABLE}3/routes{paging}",
        flow.VPCS + paging,
    ]


def test_no_route_table_gives_a_count_of_0_and_asks_for_no_routes():
    server = with_groups_and_routes({flow.ROUTE_TABLES: "network_empty.json"})

    output = collected(server, flow.collect_routes)

    assert "nutscope_flow_route_tables 0.0" in output
    assert "nutscope_flow_vpc_routes{" not in output
    assert not [asked for asked in server.asked if "/routes" in asked]


def test_one_route_table_that_does_not_answer_fails_the_collector():
    server = with_groups_and_routes({f"{ROUTE_TABLE}2/routes": 500})

    with pytest.raises(RequestFailed):
        flow.collect_routes(server.client(), {})


def test_a_refused_list_of_route_tables_fails_the_collector():
    server = with_groups_and_routes({flow.ROUTE_TABLES: 403})

    with pytest.raises(RequestFailed):
        flow.collect_routes(server.client(), {})


def test_a_route_table_without_an_identifier_is_counted_and_not_asked_for_its_routes():
    class Bare(FakePrismCentral):
        def __call__(self, request) -> Reply:
            if request.selector.split("?")[0] == flow.ROUTE_TABLES:
                self.asked.append(request.selector)
                return page([{"vpcReference": "00000000-0000-4000-8000-000000000801"}], 1)
            return super().__call__(request)

    server = Bare(dict(EVERYTHING))

    output = collected(server, flow.collect_routes)

    assert "nutscope_flow_route_tables 1.0" in output
    assert not [asked for asked in server.asked if "/routes" in asked]


def test_a_route_that_names_no_vpc_has_an_empty_vpc():
    routes = [{"routeType": "STATIC", "isActive": True}]

    output = exposition(flow.route_metrics([{}], routes, []))

    assert 'nutscope_flow_vpc_routes{active="true",type="STATIC",vpc=""} 1.0' in output


def test_address_groups_are_counted_with_those_a_policy_refers_to():
    output = collected(with_groups_and_routes(), flow.collect_address_groups)

    assert "nutscope_flow_address_groups 4.0" in output
    assert "nutscope_flow_address_groups_in_policies 3.0" in output
    assert "addresses-" not in output
    assert "192.0.2." not in output


def test_entity_groups_are_counted_with_those_a_policy_refers_to():
    output = collected(with_groups_and_routes(), flow.collect_entity_groups)

    assert "nutscope_flow_entity_groups 3.0" in output
    assert "nutscope_flow_entity_groups_in_policies 2.0" in output


def test_each_kind_of_group_costs_one_request():
    server = with_groups_and_routes()
    client = server.client()

    flow.collect_address_groups(client, {})
    flow.collect_entity_groups(client, {})

    paging = "?$page=0&$limit=100"
    assert server.asked == [flow.ADDRESS_GROUPS + paging, flow.ENTITY_GROUPS + paging]


def test_no_group_is_a_count_of_0():
    empty = {flow.ADDRESS_GROUPS: "network_empty.json", flow.ENTITY_GROUPS: "network_empty.json"}
    server = with_groups_and_routes(empty)

    assert "nutscope_flow_address_groups 0.0" in collected(server, flow.collect_address_groups)
    output = collected(server, flow.collect_entity_groups)
    assert "nutscope_flow_entity_groups 0.0" in output
    assert "nutscope_flow_entity_groups_in_policies 0.0" in output


class GroupsNotEnabled(FakePrismCentral):
    def __call__(self, request) -> Reply:
        if request.selector.startswith((flow.ADDRESS_GROUPS, flow.ENTITY_GROUPS)):
            self.asked.append(request.selector)
            return Reply(403, {}, fixture("flow_not_enabled.json"), 0.0)
        return super().__call__(request)


def test_groups_give_no_series_and_do_not_fail_when_flow_is_not_enabled():
    server = GroupsNotEnabled(dict(EVERYTHING))

    assert flow.collect_address_groups(server.client(), {}) == []
    assert flow.collect_entity_groups(server.client(), {}) == []


def test_another_403_on_the_groups_fails_the_collector():
    refused = {flow.ADDRESS_GROUPS: 403, flow.ENTITY_GROUPS: 403}
    server = with_groups_and_routes(refused)

    with pytest.raises(RequestFailed):
        flow.collect_address_groups(server.client(), {})
    with pytest.raises(RequestFailed):
        flow.collect_entity_groups(server.client(), {})


def test_a_group_without_a_list_of_policies_counts_as_in_no_policy():
    groups = [{"name": "bare"}, {"name": "empty", "policyReferences": [], "policyExtIds": []}]

    assert "nutscope_flow_address_groups_in_policies 0.0" in exposition(
        flow.address_group_metrics(groups)
    )
    assert "nutscope_flow_entity_groups_in_policies 0.0" in exposition(
        flow.entity_group_metrics(groups)
    )


def test_a_rejected_credential_on_the_groups_is_not_read_as_flow_not_enabled():
    server = with_groups_and_routes({flow.ADDRESS_GROUPS: 401, flow.ENTITY_GROUPS: 401})

    with pytest.raises(CredentialRejected):
        flow.collect_address_groups(server.client(), {})
    with pytest.raises(CredentialRejected):
        flow.collect_entity_groups(server.client(), {})
