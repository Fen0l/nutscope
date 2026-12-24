import urllib.parse
from collections import Counter
from datetime import datetime, timedelta

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.capacity import Now, host_labels, newest_value, utc_now
from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

DISKS = "/api/clustermgmt/v4.2/config/disks"
HOST_NICS = "/api/clustermgmt/v4.2/config/host-nics"
HOSTS = "/api/clustermgmt/v4.2/config/hosts"

LABELS = ["cluster", "cluster_ext_id"]
DISK_LABELS = [*LABELS, "host", "disk", "serial_number"]
NIC_LABELS = [*LABELS, "host", "nic"]
HOST_LABELS = [*LABELS, "host"]
DISK_STAT_LABELS = [*LABELS, "host", "disk"]

DISK_STATS_WINDOW = timedelta(minutes=30)
DISK_STATS_SAMPLING_SECONDS = 300
MAX_DISKS_WITH_STATISTICS = 50

DISK_STATISTICS = {
    "capacity_bytes": ("diskCapacityBytes", 1, 1, "Storage capacity of the disk", "in bytes", ""),
    "usage_bytes": ("diskUsageBytes", 1, 1, "Storage in use on the disk", "in bytes", ""),
    "free_bytes": ("diskFreeBytes", 1, 1, "Free storage of the disk", "in bytes", ""),
    "usage_ratio": (
        "diskUsagePpm",
        1,
        1000000,
        "Disk space used, as a share between 0 and 1",
        "in parts per million, divided by 1000000",
        "The specification does not say of which total.",
    ),
    "iops": ("diskNumIops", 1, 1, "I/O operations of the disk per second", "per second", ""),
    "read_iops": ("diskReadIops", 1, 1, "Read operations of the disk per second", "per second", ""),
    "write_iops": (
        "diskWriteIops",
        1,
        1,
        "Write operations of the disk per second",
        "per second",
        "",
    ),
    "io_latency_seconds": (
        "diskAvgIoLatencyMicrosec",
        1,
        1000000,
        "Average I/O latency of the disk, in seconds",
        "in microseconds, divided by 1000000",
        "The unit comes from the name of the field, the specification states none.",
    ),
    "io_throughput_bytes_per_second": (
        "diskIoBandwidthkbps",
        1000,
        1,
        "I/O throughput of the disk, in bytes per second",
        "in kB per second, multiplied by 1000",
        "kB is taken as 1000 bytes.",
    ),
}

LINK_UP = {"1": 1, "0": 0}


def collect_disks(client: Client, names: Names) -> list[Metric]:
    return disk_metrics(client.read_list(DISKS), names)


def disk_metrics(disks: list[dict], names: Names) -> list[Metric]:
    status = GaugeMetricFamily(
        "nutscope_hardware_disk_status",
        "Always 1. One series per disk. status is NORMAL for a disk in its normal state, "
        "other values are MARKED_FOR_REMOVAL_BUT_NOT_DETACHABLE, DETACHABLE and "
        "DATA_MIGRATION_INITIATED: they follow the removal of a disk, none of them says "
        "that a disk failed. online is false for a disk that is offline. unhealthy is "
        "true for a disk that is unhealthy. A label is empty when the answer lacks the "
        "field. disk is the slot of the disk in its host, or its serial number when no "
        "slot is given. Source: clustermgmt disks, status, storageTier, "
        "diskAdvanceConfig.isOnline, diskAdvanceConfig.isUnhealthy, location and "
        "serialNumber.",
        labels=[*DISK_LABELS, "storage_tier", "status", "online", "unhealthy"],
    )
    size = GaugeMetricFamily(
        "nutscope_hardware_disk_size_bytes",
        "Size of the disk, in bytes. Source: clustermgmt disks, diskSizeBytes.",
        labels=[*DISK_LABELS, "storage_tier"],
    )
    physical = GaugeMetricFamily(
        "nutscope_hardware_disk_physical_capacity_bytes",
        "Physical capacity of the disk, in bytes. Source: clustermgmt disks, "
        "physicalCapacityBytes.",
        labels=[*DISK_LABELS, "storage_tier"],
    )
    count = GaugeMetricFamily(
        "nutscope_hardware_disks",
        "Number of disks of the cluster with this storage tier and this status, counted "
        "in the disks list. Source: clustermgmt disks, storageTier and status.",
        labels=[*LABELS, "storage_tier", "status"],
    )
    counted: Counter[tuple[str, str, str]] = Counter()
    for disk in disks:
        cluster_ext_id = str(disk.get("clusterExtId", ""))
        tier = str(disk.get("storageTier", ""))
        state = str(disk.get("status", ""))
        advanced = disk.get("diskAdvanceConfig") or {}
        labels = disk_labels(disk, names)

        flags = [yes_or_no(advanced.get("isOnline")), yes_or_no(advanced.get("isUnhealthy"))]
        status.add_metric([*labels, tier, state, *flags], 1)
        if disk.get("diskSizeBytes") is not None:
            size.add_metric([*labels, tier], disk["diskSizeBytes"])
        if disk.get("physicalCapacityBytes") is not None:
            physical.add_metric([*labels, tier], disk["physicalCapacityBytes"])
        counted[(cluster_ext_id, tier, state)] += 1

    for (cluster_ext_id, tier, state), number in sorted(counted.items()):
        count.add_metric([*cluster_labels(names, cluster_ext_id), tier, state], number)
    return [status, size, physical, count]


