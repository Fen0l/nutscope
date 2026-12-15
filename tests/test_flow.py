import json
import re
from pathlib import Path

from helpers import EVERYTHING, FakePrismCentral, exposition, fixture
from nutscope import flow
from nutscope.app import refresh
from nutscope.prism import Reply

REPO = Path(__file__).parent.parent
PC = 'pc=~"$pc"'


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
