from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.capacity import (
    STORAGE_CONTAINERS,
    WINDOW,
    Now,
    newest_value,
    utc_now,
    window_query,
)
from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

LABELS = ["cluster", "cluster_ext_id", "storage_container"]

STATISTICS = {
    "usage_bytes": ("storageUsageBytes", 1, 1, "Storage in use", "in bytes"),
    "free_bytes": ("storageFreeBytes", 1, 1, "Free storage", "in bytes"),
    "capacity_bytes": ("storageCapacityBytes", 1, 1, "Storage capacity", "in bytes"),
    "physical_usage_bytes": (
        "storageActualPhysicalUsageBytes",
        1,
        1,
        "Physical disk usage, reservations not counted",
        "in bytes",
    ),
    "iops": ("controllerNumIops", 1, 1, "Storage I/O operations per second", "per second"),
    "io_latency_seconds": (
        "controllerAvgIoLatencyuSecs",
        1,
        1000000,
        "Average latency of a storage I/O operation, in seconds",
        "in microseconds, divided by 1000000",
    ),
    "io_throughput_bytes_per_second": (
        "controllerIoBandwidthkBps",
        1000,
        1,
        "Storage I/O throughput, in bytes per second",
        "in kB per second, multiplied by 1000",
    ),
}


def container_stats_path(container_ext_id: str) -> str:
    return f"/api/clustermgmt/v4.2/stats/storage-containers/{container_ext_id}"


def container_labels(container: dict, names: Names) -> list[str]:
    return [
        *cluster_labels(names, str(container.get("clusterExtId", ""))),
        str(container.get("name", "")),
    ]


def collect_container_settings(client: Client, names: Names) -> list[Metric]:
    return container_settings_metrics(client.read_list(STORAGE_CONTAINERS), names)


def container_settings_metrics(containers: list[dict], names: Names) -> list[Metric]:
    source = "Source: clustermgmt storage-containers"
    replication_factor = GaugeMetricFamily(
        "nutscope_storage_container_replication_factor",
        "Replication factor of the storage container: the number of copies of its data. "
        f"{source}, replicationFactor.",
        labels=LABELS,
    )
    compression = GaugeMetricFamily(
        "nutscope_storage_container_compression_enabled",
        "1 when compression is enabled for the storage container, 0 when it is not. "
        f"{source}, isCompressionEnabled.",
        labels=LABELS,
    )
    erasure_coding = GaugeMetricFamily(
        "nutscope_storage_container_erasure_coding",
        "Always 1. One series per storage container. erasure_coding is ON or OFF. The "
        f"specification also allows NONE. {source}, erasureCode.",
        labels=[*LABELS, "erasure_coding"],
    )
    on_disk_dedup = GaugeMetricFamily(
        "nutscope_storage_container_on_disk_dedup",
        "Always 1. One series per storage container. on_disk_dedup is OFF, or "
        "POST_PROCESS when deduplication on disk is enabled. The specification also "
        f"allows NONE. {source}, onDiskDedup.",
        labels=[*LABELS, "on_disk_dedup"],
    )
    encryption = GaugeMetricFamily(
        "nutscope_storage_container_software_encryption_enabled",
        "1 when software encryption is enabled for the storage container, 0 when it is "
        f"not. {source}, isSoftwareEncryptionEnabled.",
        labels=LABELS,
    )
    marked_for_removal = GaugeMetricFamily(
        "nutscope_storage_container_marked_for_removal",
        "1 when the storage container is marked for removal: it is about to be "
        f"destroyed. 0 when it is not. {source}, isMarkedForRemoval.",
        labels=LABELS,
    )
    for container in containers:
        labels = container_labels(container, names)
        if container.get("replicationFactor") is not None:
            replication_factor.add_metric(labels, container["replicationFactor"])
        if container.get("isCompressionEnabled") is not None:
            compression.add_metric(labels, int(container["isCompressionEnabled"]))
        if container.get("erasureCode") is not None:
            erasure_coding.add_metric([*labels, str(container["erasureCode"])], 1)
        if container.get("onDiskDedup") is not None:
            on_disk_dedup.add_metric([*labels, str(container["onDiskDedup"])], 1)
        if container.get("isSoftwareEncryptionEnabled") is not None:
            encryption.add_metric(labels, int(container["isSoftwareEncryptionEnabled"]))
        if container.get("isMarkedForRemoval") is not None:
            marked_for_removal.add_metric(labels, int(container["isMarkedForRemoval"]))
    return [
        replication_factor,
        compression,
        erasure_coding,
        on_disk_dedup,
        encryption,
        marked_for_removal,
    ]


def collect_container_stats(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    containers = client.read_list(STORAGE_CONTAINERS)
    query = window_query(now())
    answers = []
    for container in containers:
        if "containerExtId" in container:
            path = container_stats_path(container["containerExtId"])
            answers.append((container_labels(container, names), client.read_one(path + query)))
    return container_stat_metrics(answers)


def container_stat_metrics(answers: list[tuple[list[str], dict]]) -> list[Metric]:
    metrics: list[Metric] = []
    for end, (field, multiply, divide, what, unit) in STATISTICS.items():
        metric = GaugeMetricFamily(
            f"nutscope_storage_container_{end}",
            f"{what}, newest sample of the last {WINDOW.seconds // 60} minutes. "
            f"Source: clustermgmt storage-container statistics, {field}, {unit}.",
            labels=LABELS,
        )
        for label_values, answer in answers:
            value = newest_value(answer.get(field))
            if value is not None:
                metric.add_metric(label_values, value * multiply / divide)
        metrics.append(metric)
    return metrics
