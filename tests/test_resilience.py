import json
import re
from pathlib import Path

from helpers import EVERYTHING, NAMES, FakePrismCentral, exposition
from nutscope.clusters import read_names
from nutscope.resilience import (
    cluster_state_metrics,
    collect_cluster_profiles,
    collect_cluster_state,
)

REPO = Path(__file__).resolve().parent.parent
CLUSTERS = "/api/clustermgmt/v4.2/config/clusters"
RESILIENCE = {CLUSTERS: "resilience_clusters.json"}
A = "00000000-0000-4000-8000-00000000000a"
B = "00000000-0000-4000-8000-00000000000b"
C = "00000000-0000-4000-8000-00000000000c"
THREE_NAMES = NAMES | {C: "cluster-c"}

CLUSTER_A = f'cluster="cluster-a",cluster_ext_id="{A}"'
PRISM_CENTRAL = f'cluster="prism-central",cluster_ext_id="{B}"'
CLUSTER_C = f'cluster="cluster-c",cluster_ext_id="{C}"'
PREFIX = "nutscope_resilience_cluster_"


def scrape() -> str:
    return exposition(collect_cluster_state(FakePrismCentral(RESILIENCE).client(), THREE_NAMES))


def test_the_operation_mode_of_a_cluster_is_a_label():
    output = scrape()

    assert f'{PREFIX}operation_mode{{{CLUSTER_A},mode="NORMAL"}} 1.0' in output
    assert f'{PREFIX}operation_mode{{{CLUSTER_C},mode="READ_ONLY"}} 1.0' in output


def test_prism_central_has_no_operation_mode_and_gives_no_series_for_it():
    assert f"{PREFIX}operation_mode{{{PRISM_CENTRAL}" not in scrape()


def test_the_upgrade_status_of_a_cluster_is_a_label():
    output = scrape()

    assert f'{PREFIX}upgrade_status{{{CLUSTER_A},status="SUCCEEDED"}} 1.0' in output
    assert f'{PREFIX}upgrade_status{{{CLUSTER_C},status="FAILED"}} 1.0' in output
    assert "Source: clustermgmt clusters, upgradeStatus." in output


def test_prism_central_has_no_upgrade_status_and_gives_no_series_for_it():
    assert f"{PREFIX}upgrade_status{{{PRISM_CENTRAL}" not in scrape()


def test_only_a_failed_upgrade_has_an_alert_rule():
    rules = (REPO / "alerts/resilience.yaml").read_text()

    assert 'nutscope_resilience_cluster_upgrade_status{status="FAILED"} == 1' in rules
    assert rules.count("nutscope_resilience_cluster_upgrade_status") == 1


def test_a_cluster_is_available_or_not():
    output = scrape()
    away = {"extId": A, "config": {"isAvailable": False}}

    assert f"{PREFIX}available{{{CLUSTER_A}}} 1.0" in output
    assert f"{PREFIX}available{{{PRISM_CENTRAL}}} 1.0" in output
    assert f"{PREFIX}available{{{CLUSTER_A}}} 0.0" in exposition(
        cluster_state_metrics([away], NAMES)
    )


def test_the_current_and_the_desired_fault_tolerance_are_numbers():
    output = scrape()

    assert f"{PREFIX}fault_tolerance_current{{{CLUSTER_A}}} 1.0" in output
    assert f"{PREFIX}fault_tolerance_desired{{{CLUSTER_A}}} 1.0" in output
    assert f"{PREFIX}fault_tolerance_current{{{CLUSTER_C}}} 0.0" in output
    assert f"{PREFIX}fault_tolerance_desired{{{CLUSTER_C}}} 1.0" in output


def test_the_fault_tolerance_of_prism_central_is_the_0_it_answers():
    output = scrape()

    assert f"{PREFIX}fault_tolerance_current{{{PRISM_CENTRAL}}} 0.0" in output
    assert f"{PREFIX}fault_tolerance_desired{{{PRISM_CENTRAL}}} 0.0" in output


def test_the_kind_of_fault_tolerance_is_told_in_labels():
    output = scrape()
    info = f'{PREFIX}fault_tolerance_info{{%s,current="%s",desired="%s",%s}} 1.0'
    node = 'domain_awareness_level="NODE"'

    assert info % (CLUSTER_A, "CFT_1N_OR_1D", "CFT_1N_OR_1D", node) in output
    assert info % (CLUSTER_C, "CFT_0N_AND_0D", "CFT_1N_OR_1D", node) in output
    assert info % (PRISM_CENTRAL, "CFT_0N_AND_0D", "CFT_0N_AND_0D", node) in output


def test_the_redundancy_factor_is_reported():
    assert f"{PREFIX}redundancy_factor{{{CLUSTER_A}}} 2.0" in scrape()


def test_the_version_is_the_short_one_with_the_build_type_and_long_term_support():
    output = scrape()
    info = f'{PREFIX}version_info{{build_type="release",%s,lts="%s",version="7.0.0"}} 1.0'

    assert info % (CLUSTER_A, "false") in output
    assert info % (CLUSTER_C, "true") in output
    assert "el9-release" not in output


