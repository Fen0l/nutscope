import json
import re
from datetime import UTC, datetime
from pathlib import Path

from helpers import NAMES, FakePrismCentral, exposition
from nutscope.capacity import (
    cluster_metrics,
    collect_clusters,
    collect_host_stats,
    collect_hosts,
    collect_storage_containers,
    host_metrics,
    newest_value,
    storage_container_metrics,
)

REPO = Path(__file__).resolve().parent.parent
A = "00000000-0000-4000-8000-00000000000a"
B = "00000000-0000-4000-8000-00000000000b"
HOST_1 = "00000000-0000-4000-8000-0000000000c1"
HOST_2 = "00000000-0000-4000-8000-0000000000c2"
CLUSTERS = "/api/clustermgmt/v4.2/config/clusters"
HOSTS = "/api/clustermgmt/v4.2/config/hosts"
STORAGE_CONTAINERS = "/api/clustermgmt/v4.2/config/storage-containers"
STATS = "/api/clustermgmt/v4.2/stats/clusters"
CAPACITY = {
    CLUSTERS: "capacity_clusters.json",
    f"{STATS}/{A}": "capacity_cluster_stats_a.json",
    HOSTS: "capacity_hosts.json",
    f"{STATS}/{A}/hosts/{HOST_1}": "capacity_host_stats_1.json",
    f"{STATS}/{A}/hosts/{HOST_2}": "capacity_host_stats_2.json",
    STORAGE_CONTAINERS: "capacity_storage_containers.json",
}

CLUSTER_A = f'{{cluster="cluster-a",cluster_ext_id="{A}"}}'
PRISM_CENTRAL = f'{{cluster="prism-central",cluster_ext_id="{B}"}}'
HOST = f'{{cluster="cluster-a",cluster_ext_id="{A}",host="%s"}}'
WINDOW = (
    "?$startTime=2026-01-31T10%3A45%3A00%2B00%3A00&$endTime=2026-01-31T10%3A55%3A00%2B00%3A00"
    "&$samplingInterval=60&$statType=AVG"
)


def fixed_time() -> datetime:
    return datetime(2026, 1, 31, 10, 55, tzinfo=UTC)


def scrape_clusters() -> str:
    return exposition(collect_clusters(FakePrismCentral(CAPACITY).client(), NAMES, fixed_time))


def scrape_host_stats() -> str:
    return exposition(collect_host_stats(FakePrismCentral(CAPACITY).client(), NAMES, fixed_time))


def scrape(collect) -> str:
    return exposition(collect(FakePrismCentral(CAPACITY).client(), NAMES))


def test_nodes_and_vms_of_a_cluster_come_from_the_clusters_list():
    output = scrape_clusters()

    assert f"nutscope_capacity_cluster_nodes{CLUSTER_A} 3.0" in output
    assert f"nutscope_capacity_cluster_vms{CLUSTER_A} 40.0" in output
    assert f"nutscope_capacity_cluster_nodes{PRISM_CENTRAL} 1.0" in output
    assert f"nutscope_capacity_cluster_vms{PRISM_CENTRAL}" not in output


def test_storage_of_a_cluster_is_reported_in_bytes():
    output = scrape_clusters()

    assert f"nutscope_capacity_cluster_storage_capacity_bytes{CLUSTER_A} 1e+13" in output
    assert f"nutscope_capacity_cluster_storage_usage_bytes{CLUSTER_A} 8.5e+12" in output
    assert f"nutscope_capacity_cluster_storage_free_bytes{CLUSTER_A} 1.5e+12" in output
    assert f"nutscope_capacity_cluster_memory_capacity_bytes{CLUSTER_A} 1e+12" in output
    assert f"nutscope_capacity_cluster_memory_usage_bytes{CLUSTER_A} 5e+11" in output


