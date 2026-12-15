import json
import re
from pathlib import Path

from helpers import NAMES, FakePrismCentral, exposition
from nutscope.volumes import (
    collect_iscsi_clients,
    collect_volume_groups,
    iscsi_client_metrics,
    volume_group_metrics,
)

REPO = Path(__file__).resolve().parent.parent
VOLUME_GROUPS = "/api/volumes/v4.2/config/volume-groups"
ISCSI_CLIENTS = "/api/volumes/v4.2/config/iscsi-clients"
VOLUMES = {
    VOLUME_GROUPS: "volumes_volume_groups.json",
    ISCSI_CLIENTS: "volumes_iscsi_clients.json",
}

A = "00000000-0000-4000-8000-00000000000a"
UNKNOWN = "00000000-0000-4000-8000-0000000000f9"
GROUPS = "nutscope_volumes_volume_groups"
CLIENTS = "nutscope_volumes_iscsi_clients"
GROUP = (
    '{attachment_type="%s",cluster="%s",cluster_ext_id="%s",protocol="%s",'
    'sharing_status="%s",usage_type="%s"}'
)
CLIENT = '{attached="%s",cluster="%s",cluster_ext_id="%s"}'


def scrape(collect) -> str:
    return exposition(collect(FakePrismCentral(VOLUMES).client(), NAMES))


def test_volume_groups_are_counted_per_cluster_and_per_value_of_four_fields():
    output = scrape(collect_volume_groups)

    external = GROUP % ("EXTERNAL", "cluster-a", A, "ISCSI", "NOT_SHARED", "USER")
    direct = GROUP % ("DIRECT", "cluster-a", A, "ISCSI", "SHARED", "USER")
    assert f"{GROUPS}{external} 2.0" in output
    assert f"{GROUPS}{direct} 1.0" in output


def test_a_volume_group_without_a_field_is_counted_with_an_empty_value():
    output = scrape(collect_volume_groups)

    no_usage_type = GROUP % ("NONE", "cluster-a", A, "NOT_ASSIGNED", "NOT_SHARED", "")
    nothing = GROUP % ("", "cluster-a", A, "", "", "")
    assert f"{GROUPS}{no_usage_type} 3.0" in output
    assert f"{GROUPS}{nothing} 1.0" in output


def test_there_is_no_series_per_volume_group():
    output = scrape(collect_volume_groups)

    assert "volume-group-example" not in output
    assert "00000000-0000-4000-8000-0000000001" not in output
    assert len(re.findall(rf"^{GROUPS}{{", output, re.M)) == 5


def test_the_counts_add_up_to_the_number_of_volume_groups():
    (metric,) = volume_group_metrics(
        json.loads((REPO / "tests/fixtures/volumes_volume_groups.json").read_text())["data"],
        NAMES,
    )

    assert sum(sample.value for sample in metric.samples) == 8


def test_a_cluster_without_a_known_name_is_shown_by_its_identifier():
    group = GROUP % ("NONE", UNKNOWN, UNKNOWN, "NOT_ASSIGNED", "NOT_SHARED", "")

    assert f"{GROUPS}{group} 1.0" in scrape(collect_volume_groups)
    assert f"{CLIENTS}{CLIENT % ('true', UNKNOWN, UNKNOWN)} 1.0" in scrape(collect_iscsi_clients)


def test_the_volume_groups_are_read_as_a_list_with_no_request_per_volume_group():
    server = FakePrismCentral(VOLUMES)

    collect_volume_groups(server.client(), NAMES)

    assert server.asked == [f"{VOLUME_GROUPS}?$page=0&$limit=100"]


def test_iscsi_clients_are_counted_per_cluster_attached_or_not():
    output = scrape(collect_iscsi_clients)

    assert f"{CLIENTS}{CLIENT % ('true', 'cluster-a', A)} 2.0" in output
    assert f"{CLIENTS}{CLIENT % ('false', 'cluster-a', A)} 2.0" in output


def test_no_label_carries_the_name_of_an_initiator_or_of_a_target():
    output = scrape(collect_iscsi_clients)

    assert "iqn." not in output
    assert "00000000-0000-4000-8000-0000000002" not in output


def test_the_iscsi_clients_cost_one_request():
    server = FakePrismCentral(VOLUMES)

    collect_iscsi_clients(server.client(), NAMES)

    assert server.asked == [f"{ISCSI_CLIENTS}?$page=0&$limit=100"]


def test_an_empty_list_gives_no_series():
    assert all(metric.samples == [] for metric in volume_group_metrics([], NAMES))
    assert all(metric.samples == [] for metric in iscsi_client_metrics([], NAMES))


def test_the_help_text_names_the_fields():
    assert (
        "Source: volumes volume-groups, clusterReference, usageType, sharingStatus, "
        "attachmentType and protocol." in scrape(collect_volume_groups)
    )
    assert "Source: volumes iscsi-clients, clusterReference and attachedTargets." in scrape(
        collect_iscsi_clients
    )


def test_the_dashboard_uses_only_metrics_that_are_exposed():
    everything = scrape(collect_volume_groups) + scrape(collect_iscsi_clients)
    exposed = set(re.findall(r"^(nutscope_\w+)", everything, re.M))
    used = set(re.findall(r"nutscope_volumes_\w+", (REPO / "dashboards/volumes.json").read_text()))

    assert used
    assert used <= exposed


def test_every_query_of_the_dashboard_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/volumes.json").read_text())

    assert "cluster" in [variable["name"] for variable in dashboard["templating"]["list"]]
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            metrics = re.findall(r"nutscope_volumes_\w+", target["expr"])
            assert metrics, panel["title"]
            for metric in metrics:
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]


def test_the_table_per_cluster_merges_because_every_query_returns_the_cluster_alone():
    dashboard = json.loads((REPO / "dashboards/volumes.json").read_text())
    (table,) = [panel for panel in dashboard["panels"] if panel["title"] == "Volumes per cluster"]

    assert len(table["targets"]) > 1
    for target in table["targets"]:
        assert target["expr"].startswith("max by (cluster) ("), target["expr"]
