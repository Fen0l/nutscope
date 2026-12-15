import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from helpers import NAMES, FakePrismCentral, exposition
from nutscope.capacity import collect_storage_containers
from nutscope.prism import RequestFailed
from nutscope.storage import (
    collect_container_settings,
    collect_container_stats,
    container_settings_metrics,
    container_stat_metrics,
)

REPO = Path(__file__).resolve().parent.parent
A = "00000000-0000-4000-8000-00000000000a"
CONTAINER_1 = "00000000-0000-4000-8000-0000000000d1"
CONTAINER_2 = "00000000-0000-4000-8000-0000000000d2"
STORAGE_CONTAINERS = "/api/clustermgmt/v4.2/config/storage-containers"
STATS = "/api/clustermgmt/v4.2/stats/storage-containers"
STORAGE = {
    STORAGE_CONTAINERS: "storage_containers_settings.json",
    f"{STATS}/{CONTAINER_1}": "storage_container_stats_1.json",
    f"{STATS}/{CONTAINER_2}": "storage_container_stats_2.json",
}

CONTAINER = f'cluster="cluster-a",cluster_ext_id="{A}",storage_container="%s"'
ONE = "{" + CONTAINER % "container-1" + "}"
TWO = "{" + CONTAINER % "container-2" + "}"
NAME = "nutscope_storage_container"
WINDOW = (
    "?$startTime=2026-01-31T10%3A45%3A00%2B00%3A00&$endTime=2026-01-31T10%3A55%3A00%2B00%3A00"
    "&$samplingInterval=60&$statType=AVG"
)


def fixed_time() -> datetime:
    return datetime(2026, 1, 31, 10, 55, tzinfo=UTC)


def scrape_settings() -> str:
    return exposition(collect_container_settings(FakePrismCentral(STORAGE).client(), NAMES))


def scrape_stats() -> str:
    client = FakePrismCentral(STORAGE).client()
    return exposition(collect_container_stats(client, NAMES, fixed_time))


def test_the_replication_factor_of_each_container_is_reported_by_name():
    output = scrape_settings()

    assert f"{NAME}_replication_factor{ONE} 2.0" in output
    assert f"{NAME}_replication_factor{TWO} 3.0" in output


def test_a_setting_that_is_on_is_1_and_one_that_is_off_is_0():
    output = scrape_settings()

    assert f"{NAME}_compression_enabled{ONE} 1.0" in output
    assert f"{NAME}_compression_enabled{TWO} 0.0" in output
    assert f"{NAME}_software_encryption_enabled{ONE} 0.0" in output
    assert f"{NAME}_software_encryption_enabled{TWO} 1.0" in output
    assert f"{NAME}_marked_for_removal{ONE} 0.0" in output


def test_erasure_coding_and_deduplication_carry_the_value_prism_central_gives():
    output = scrape_settings()
    cluster = f'cluster="cluster-a",cluster_ext_id="{A}"'
    erasure_coding = f'{{{cluster},erasure_coding="%s",storage_container="%s"}}'
    on_disk_dedup = f'{{{cluster},on_disk_dedup="%s",storage_container="%s"}}'

    assert f"{NAME}_erasure_coding{erasure_coding % ('OFF', 'container-1')} 1.0" in output
    assert f"{NAME}_erasure_coding{erasure_coding % ('ON', 'container-2')} 1.0" in output
    assert f"{NAME}_on_disk_dedup{on_disk_dedup % ('OFF', 'container-1')} 1.0" in output
    assert f"{NAME}_on_disk_dedup{on_disk_dedup % ('POST_PROCESS', 'container-2')} 1.0" in output


def test_a_container_without_a_setting_gives_no_series_for_it():
    container = {"name": "container-1", "isSoftwareEncryptionEnabled": None}

    metrics = container_settings_metrics([container], NAMES)

    assert all(metric.samples == [] for metric in metrics)


def test_the_settings_cost_one_request_whatever_the_number_of_containers():
    server = FakePrismCentral(STORAGE)

    collect_container_settings(server.client(), NAMES)

    assert server.asked == [f"{STORAGE_CONTAINERS}?$page=0&$limit=100"]


def test_the_space_of_a_container_is_reported_in_bytes():
    output = scrape_stats()

    assert f"{NAME}_usage_bytes{ONE} 4e+12" in output
    assert f"{NAME}_free_bytes{ONE} 6e+12" in output
    assert f"{NAME}_capacity_bytes{ONE} 1e+13" in output
    assert f"{NAME}_physical_usage_bytes{ONE} 3.5e+12" in output
    assert f"{NAME}_usage_bytes{TWO} 1e+12" in output