def test_parts_per_million_become_a_ratio():
    output = scrape_clusters()

    assert f"nutscope_capacity_cluster_cpu_usage_ratio{CLUSTER_A} 0.25" in output
    assert f"nutscope_capacity_cluster_memory_usage_ratio{CLUSTER_A} 0.5" in output


def test_microseconds_become_seconds():
    output = scrape_clusters()

    assert f"nutscope_capacity_cluster_io_latency_seconds{CLUSTER_A} 0.002" in output
    assert f"nutscope_capacity_cluster_read_io_latency_seconds{CLUSTER_A} 0.001" in output
    assert f"nutscope_capacity_cluster_write_io_latency_seconds{CLUSTER_A} 0.003" in output


def test_kilobytes_per_second_become_bytes_per_second():
    output = scrape_clusters()
    name = "nutscope_capacity_cluster_%sio_throughput_bytes_per_second"

    assert f"{name % ''}{CLUSTER_A} 5e+06" in output
    assert f"{name % 'read_'}{CLUSTER_A} 1e+06" in output
    assert f"{name % 'write_'}{CLUSTER_A} 4e+06" in output


def test_operations_per_second_are_reported_as_they_are():
    output = scrape_clusters()

    assert f"nutscope_capacity_cluster_iops{CLUSTER_A} 1200.0" in output
    assert f"nutscope_capacity_cluster_read_iops{CLUSTER_A} 200.0" in output
    assert f"nutscope_capacity_cluster_write_iops{CLUSTER_A} 1000.0" in output


def test_the_newest_sample_is_the_value_whatever_the_order_of_the_answer():
    samples = [
        {"timestamp": "2026-01-31T10:52:00Z", "value": 1},
        {"timestamp": "2026-01-31T10:53:00.5Z", "value": 3},
        {"timestamp": "2026-01-31T10:53:00Z", "value": 2},
    ]

    assert newest_value(samples) == 3
    assert newest_value(list(reversed(samples))) == 3


def test_a_statistic_without_sample_gives_no_series():
    assert newest_value([]) is None
    assert newest_value(None) is None

    metrics = cluster_metrics([], {A: {"storageUsageBytes": []}}, NAMES)

    assert all(metric.samples == [] for metric in metrics)


def test_statistics_are_asked_only_for_aos_clusters_over_the_last_ten_minutes():
    server = FakePrismCentral(CAPACITY)

    collect_clusters(server.client(), NAMES, fixed_time)

    assert server.asked == [f"{CLUSTERS}?$page=0&$limit=100", f"{STATS}/{A}{WINDOW}"]


def test_the_help_text_names_the_field_its_unit_and_the_conversion():
    output = scrape_clusters()

    assert (
        "Source: clustermgmt cluster statistics, hypervisorCpuUsagePpm, in parts per "
        "million, divided by 1000000." in output
    )
    assert "Source: clustermgmt clusters, vmCount." in output


def test_the_state_of_each_host_is_reported_by_name():
    output = scrape(collect_hosts)
    state = HOST[:-1] + ',maintenance_state="%s",node_status="%s"}'

    assert f"nutscope_capacity_host_status{state % ('host-1', 'normal', 'NORMAL')} 1.0" in output
    assert (
        f"nutscope_capacity_host_status{state % ('host-2', 'in_maintenance', 'TO_BE_REMOVED')} 1.0"
        in output
    )


def test_the_size_of_each_host_comes_from_the_hosts_list():
    output = scrape(collect_hosts)

    assert f"nutscope_capacity_host_cpu_cores{HOST % 'host-1'} 24.0" in output
    assert f"nutscope_capacity_host_memory_bytes{HOST % 'host-1'} 5.12e+11" in output
    assert f"nutscope_capacity_host_vms{HOST % 'host-1'} 22.0" in output
    assert f"nutscope_capacity_host_vms{HOST % 'host-2'} 0.0" in output


def test_a_host_without_these_fields_gives_no_series():
    assert all(metric.samples == [] for metric in host_metrics([{"extId": HOST_1}], NAMES))