def disk_labels(disk: dict, names: Names) -> list[str]:
    host = str(disk.get("hostName") or disk.get("nodeExtId", ""))
    serial_number = str(disk.get("serialNumber", ""))
    slot = disk.get("location")
    name = serial_number if slot is None else str(slot)
    cluster_ext_id = str(disk.get("clusterExtId", ""))
    return [*cluster_labels(names, cluster_ext_id), host, name, serial_number]


def disk_stats_path(ext_id: str) -> str:
    return f"/api/clustermgmt/v4.2/stats/disks/{ext_id}"


def disk_stats_query(now: datetime) -> str:
    start = urllib.parse.quote((now - DISK_STATS_WINDOW).isoformat(timespec="seconds"))
    end = urllib.parse.quote(now.isoformat(timespec="seconds"))
    interval = DISK_STATS_SAMPLING_SECONDS
    return f"?$startTime={start}&$endTime={end}&$samplingInterval={interval}&$statType=AVG"


def has_a_name(disk: dict) -> bool:
    return "extId" in disk and bool(disk.get("hostName")) and disk.get("location") is not None


def collect_disk_stats(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    disks = [disk for disk in client.read_list(DISKS) if has_a_name(disk)]
    if len(disks) > MAX_DISKS_WITH_STATISTICS:
        return disk_stat_metrics([])
    query = disk_stats_query(now())
    answers = []
    for disk in disks:
        labels = disk_labels(disk, names)[:-1]
        answers.append((labels, client.read_one(disk_stats_path(disk["extId"]) + query)))
    return disk_stat_metrics(answers)


def disk_stat_metrics(answers: list[tuple[list[str], dict]]) -> list[Metric]:
    metrics: list[Metric] = []
    minutes = DISK_STATS_WINDOW.seconds // 60
    sample = DISK_STATS_SAMPLING_SECONDS // 60
    for end, (field, multiply, divide, what, unit, remark) in DISK_STATISTICS.items():
        metric = GaugeMetricFamily(
            f"nutscope_hardware_disk_{end}",
            f"{what}, average of the newest {sample} minute sample of the last {minutes} "
            "minutes. disk is the slot of the disk in its host. A disk without a slot or "
            "without a host name gives no series. One request per disk, bounded by the "
            "disks list: with more than "
            f"{MAX_DISKS_WITH_STATISTICS} such disks no statistics are asked and there is "
            f"no series. Source: clustermgmt disk statistics, {field}, {unit}."
            + (f" {remark}" if remark else ""),
            labels=DISK_STAT_LABELS,
        )
        for label_values, answer in answers:
            value = newest_value(answer.get(field))
            if value is not None:
                metric.add_metric(label_values, value * multiply / divide)
        metrics.append(metric)
    return metrics


def yes_or_no(value: bool | None) -> str:
    if value is None:
        return ""
    return "true" if value else "false"


def collect_nics(client: Client, names: Names) -> list[Metric]:
    nics = client.read_list(HOST_NICS)
    host_names = {
        host["extId"]: host["hostName"]
        for host in client.read_list(HOSTS)
        if "extId" in host and host.get("hostName")
    }
    return nic_metrics(nics, host_names, names)


def nic_metrics(nics: list[dict], host_names: dict[str, str], names: Names) -> list[Metric]:
    link_up = GaugeMetricFamily(
        "nutscope_hardware_nic_link_up",
        "1 when the link of the port is up, 0 when it is down. A port with nothing "
        "plugged in is down too. Prism Central gives the text 1 or 0. The specification "
        "does not list these values: 0 was seen on a port with a link speed of 0. Any "
        "other text gives no series. Source: clustermgmt host-nics, interfaceStatus.",
        labels=NIC_LABELS,
    )
    speed = GaugeMetricFamily(
        "nutscope_hardware_nic_link_speed_bits_per_second",
        "Current speed of the link, in bits per second. Source: clustermgmt host-nics, "
        "linkSpeedInKbps, in kilobits per second, multiplied by 1000.",
        labels=NIC_LABELS,
    )
    capacity = GaugeMetricFamily(
        "nutscope_hardware_nic_link_capacity_bits_per_second",
        "Highest speed the link can be set to, in bits per second. Source: clustermgmt "
        "host-nics, linkCapacityInMbps, in megabits per second, multiplied by 1000000.",
        labels=NIC_LABELS,
    )
    mtu = GaugeMetricFamily(
        "nutscope_hardware_nic_mtu_bytes",
        "Maximum transmission unit of the port, in bytes. Source: clustermgmt "
        "host-nics, mtuInBytes.",
        labels=NIC_LABELS,
    )
    for nic in nics:
        host_ext_id = str(nic.get("nodeUuid", ""))
        labels = [
            *cluster_labels(names, str(nic.get("clusterExtId", ""))),
            host_names.get(host_ext_id, host_ext_id),
            str(nic.get("name", "")),
        ]
        if nic.get("interfaceStatus") in LINK_UP:
            link_up.add_metric(labels, LINK_UP[nic["interfaceStatus"]])
        if nic.get("linkSpeedInKbps") is not None:
            speed.add_metric(labels, nic["linkSpeedInKbps"] * 1000)
        if nic.get("linkCapacityInMbps") is not None:
            capacity.add_metric(labels, nic["linkCapacityInMbps"] * 1000000)
        if nic.get("mtuInBytes") is not None:
            mtu.add_metric(labels, nic["mtuInBytes"])
    return [link_up, speed, capacity, mtu]


def collect_hosts(client: Client, names: Names) -> list[Metric]:
    return host_metrics(client.read_list(HOSTS), names)


def add_flag(metric: GaugeMetricFamily, labels: list[str], value: bool | None) -> None:
    if value is not None:
        metric.add_metric(labels, int(value))


def host_metrics(hosts: list[dict], names: Names) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_hardware_host_info",
        "Always 1. One series per host. hypervisor_type is the type of the hypervisor, "
        "such as AHV. hypervisor_version is the full name of the hypervisor, which holds "
        "its version. model is the model name of the rackable unit, serial_number the "
        "serial number of the node and cpu_model the model name of the CPU. A label is "
        "empty when the answer lacks the field. Source: clustermgmt hosts, "
        "hypervisor.type, hypervisor.fullName, blockModel, nodeSerial and cpuModel.",
        labels=[
            *HOST_LABELS,
            "hypervisor_type",
            "hypervisor_version",
            "model",
            "serial_number",
            "cpu_model",
        ],
    )
    hypervisor_state = GaugeMetricFamily(
        "nutscope_hardware_host_hypervisor_state",
        "Always 1. state is ACROPOLIS_NORMAL for a hypervisor in its normal state. "
        "Other values are ENTERING_MAINTENANCE_MODE, ENTERED_MAINTENANCE_MODE, "
        "RESERVED_FOR_HA_FAILOVER, ENTERING_MAINTENANCE_MODE_FROM_HA_FAILOVER, "
        "RESERVING_FOR_HA_FAILOVER, HA_FAILOVER_SOURCE, HA_FAILOVER_TARGET, "
        "HA_HEALING_SOURCE and HA_HEALING_TARGET. Source: clustermgmt hosts, "
        "hypervisor.state.",
        labels=[*HOST_LABELS, "state"],
    )
    connected = GaugeMetricFamily(
        "nutscope_hardware_host_hypervisor_connected",
        "1 when Acropolis is connected to the hypervisor of the host, 0 for any other "
        "value. The values are CONNECTED and DISCONNECTED. Source: clustermgmt hosts, "
        "hypervisor.acropolisConnectionState.",
        labels=HOST_LABELS,
    )
    maintenance = GaugeMetricFamily(
        "nutscope_hardware_host_controller_vm_in_maintenance_mode",
        "1 when the controller VM of the host is in maintenance mode, else 0. Source: "
        "clustermgmt hosts, controllerVm.isInMaintenanceMode.",
        labels=HOST_LABELS,
    )
    secure_boot = GaugeMetricFamily(
        "nutscope_hardware_host_secure_boot_enabled",
        "1 when the host was started with secure boot, else 0. Source: clustermgmt "
        "hosts, isSecureBooted.",
        labels=HOST_LABELS,
    )
    boot = GaugeMetricFamily(
        "nutscope_hardware_host_boot_timestamp_seconds",
        "When the host was started, in seconds since the epoch. The name of the field "
        "says microseconds and the value is divided by 1000000. The specification "
        "describes the field as a boot time in seconds. Source: clustermgmt hosts, "
        "bootTimeUsecs.",
        labels=HOST_LABELS,
    )
    for host in hosts:
        labels = host_labels(host, names)
        hypervisor = host.get("hypervisor") or {}
        about = [
            hypervisor.get("type"),
            hypervisor.get("fullName"),
            host.get("blockModel"),
            host.get("nodeSerial"),
            host.get("cpuModel"),
        ]
        if any(value is not None for value in about):
            info.add_metric([*labels, *("" if value is None else str(value) for value in about)], 1)
        if "state" in hypervisor:
            hypervisor_state.add_metric([*labels, str(hypervisor["state"])], 1)
        if "acropolisConnectionState" in hypervisor:
            connected.add_metric(labels, int(hypervisor["acropolisConnectionState"] == "CONNECTED"))
        add_flag(maintenance, labels, (host.get("controllerVm") or {}).get("isInMaintenanceMode"))
        add_flag(secure_boot, labels, host.get("isSecureBooted"))
        if host.get("bootTimeUsecs") is not None:
            boot.add_metric(labels, host["bootTimeUsecs"] / 1000000)
    return [info, hypervisor_state, connected, maintenance, secure_boot, boot]
