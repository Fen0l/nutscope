import urllib.parse
from collections import Counter
from datetime import datetime, timedelta

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.capacity import newest_value, utc_now
from nutscope.clusters import Names
from nutscope.prism import Client, RequestFailed

FILE_SERVERS = "/api/files/v4.0/config/file-servers"
NOT_AVAILABLE = 503
WINDOW = timedelta(minutes=30)
SAMPLING_SECONDS = 300
GIB = 1024**3


def mount_targets_path(ext_id: str) -> str:
    return f"{FILE_SERVERS}/{ext_id}/mount-targets"


def snapshot_schedules_path(ext_id: str) -> str:
    return f"{FILE_SERVERS}/{ext_id}/snapshot-schedules"


def partner_servers_path(ext_id: str) -> str:
    return f"{FILE_SERVERS}/{ext_id}/partner-servers"


def dns_records_path(ext_id: str) -> str:
    return f"{FILE_SERVERS}/{ext_id}/dns-records"


def stats_path(ext_id: str) -> str:
    return f"/api/files/v4.0/stats/file-servers/{ext_id}"


# The Files statistics answer 400 when $statType is given.
def window_query(now: datetime) -> str:
    start = urllib.parse.quote((now - WINDOW).isoformat(timespec="seconds"))
    end = urllib.parse.quote(now.isoformat(timespec="seconds"))
    return f"?$startTime={start}&$endTime={end}&$samplingInterval={SAMPLING_SECONDS}"


# One request for the list, then two per file server: its shares and its statistics.
def collect_file_servers(client: Client, names: Names) -> list[Metric]:
    try:
        servers = client.read_list(FILE_SERVERS)
    except RequestFailed as error:
        if error.status != NOT_AVAILABLE:
            raise
        return [available_metric(False)]
    query = window_query(utc_now())
    shares = {s["extId"]: client.read_list(mount_targets_path(s["extId"])) for s in servers}
    stats = {s["extId"]: client.read_one(stats_path(s["extId"]) + query) for s in servers}
    return [available_metric(True), *file_server_metrics(servers, shares, stats)]


def available_metric(available: bool) -> Metric:
    return GaugeMetricFamily(
        "nutscope_files_available",
        "1 when Prism Central answers for Nutanix Files, 0 when it does not. Source: files "
        "config/file-servers: 0 when the list answers 503, as it does on a Prism Central "
        "that manages no file server, 1 when it answers.",
        value=int(available),
    )


STATISTICS = {
    "nutscope_files_server_latency_seconds": (
        "averageLatencyUs",
        1e-6,
        "Average access latency of this file server, in seconds. Source: files "
        "stats/file-servers, newest value of averageLatencyUs, given in microseconds.",
    ),
    "nutscope_files_server_connections": (
        "numberOfConnections",
        1,
        "Number of active connections to this file server. Source: files "
        "stats/file-servers, newest value of numberOfConnections.",
    ),
    "nutscope_files_server_files": (
        "numberOfFiles",
        1,
        "Number of files on this file server. Source: files stats/file-servers, newest "
        "value of numberOfFiles.",
    ),
}


def file_server_metrics(
    servers: list[dict], shares: dict[str, list[dict]], stats: dict[str, dict]
) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_files_server_info",
        "Always 1. One series per file server. Source: files config/file-servers, name.",
        labels=["file_server"],
    )
    count = GaugeMetricFamily(
        "nutscope_files_shares",
        "Number of shares of this file server, per protocol and state. Source: files "
        "config/file-servers mount-targets, protocol and state.",
        labels=["file_server", "protocol", "state"],
    )
    size = GaugeMetricFamily(
        "nutscope_files_shares_max_size_bytes",
        "Sum of the maximum sizes of the shares of this file server, in bytes. Source: "
        "files config/file-servers mount-targets, maxSizeGB, given in GiB.",
        labels=["file_server"],
    )
    statistics = {
        name: GaugeMetricFamily(name, text, labels=["file_server"])
        for name, (_, _, text) in STATISTICS.items()
    }
    for server in servers:
        ext_id = server["extId"]
        name = str(server.get("name") or ext_id)
        info.add_metric([name], 1)
        mine = shares.get(ext_id, [])
        counts = Counter((str(s.get("protocol", "")), str(s.get("state", ""))) for s in mine)
        for labels, number in sorted(counts.items()):
            count.add_metric([name, *labels], number)
        sizes = [s["maxSizeGB"] for s in mine if s.get("maxSizeGB") is not None]
        if sizes:
            size.add_metric([name], sum(sizes) * GIB)
        for metric_name, (field, factor, _) in STATISTICS.items():
            value = newest_value(stats.get(ext_id, {}).get(field))
            if value is not None:
                statistics[metric_name].add_metric([name], value * factor)
    return [info, count, size, *statistics.values()]