def test_the_hosts_list_costs_one_request():
    server = FakePrismCentral(CAPACITY)

    collect_hosts(server.client(), NAMES)

    assert server.asked == [f"{HOSTS}?$page=0&$limit=100"]


def test_the_load_of_each_host_comes_from_its_statistics():
    output = scrape_host_stats()

    assert f"nutscope_capacity_host_cpu_usage_ratio{HOST % 'host-1'} 0.3" in output
    assert f"nutscope_capacity_host_memory_usage_ratio{HOST % 'host-1'} 0.6" in output
    assert f"nutscope_capacity_host_iops{HOST % 'host-1'} 400.0" in output
    assert f"nutscope_capacity_host_io_latency_seconds{HOST % 'host-1'} 0.0015" in output
    assert f"nutscope_capacity_host_cpu_usage_ratio{HOST % 'host-2'} 0.05" in output
    assert f"nutscope_capacity_host_memory_usage_ratio{HOST % 'host-2'}" not in output


def test_host_statistics_cost_one_request_per_host():
    server = FakePrismCentral(CAPACITY)

    collect_host_stats(server.client(), NAMES, fixed_time)

    assert server.asked == [
        f"{HOSTS}?$page=0&$limit=100",
        f"{STATS}/{A}/hosts/{HOST_1}{WINDOW}",
        f"{STATS}/{A}/hosts/{HOST_2}{WINDOW}",
    ]


def test_the_size_of_each_storage_container_is_reported_by_name():
    output = scrape(collect_storage_containers)
    container = f'{{cluster="cluster-a",cluster_ext_id="{A}",storage_container="%s"}}'
    name = "nutscope_capacity_storage_container"

    assert f"{name}_max_capacity_bytes{container % 'container-1'} 1e+13" in output
    assert f"{name}_reserved_capacity_bytes{container % 'container-1'} 0.0" in output
    assert f"{name}_reserved_capacity_bytes{container % 'container-2'} 2e+12" in output


def test_a_storage_container_without_these_fields_gives_no_series():
    metrics = storage_container_metrics([{"name": "container-1"}], NAMES)

    assert all(metric.samples == [] for metric in metrics)


def test_storage_containers_cost_one_request_whatever_their_number():
    server = FakePrismCentral(CAPACITY)

    collect_storage_containers(server.client(), NAMES)

    assert server.asked == [f"{STORAGE_CONTAINERS}?$page=0&$limit=100"]


def test_no_label_carries_an_address_or_an_identifier_of_a_host():
    output = scrape(collect_hosts) + scrape_host_stats()

    assert "192.0.2." not in output
    assert HOST_1 not in output


def test_the_dashboard_and_the_alerts_use_only_metrics_that_are_exposed():
    everything = (
        scrape_clusters()
        + scrape(collect_hosts)
        + scrape_host_stats()
        + scrape(collect_storage_containers)
    )
    exposed = set(re.findall(r"^(nutscope_\w+)", everything, re.M))
    used = set()
    for path in ("dashboards/capacity.json", "alerts/capacity.yaml"):
        used |= set(re.findall(r"nutscope_capacity_\w+", (REPO / path).read_text()))

    assert used
    assert used <= exposed


def test_the_alerts_do_not_need_the_optional_host_statistics():
    optional = set(re.findall(r"^(nutscope_\w+)", scrape_host_stats(), re.M))
    alerts = (REPO / "alerts/capacity.yaml").read_text()

    assert not optional & set(re.findall(r"nutscope_\w+", alerts))


def test_every_query_of_the_dashboard_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/capacity.json").read_text())

    assert "cluster" in [variable["name"] for variable in dashboard["templating"]["list"]]
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            metrics = re.findall(r"nutscope_(?:capacity|storage_container)_\w+", target["expr"])
            assert metrics, panel["title"]
            for metric in metrics:
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]
