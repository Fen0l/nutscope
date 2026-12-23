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