# The list of file servers, shared with collect_file_servers within one refresh, then three
# requests per file server: its snapshot schedules, its partner servers and its DNS records.
# File servers are deployed one by one by an administrator, which keeps their list short.
# Each of the three is a list read by pages of 100: one request unless it holds more.
def collect_file_server_settings(client: Client, names: Names) -> list[Metric]:
    try:
        servers = client.read_list(FILE_SERVERS)
    except RequestFailed as error:
        if error.status != NOT_AVAILABLE:
            raise
        return []
    schedules = {s["extId"]: client.read_list(snapshot_schedules_path(s["extId"])) for s in servers}
    partners = {s["extId"]: client.read_list(partner_servers_path(s["extId"])) for s in servers}
    records = {s["extId"]: client.read_list(dns_records_path(s["extId"])) for s in servers}
    return file_server_settings_metrics(servers, schedules, partners, records)


def file_server_settings_metrics(
    servers: list[dict],
    schedules: dict[str, list[dict]],
    partners: dict[str, list[dict]],
    records: dict[str, list[dict]],
) -> list[Metric]:
    schedule_count = GaugeMetricFamily(
        "nutscope_files_snapshot_schedules",
        "Number of snapshot schedules of this file server, per type. Source: files "
        "config/file-servers snapshot-schedules, type.",
        labels=["file_server", "type"],
    )
    retention = GaugeMetricFamily(
        "nutscope_files_snapshot_schedules_max_retention",
        "Sum of the maximum numbers of snapshots kept locally by the snapshot schedules of "
        "this file server, per type. Source: files config/file-servers snapshot-schedules, "
        "maxRetentionCount.",
        labels=["file_server", "type"],
    )
    partner_count = GaugeMetricFamily(
        "nutscope_files_partner_servers",
        "Number of partner servers of this file server with this name, type and connection "
        "status. 1 unless two share a name. Source: files config/file-servers "
        "partner-servers, name, partnerType and vendorProperties.connectionStatus.",
        labels=["file_server", "partner_server", "partner_type", "connection_status"],
    )
    record_count = GaugeMetricFamily(
        "nutscope_files_dns_records",
        "Number of DNS records of this file server, verified on the DNS server or not. "
        "Source: files config/file-servers dns-records, isVerified.",
        labels=["file_server", "verified"],
    )
    for server in servers:
        ext_id = server["extId"]
        name = str(server.get("name") or ext_id)
        mine = schedules.get(ext_id, [])
        for kind, number in sorted(Counter(str(s.get("type") or "") for s in mine).items()):
            schedule_count.add_metric([name, kind], number)
        kept: Counter[str] = Counter()
        for schedule in mine:
            if schedule.get("maxRetentionCount") is not None:
                kept[str(schedule.get("type") or "")] += schedule["maxRetentionCount"]
        for kind, number in sorted(kept.items()):
            retention.add_metric([name, kind], number)
        for labels, number in sorted(
            Counter(map(partner_labels, partners.get(ext_id, []))).items()
        ):
            partner_count.add_metric([name, *labels], number)
        verified = Counter(
            "true" if record["isVerified"] else "false"
            for record in records.get(ext_id, [])
            if record.get("isVerified") is not None
        )
        for state, number in sorted(verified.items()):
            record_count.add_metric([name, state], number)
    return [schedule_count, retention, partner_count, record_count]


def partner_labels(partner: dict) -> tuple[str, str, str]:
    properties = partner.get("vendorProperties") or {}
    return (
        str(partner.get("name") or ""),
        str(partner.get("partnerType") or ""),
        str(properties.get("connectionStatus") or ""),
    )
