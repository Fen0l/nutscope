import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

CLUSTERS = "/api/clustermgmt/v4.2/config/clusters"
HOSTS = "/api/clustermgmt/v4.2/config/hosts"
STORAGE_CONTAINERS = "/api/clustermgmt/v4.2/config/storage-containers"

WINDOW = timedelta(minutes=10)
SAMPLING_SECONDS = 60

Now = Callable[[], datetime]

LABELS = ["cluster", "cluster_ext_id"]
HOST_LABELS = [*LABELS, "host"]

STATISTICS = {
    "storage_capacity_bytes": ("storageCapacityBytes", 1, 1, "Storage capacity", "in bytes"),
    "storage_usage_bytes": ("storageUsageBytes", 1, 1, "Storage in use", "in bytes"),
    "storage_free_bytes": ("freePhysicalStorageBytes", 1, 1, "Free physical storage", "in bytes"),
    "cpu_usage_ratio": (
        "hypervisorCpuUsagePpm",
        1,
        1000000,
        "CPU usage of the hypervisors, 0 to 1",
        "in parts per million, divided by 1000000",
    ),
    "memory_usage_ratio": (
        "aggregateHypervisorMemoryUsagePpm",
        1,
        1000000,
        "Memory usage of the hypervisors, 0 to 1",
        "in parts per million, divided by 1000000",
    ),
    "memory_capacity_bytes": ("memoryCapacityBytes", 1, 1, "Size of the memory", "in bytes"),
    "memory_usage_bytes": ("overallMemoryUsageBytes", 1, 1, "Memory in use", "in bytes"),
    "iops": ("controllerNumIops", 1, 1, "Storage I/O operations per second", "per second"),
    "read_iops": (
        "controllerNumReadIops",
        1,
        1,
        "Storage read operations per second",
        "per second",
    ),
    "write_iops": (
        "controllerNumWriteIops",
        1,
        1,
        "Storage write operations per second",
        "per second",
    ),
    "io_latency_seconds": (
        "controllerAvgIoLatencyUsecs",
        1,
        1000000,
        "Average latency of a storage I/O operation, in seconds",
        "in microseconds, divided by 1000000",
    ),
    "read_io_latency_seconds": (
        "controllerAvgReadIoLatencyUsecs",
        1,
        1000000,
        "Average latency of a storage read operation, in seconds",
        "in microseconds, divided by 1000000",
    ),
    "write_io_latency_seconds": (
        "controllerAvgWriteIoLatencyUsecs",
        1,
        1000000,
        "Average latency of a storage write operation, in seconds",
        "in microseconds, divided by 1000000",
    ),
    "io_throughput_bytes_per_second": (
        "ioBandwidthKbps",
        1000,
        1,
        "Storage I/O throughput, in bytes per second",
        "in kB per second, multiplied by 1000",
    ),
    "read_io_throughput_bytes_per_second": (
        "controllerReadIoBandwidthKbps",
        1000,
        1,
        "Storage read throughput, in bytes per second",
        "in kB per second, multiplied by 1000",
    ),
    "write_io_throughput_bytes_per_second": (
        "controllerWriteIoBandwidthKbps",
        1000,
        1,
        "Storage write throughput, in bytes per second",
        "in kB per second, multiplied by 1000",
    ),
}
HOST_STATISTICS = ["cpu_usage_ratio", "memory_usage_ratio", "iops", "io_latency_seconds"]


def utc_now() -> datetime:
    return datetime.now(UTC)


def cluster_stats_path(ext_id: str) -> str:
    return f"/api/clustermgmt/v4.2/stats/clusters/{ext_id}"


def host_stats_path(cluster_ext_id: str, ext_id: str) -> str:
    return f"/api/clustermgmt/v4.2/stats/clusters/{cluster_ext_id}/hosts/{ext_id}"


def window_query(now: datetime) -> str:
    start = urllib.parse.quote((now - WINDOW).isoformat(timespec="seconds"))
    end = urllib.parse.quote(now.isoformat(timespec="seconds"))
    return f"?$startTime={start}&$endTime={end}&$samplingInterval={SAMPLING_SECONDS}&$statType=AVG"


def newest_value(samples: list[dict] | None) -> float | None:
    dated = [sample for sample in samples or [] if "timestamp" in sample and "value" in sample]
    if not dated:
        return None
    return max(dated, key=lambda sample: datetime.fromisoformat(sample["timestamp"]))["value"]


def statistic_metrics(
    kind: str, chosen: list[str], labels: list[str], answers: list[tuple[list[str], dict]]
) -> list[Metric]:
    metrics: list[Metric] = []
    for end in chosen:
        field, multiply, divide, what, unit = STATISTICS[end]
        metric = GaugeMetricFamily(
            f"nutscope_capacity_{kind}_{end}",
            f"{what}, newest sample of the last {WINDOW.seconds // 60} minutes. "
            f"Source: clustermgmt {kind} statistics, {field}, {unit}.",
            labels=labels,
        )
        for label_values, answer in answers:
            value = newest_value(answer.get(field))
            if value is not None:
                metric.add_metric(label_values, value * multiply / divide)
        metrics.append(metric)
    return metrics