def test_remote_support_password_login_and_pulse_are_1_or_0():
    output = scrape()

    assert f"{PREFIX}remote_support_enabled{{{CLUSTER_A}}} 0.0" in output
    assert f"{PREFIX}remote_support_enabled{{{CLUSTER_C}}} 1.0" in output
    assert f"{PREFIX}password_remote_login_enabled{{{CLUSTER_A}}} 1.0" in output
    assert f"{PREFIX}password_remote_login_enabled{{{CLUSTER_C}}} 0.0" in output
    assert f"{PREFIX}pulse_enabled{{{CLUSTER_A}}} 1.0" in output
    assert f"{PREFIX}pulse_enabled{{{CLUSTER_C}}} 0.0" in output


def test_a_cluster_without_its_fields_gives_no_series():
    for bare in ({"extId": A}, {"extId": A, "config": {"clusterFunction": ["AOS"]}}):
        metrics = cluster_state_metrics([bare], NAMES)

        assert len(metrics) == 11
        assert all(metric.samples == [] for metric in metrics)


def test_a_missing_field_is_an_empty_label_and_never_a_false():
    tolerance = {"domainAwarenessLevel": "NODE"}
    config = {"buildInfo": {"version": "7.0.0"}, "faultToleranceState": tolerance}

    output = exposition(cluster_state_metrics([{"extId": A, "config": config}], NAMES))

    assert f'{PREFIX}version_info{{build_type="",{CLUSTER_A},lts="",version="7.0.0"}} 1.0' in output
    assert (
        f'{PREFIX}fault_tolerance_info{{{CLUSTER_A},current="",desired="",'
        'domain_awareness_level="NODE"} 1.0' in output
    )
    assert f"{PREFIX}fault_tolerance_current{{" not in output


def test_a_cluster_without_a_known_name_is_shown_by_its_identifier():
    output = exposition(collect_cluster_state(FakePrismCentral(RESILIENCE).client(), NAMES))

    assert f'{PREFIX}available{{cluster="{C}",cluster_ext_id="{C}"}} 1.0' in output


def test_the_clusters_list_is_read_once_for_the_names_and_the_state():
    server = FakePrismCentral(RESILIENCE)
    client = server.client()

    collect_cluster_state(client, read_names(client))

    assert server.asked == [f"{CLUSTERS}?$page=0&$limit=100"]


def test_the_list_is_not_changed():
    clusters = json.loads((REPO / "tests/fixtures/resilience_clusters.json").read_text())["data"]
    before = json.dumps(clusters)

    cluster_state_metrics(clusters, THREE_NAMES)

    assert json.dumps(clusters) == before


def test_the_help_text_names_the_field_and_every_field_is_in_the_specification():
    output = scrape()

    assert "Source: clustermgmt clusters, config.operationMode." in output
    assert "config.faultToleranceState.currentMaxFaultTolerance." in output
    assert "Not in the published specification" not in output


def test_no_label_carries_an_identifier_other_than_the_one_of_the_cluster():
    assert set(re.findall(r"[0-9a-f]{8}-[0-9a-f-]{27}", scrape())) == {A, B, C}


def test_the_dashboard_and_the_alerts_use_only_metrics_that_are_exposed():
    profiles = exposition(
        collect_cluster_profiles(FakePrismCentral(dict(EVERYTHING)).client(), NAMES)
    )
    exposed = set(re.findall(r"^(nutscope_\w+)", scrape() + profiles, re.M))
    used = set()
    for path in ("dashboards/resilience.json", "alerts/resilience.yaml"):
        used |= set(re.findall(r"nutscope_resilience_\w+", (REPO / path).read_text()))

    assert used
    assert used <= exposed


def test_every_metric_is_on_a_panel_of_the_dashboard():
    exposed = set(re.findall(r"^(nutscope_\w+)", scrape(), re.M))
    dashboard = (REPO / "dashboards/resilience.json").read_text()

    assert len(exposed) == 11
    assert exposed <= set(re.findall(r"nutscope_resilience_\w+", dashboard))


def test_every_query_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/resilience.json").read_text())

    assert "cluster" in [variable["name"] for variable in dashboard["templating"]["list"]]
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            metrics = re.findall(r"nutscope_resilience_\w+", target["expr"])
            assert metrics, panel["title"]
            whole_profile = {
                f"{PREFIX}profile_clusters",
                f"{PREFIX}profile_drifted_clusters",
            }
            for metric in set(metrics) - whole_profile:
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]


def test_the_fixture_is_the_shared_clusters_list_with_more_fields_and_one_more_cluster():
    shared = json.loads((REPO / "tests/fixtures/clusters.json").read_text())["data"]
    own = json.loads((REPO / "tests/fixtures/resilience_clusters.json").read_text())["data"]

    assert [(cluster["extId"], cluster["name"]) for cluster in own[:2]] == [
        (cluster["extId"], cluster["name"]) for cluster in shared
    ]


def test_a_cluster_profile_shows_which_clusters_have_drifted():
    client = FakePrismCentral(dict(EVERYTHING)).client()

    output = exposition(collect_cluster_profiles(client, NAMES))

    prefix = "nutscope_resilience_cluster_profile"
    assert f'{prefix}_clusters{{profile="baseline"}} 2.0' in output
    assert f'{prefix}_drifted_clusters{{profile="baseline"}} 1.0' in output
    assert f'{prefix}_compliant{{{CLUSTER_A},profile="baseline"}} 0.0' in output
    assert f'{prefix}_drifts{{{CLUSTER_A},profile="baseline"}} 2.0' in output
