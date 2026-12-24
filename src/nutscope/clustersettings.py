from collections import Counter

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import CLUSTERS, Names, cluster_labels
from nutscope.prism import Client

LABELS = ["cluster", "cluster_ext_id"]


def snmp_path(cluster_ext_id: str) -> str:
    return f"{CLUSTERS}/{cluster_ext_id}/snmp"


def rsyslog_servers_path(cluster_ext_id: str) -> str:
    return f"{CLUSTERS}/{cluster_ext_id}/rsyslog-servers"


def rackable_units_path(cluster_ext_id: str) -> str:
    return f"{CLUSTERS}/{cluster_ext_id}/rackable-units"


def cvms_path(cluster_ext_id: str) -> str:
    return f"{CLUSTERS}/{cluster_ext_id}/cvms"


# Only AOS clusters are asked. Prism Central is in the list of clusters as well.
def aos_clusters(client: Client) -> list[str]:
    return [
        cluster["extId"]
        for cluster in client.read_list(CLUSTERS)
        if "extId" in cluster
        and "AOS" in ((cluster.get("config") or {}).get("clusterFunction") or [])
    ]


# The list of clusters, then one request per AOS cluster.
def collect_snmp(client: Client, names: Names) -> list[Metric]:
    answers = {ext_id: client.read_one(snmp_path(ext_id)) for ext_id in aos_clusters(client)}
    return snmp_metrics(answers, names)


def snmp_metrics(answers: dict[str, dict], names: Names) -> list[Metric]:
    enabled = GaugeMetricFamily(
        "nutscope_clustersettings_snmp_enabled",
        "1 when SNMP is enabled on the cluster, 0 when it is not. Source: clustermgmt "
        "cluster snmp, isEnabled.",
        labels=LABELS,
    )
    traps = GaugeMetricFamily(
        "nutscope_clustersettings_snmp_traps",
        "Number of SNMP trap receivers of the cluster, per SNMP version. No series when "
        "the answer holds no trap. Source: clustermgmt cluster snmp, traps and their "
        "version.",
        labels=[*LABELS, "version"],
    )
    users = GaugeMetricFamily(
        "nutscope_clustersettings_snmp_users",
        "Number of SNMP users of the cluster. No series when the answer has no list of "
        "users. Source: clustermgmt cluster snmp, users.",
        labels=LABELS,
    )
    for ext_id, answer in answers.items():
        labels = cluster_labels(names, ext_id)
        if answer.get("isEnabled") is not None:
            enabled.add_metric(labels, int(answer["isEnabled"]))
        versions = Counter(str(trap.get("version", "")) for trap in answer.get("traps") or [])
        for version, number in sorted(versions.items()):
            traps.add_metric([*labels, version], number)
        if answer.get("users") is not None:
            users.add_metric(labels, len(answer["users"]))
    return [enabled, traps, users]


# The list of clusters, then one request per AOS cluster.
def collect_rsyslog_servers(client: Client, names: Names) -> list[Metric]:
    servers = {
        ext_id: client.read_list(rsyslog_servers_path(ext_id)) for ext_id in aos_clusters(client)
    }
    return rsyslog_server_metrics(servers, names)


def rsyslog_server_metrics(servers: dict[str, list[dict]], names: Names) -> list[Metric]:
    total = GaugeMetricFamily(
        "nutscope_clustersettings_rsyslog_servers",
        "Number of remote syslog servers the cluster sends its logs to. 0 when the list "
        "is empty. Source: clustermgmt cluster rsyslog-servers, number of items.",
        labels=LABELS,
    )
    per_protocol = GaugeMetricFamily(
        "nutscope_clustersettings_rsyslog_servers_per_protocol",
        "Number of remote syslog servers of the cluster, per network protocol. Source: "
        "clustermgmt cluster rsyslog-servers, networkProtocol.",
        labels=[*LABELS, "protocol"],
    )
    for ext_id, mine in servers.items():
        labels = cluster_labels(names, ext_id)
        total.add_metric(labels, len(mine))
        protocols = Counter(str(server.get("networkProtocol", "")) for server in mine)
        for protocol, number in sorted(protocols.items()):
            per_protocol.add_metric([*labels, protocol], number)
    return [total, per_protocol]