def collect_clusters(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    clusters = client.read_list(CLUSTERS)
    query = window_query(now())
    stats = {
        cluster["extId"]: client.read_one(cluster_stats_path(cluster["extId"]) + query)
        for cluster in clusters
        if "extId" in cluster
        and "AOS" in ((cluster.get("config") or {}).get("clusterFunction") or [])
    }
    return cluster_metrics(clusters, stats, names)


def cluster_metrics(clusters: list[dict], stats: dict[str, dict], names: Names) -> list[Metric]:
    nodes = GaugeMetricFamily(
        "nutscope_capacity_cluster_nodes",
        "Number of nodes of the cluster: its hosts. For Prism Central itself, its own "
        "VMs. Source: clustermgmt clusters, nodes.numberOfNodes.",
        labels=LABELS,
    )
    vms = GaugeMetricFamily(
        "nutscope_capacity_cluster_vms",
        "Number of VMs of the cluster. Source: clustermgmt clusters, vmCount.",
        labels=LABELS,
    )
    for cluster in clusters:
        labels = cluster_labels(names, str(cluster.get("extId", "")))
        number_of_nodes = (cluster.get("nodes") or {}).get("numberOfNodes")
        if number_of_nodes is not None:
            nodes.add_metric(labels, number_of_nodes)
        if cluster.get("vmCount") is not None:
            vms.add_metric(labels, cluster["vmCount"])

    answers = [(cluster_labels(names, ext_id), answer) for ext_id, answer in stats.items()]
    return [nodes, vms, *statistic_metrics("cluster", list(STATISTICS), LABELS, answers)]


def collect_hosts(client: Client, names: Names) -> list[Metric]:
    return host_metrics(client.read_list(HOSTS), names)


def host_metrics(hosts: list[dict], names: Names) -> list[Metric]:
    status = GaugeMetricFamily(
        "nutscope_capacity_host_status",
        "Always 1. One series per host. node_status is NORMAL for a host in its normal "
        "state, other values are TO_BE_REMOVED, OK_TO_BE_REMOVED, NEW_NODE, "
        "TO_BE_PREPROTECTED and PREPROTECTED. maintenance_state is the text Prism Central "
        "gives, such as normal. Source: clustermgmt hosts, nodeStatus and maintenanceState.",
        labels=[*HOST_LABELS, "node_status", "maintenance_state"],
    )
    cores = GaugeMetricFamily(
        "nutscope_capacity_host_cpu_cores",
        "Number of CPU cores of the host. Source: clustermgmt hosts, numberOfCpuCores.",
        labels=HOST_LABELS,
    )
    memory = GaugeMetricFamily(
        "nutscope_capacity_host_memory_bytes",
        "Size of the memory of the host, in bytes. Source: clustermgmt hosts, memorySizeBytes.",
        labels=HOST_LABELS,
    )
    vms = GaugeMetricFamily(
        "nutscope_capacity_host_vms",
        "Number of VMs on the host. Source: clustermgmt hosts, hypervisor.numberOfVms.",
        labels=HOST_LABELS,
    )
    for host in hosts:
        labels = host_labels(host, names)
        if "nodeStatus" in host or "maintenanceState" in host:
            states = [str(host.get("nodeStatus", "")), str(host.get("maintenanceState", ""))]
            status.add_metric(labels + states, 1)
        if host.get("numberOfCpuCores") is not None:
            cores.add_metric(labels, host["numberOfCpuCores"])
        if host.get("memorySizeBytes") is not None:
            memory.add_metric(labels, host["memorySizeBytes"])
        number_of_vms = (host.get("hypervisor") or {}).get("numberOfVms")
        if number_of_vms is not None:
            vms.add_metric(labels, number_of_vms)
    return [status, cores, memory, vms]


def host_labels(host: dict, names: Names) -> list[str]:
    cluster_ext_id = str((host.get("cluster") or {}).get("uuid", ""))
    name = str(host.get("hostName") or host.get("extId", ""))
    return [*cluster_labels(names, cluster_ext_id), name]


def collect_host_stats(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    hosts = client.read_list(HOSTS)
    query = window_query(now())
    answers = []
    for host in hosts:
        cluster_ext_id = (host.get("cluster") or {}).get("uuid")
        if cluster_ext_id and "extId" in host:
            path = host_stats_path(cluster_ext_id, host["extId"])
            answers.append((host_labels(host, names), client.read_one(path + query)))
    return host_stat_metrics(answers)


def host_stat_metrics(answers: list[tuple[list[str], dict]]) -> list[Metric]:
    return statistic_metrics("host", HOST_STATISTICS, HOST_LABELS, answers)


def collect_storage_containers(client: Client, names: Names) -> list[Metric]:
    return storage_container_metrics(client.read_list(STORAGE_CONTAINERS), names)


def storage_container_metrics(containers: list[dict], names: Names) -> list[Metric]:
    labels = [*LABELS, "storage_container"]
    capacity = GaugeMetricFamily(
        "nutscope_capacity_storage_container_max_capacity_bytes",
        "Maximum physical capacity of the storage container, in bytes. Containers of "
        "one storage pool share it, so do not add them up. Source: clustermgmt "
        "storage-containers, maxCapacityBytes.",
        labels=labels,
    )
    reserved = GaugeMetricFamily(
        "nutscope_capacity_storage_container_reserved_capacity_bytes",
        "Capacity an administrator reserved for the storage container, in bytes, "
        "replication included. Source: clustermgmt storage-containers, "
        "logicalExplicitReservedCapacityBytes.",
        labels=labels,
    )
    for container in containers:
        values = [
            *cluster_labels(names, str(container.get("clusterExtId", ""))),
            str(container.get("name", "")),
        ]
        if container.get("maxCapacityBytes") is not None:
            capacity.add_metric(values, container["maxCapacityBytes"])
        if container.get("logicalExplicitReservedCapacityBytes") is not None:
            reserved.add_metric(values, container["logicalExplicitReservedCapacityBytes"])
    return [capacity, reserved]