def test_microseconds_become_seconds():
    assert f"{NAME}_io_latency_seconds{ONE} 0.0015" in scrape_stats()


def test_kilobytes_per_second_become_bytes_per_second():
    assert f"{NAME}_io_throughput_bytes_per_second{ONE} 3e+06" in scrape_stats()


def test_operations_per_second_are_reported_as_they_are():
    output = scrape_stats()

    assert f"{NAME}_iops{ONE} 800.0" in output
    assert f"{NAME}_iops{TWO} 0.0" in output


def test_the_newest_sample_is_the_value_whatever_the_order_of_the_answer():
    samples = [
        {"timestamp": "2026-01-31T10:52:00Z", "value": 1},
        {"timestamp": "2026-01-31T10:53:00Z", "value": 2},
    ]
    labels = ["cluster-a", A, "container-1"]

    for answer in (samples, list(reversed(samples))):
        output = exposition(container_stat_metrics([(labels, {"storageUsageBytes": answer})]))

        assert f"{NAME}_usage_bytes{ONE} 2.0" in output


def test_a_container_without_a_statistic_gives_no_series_for_it():
    output = scrape_stats()

    assert f"{NAME}_free_bytes{TWO}" not in output
    assert f"{NAME}_io_latency_seconds{TWO}" not in output
    assert f"{NAME}_physical_usage_bytes{TWO}" not in output


def test_statistics_cost_one_request_per_container_over_the_last_ten_minutes():
    server = FakePrismCentral(STORAGE)

    collect_container_stats(server.client(), NAMES, fixed_time)

    assert server.asked == [
        f"{STORAGE_CONTAINERS}?$page=0&$limit=100",
        f"{STATS}/{CONTAINER_1}{WINDOW}",
        f"{STATS}/{CONTAINER_2}{WINDOW}",
    ]


def test_settings_and_statistics_read_the_list_once_in_one_refresh():
    server = FakePrismCentral(STORAGE)
    client = server.client()

    collect_container_settings(client, NAMES)
    collect_container_stats(client, NAMES, fixed_time)

    assert [path.split("?")[0] for path in server.asked].count(STORAGE_CONTAINERS) == 1


def test_one_container_that_does_not_answer_fails_the_collector():
    server = FakePrismCentral(STORAGE | {f"{STATS}/{CONTAINER_2}": 500})

    with pytest.raises(RequestFailed):
        collect_container_stats(server.client(), NAMES, fixed_time)


def test_the_help_text_names_the_field_its_unit_and_the_conversion():
    output = scrape_settings() + scrape_stats()

    assert (
        "Source: clustermgmt storage-container statistics, controllerAvgIoLatencyuSecs, "
        "in microseconds, divided by 1000000." in output
    )
    assert "Source: clustermgmt storage-containers, replicationFactor." in output


def test_no_label_carries_the_identifier_of_a_container():
    output = scrape_settings() + scrape_stats()

    assert CONTAINER_1 not in output


def test_the_labels_are_those_of_the_storage_container_metrics_of_capacity():
    capacity = exposition(collect_storage_containers(FakePrismCentral(STORAGE).client(), NAMES))

    assert f"nutscope_capacity_storage_container_max_capacity_bytes{ONE} 1e+13" in capacity
    assert f"{NAME}_usage_bytes{ONE}" in scrape_stats()


def exposed() -> set[str]:
    return set(re.findall(r"^(nutscope_\w+)", scrape_settings() + scrape_stats(), re.M))


def test_the_dashboard_uses_only_metrics_that_are_exposed():
    dashboard = (REPO / "dashboards/capacity.json").read_text()
    used = set(re.findall(r"nutscope_storage_container_\w+", dashboard))

    assert used
    assert used <= exposed()


def test_no_alert_rule_uses_these_metrics():
    for path in REPO.glob("alerts/*.yaml"):
        assert "nutscope_storage_container_" not in path.read_text(), path.name


def test_every_metric_is_on_a_panel_of_the_dashboard():
    dashboard = (REPO / "dashboards/capacity.json").read_text()

    assert exposed() <= set(re.findall(r"nutscope_storage_container_\w+", dashboard))


def test_every_query_on_these_metrics_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/capacity.json").read_text())

    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            for metric in re.findall(r"nutscope_storage_container_\w+", target["expr"]):
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]
