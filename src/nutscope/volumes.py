from collections import Counter

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

VOLUME_GROUPS = "/api/volumes/v4.2/config/volume-groups"
ISCSI_CLIENTS = "/api/volumes/v4.2/config/iscsi-clients"

LABELS = ["cluster", "cluster_ext_id"]


def collect_volume_groups(client: Client, names: Names) -> list[Metric]:
    return volume_group_metrics(client.read_list(VOLUME_GROUPS), names)


def volume_group_metrics(volume_groups: list[dict], names: Names) -> list[Metric]:
    counts: Counter = Counter()
    for volume_group in volume_groups:
        key = (
            *cluster_labels(names, str(volume_group.get("clusterReference") or "")),
            str(volume_group.get("usageType") or ""),
            str(volume_group.get("sharingStatus") or ""),
            str(volume_group.get("attachmentType") or ""),
            str(volume_group.get("protocol") or ""),
        )
        counts[key] += 1

    metric = GaugeMetricFamily(
        "nutscope_volumes_volume_groups",
        "Number of volume groups of the cluster with these values. usage_type is USER, "
        "INTERNAL, TEMPORARY or BACKUP_TARGET. sharing_status is SHARED or NOT_SHARED. "
        "attachment_type is NONE, DIRECT for a VM or EXTERNAL for an iSCSI or NVMe-TCP "
        "client. protocol is NOT_ASSIGNED, ISCSI or NVMF. A value is empty when Prism "
        "Central does not return the field. Source: volumes volume-groups, "
        "clusterReference, usageType, sharingStatus, attachmentType and protocol.",
        labels=[*LABELS, "usage_type", "sharing_status", "attachment_type", "protocol"],
    )
    for key in sorted(counts):
        metric.add_metric(key, counts[key])
    return [metric]


def collect_iscsi_clients(client: Client, names: Names) -> list[Metric]:
    return iscsi_client_metrics(client.read_list(ISCSI_CLIENTS), names)


def iscsi_client_metrics(iscsi_clients: list[dict], names: Names) -> list[Metric]:
    counts: Counter = Counter()
    for iscsi_client in iscsi_clients:
        attached = "true" if iscsi_client.get("attachedTargets") else "false"
        cluster = cluster_labels(names, str(iscsi_client.get("clusterReference") or ""))
        counts[(*cluster, attached)] += 1

    metric = GaugeMetricFamily(
        "nutscope_volumes_iscsi_clients",
        "Number of iSCSI clients known to the cluster. An iSCSI client is an initiator "
        "that can be attached to a volume group as an external attachment. attached "
        "is true when the client is attached to at least one target of a volume group, "
        "false when attachedTargets is empty or missing. Source: volumes iscsi-clients, "
        "clusterReference and attachedTargets.",
        labels=[*LABELS, "attached"],
    )
    for key in sorted(counts):
        metric.add_metric(key, counts[key])
    return [metric]