# The list of clusters, then one request per AOS cluster.
def collect_rackable_units(client: Client, names: Names) -> list[Metric]:
    units = {
        ext_id: client.read_list(rackable_units_path(ext_id)) for ext_id in aos_clusters(client)
    }
    return rackable_unit_metrics(units, names)


def rackable_unit_metrics(units: dict[str, list[dict]], names: Names) -> list[Metric]:
    count = GaugeMetricFamily(
        "nutscope_clustersettings_rackable_units",
        "Number of rackable units of the cluster, the blocks that hold its nodes, per "
        "model. Source: clustermgmt cluster rackable-units, modelName.",
        labels=[*LABELS, "model"],
    )
    nodes = GaugeMetricFamily(
        "nutscope_clustersettings_rackable_unit_nodes",
        "Number of nodes in the rackable units of the cluster, per model. Source: "
        "clustermgmt cluster rackable-units, nodes and modelName.",
        labels=[*LABELS, "model"],
    )
    for ext_id, mine in units.items():
        labels = cluster_labels(names, ext_id)
        units_per_model: Counter[str] = Counter()
        nodes_per_model: Counter[str] = Counter()
        for unit in mine:
            model = str(unit.get("modelName", ""))
            units_per_model[model] += 1
            if unit.get("nodes") is not None:
                nodes_per_model[model] += len(unit["nodes"])
        for model, number in sorted(units_per_model.items()):
            count.add_metric([*labels, model], number)
        for model, number in sorted(nodes_per_model.items()):
            nodes.add_metric([*labels, model], number)
    return [count, nodes]


CVM_MEMORY = (
    "as Prism Central gives it. The name of the field says bytes and the specification "
    "states no unit: nothing is converted. Source: clustermgmt cluster cvms, memorySizeBytes."
)
CVM_VCPUS = "Source: clustermgmt cluster cvms, numVcpus."
CVM_FIGURES = {
    "nutscope_clustersettings_cvm_memory_bytes": (
        "memorySizeBytes",
        sum,
        f"Sum of the memory of the controller VMs of the cluster, {CVM_MEMORY}",
    ),
    "nutscope_clustersettings_cvm_memory_smallest_bytes": (
        "memorySizeBytes",
        min,
        f"Memory of the smallest controller VM of the cluster, {CVM_MEMORY}",
    ),
    "nutscope_clustersettings_cvm_memory_largest_bytes": (
        "memorySizeBytes",
        max,
        f"Memory of the largest controller VM of the cluster, {CVM_MEMORY}",
    ),
    "nutscope_clustersettings_cvm_vcpus": (
        "numVcpus",
        sum,
        f"Sum of the vCPUs of the controller VMs of the cluster. {CVM_VCPUS}",
    ),
    "nutscope_clustersettings_cvm_vcpus_smallest": (
        "numVcpus",
        min,
        f"Number of vCPUs of the controller VM of the cluster that has the fewest. {CVM_VCPUS}",
    ),
    "nutscope_clustersettings_cvm_vcpus_largest": (
        "numVcpus",
        max,
        f"Number of vCPUs of the controller VM of the cluster that has the most. {CVM_VCPUS}",
    ),
}


# The list of clusters, then one request per AOS cluster.
def collect_cvms(client: Client, names: Names) -> list[Metric]:
    cvms = {ext_id: client.read_list(cvms_path(ext_id)) for ext_id in aos_clusters(client)}
    return cvm_metrics(cvms, names)


def cvm_metrics(cvms: dict[str, list[dict]], names: Names) -> list[Metric]:
    count = GaugeMetricFamily(
        "nutscope_clustersettings_cvms",
        "Number of controller VMs of the cluster. Source: clustermgmt cluster cvms, "
        "number of items.",
        labels=LABELS,
    )
    metrics = [count]
    for ext_id, mine in cvms.items():
        count.add_metric(cluster_labels(names, ext_id), len(mine))
    for name, (field, summary, text) in CVM_FIGURES.items():
        metric = GaugeMetricFamily(name, text, labels=LABELS)
        for ext_id, mine in cvms.items():
            values = [cvm[field] for cvm in mine if cvm.get(field) is not None]
            if values:
                metric.add_metric(cluster_labels(names, ext_id), summary(values))
        metrics.append(metric)
    return metrics
