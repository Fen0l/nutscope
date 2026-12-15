from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.prism import Client

CLUSTERS = "/api/clustermgmt/v4.2/config/clusters"

Names = dict[str, str]


def read_names(client: Client) -> Names:
    return {
        cluster["extId"]: cluster["name"]
        for cluster in client.read_list(CLUSTERS)
        if "extId" in cluster and "name" in cluster
    }


def name_metrics(names: Names) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_cluster_info",
        "Always 1. One series per cluster that Prism Central manages, Prism Central "
        "included. Source: clustermgmt clusters, name and extId.",
        labels=["cluster", "cluster_ext_id"],
    )
    for ext_id in sorted(names):
        info.add_metric(cluster_labels(names, ext_id), 1)
    return [info]


def cluster_labels(names: Names, ext_id: str) -> list[str]:
    return [names.get(ext_id, ext_id), ext_id]
