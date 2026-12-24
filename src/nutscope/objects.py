from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.capacity import Now, newest_value, utc_now
from nutscope.clusters import Names, cluster_labels
from nutscope.files import WINDOW, window_query
from nutscope.prism import Client

OBJECT_STORES = "/api/objects/v4.0/config/object-stores"
GIB = 1024**3
LABELS = ["cluster", "cluster_ext_id", "object_store"]
METHODS = {
    "GET": "getRequestsPerSecond",
    "PUT": "putRequestsPerSecond",
    "HEAD": "headRequestsPerSecond",
    "DELETE": "deleteRequestsPerSecond",
    "POST": "postRequestsPerSecond",
}


# One request, whatever the number of object stores. An object store is a deployed set of
# worker virtual machines, so a Prism Central holds few of them.
def collect_object_stores(client: Client, names: Names) -> list[Metric]:
    stores = client.read_list(OBJECT_STORES)
    return [stores_metric(len(stores)), *object_store_metrics(stores, names)]


def stores_metric(number: int) -> Metric:
    return GaugeMetricFamily(
        "nutscope_objects_stores",
        "Number of object stores this account sees. A role that may not read object stores "
        "was seen to get an empty list, so 0 can also mean that. Source: objects "
        "config/object-stores, number of entries.",
        value=number,
    )


SETTINGS = {
    "nutscope_objects_store_capacity_bytes": (
        "totalCapacityGiB",
        GIB,
        "Size of this object store, in bytes. Source: objects config/object-stores, "
        "totalCapacityGiB, given in GiB.",
    ),
    "nutscope_objects_store_worker_nodes": (
        "numWorkerNodes",
        1,
        "Number of worker virtual machines of this object store. Source: objects "
        "config/object-stores, numWorkerNodes.",
    ),
    "nutscope_objects_store_usage_bytes": (
        "storageUsageBytes",
        1,
        "Storage used by this object store. Source: objects config/object-stores, "
        "storageUsageBytes, not converted: the unit is known from the name of the field "
        "only. Not in the published specification.",
    ),
    "nutscope_objects_store_buckets": (
        "bucketCount",
        1,
        "Number of buckets of this object store. Source: objects config/object-stores, "
        "bucketCount. Not in the published specification.",
    ),
    "nutscope_objects_store_objects": (
        "objectCount",
        1,
        "Number of objects in this object store. Source: objects config/object-stores, "
        "objectCount. Not in the published specification.",
    ),
}


def object_store_metrics(stores: list[dict], names: Names) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_objects_store_info",
        "Always 1. One series per object store, with its state and version. Source: objects "
        "config/object-stores, name, state and deploymentVersion.",
        labels=[*LABELS, "state", "version"],
    )
    settings = {
        name: GaugeMetricFamily(name, text, labels=LABELS)
        for name, (_, _, text) in SETTINGS.items()
    }
    for store in stores:
        if not store.get("extId"):
            continue
        labels = store_labels(store, names)
        state = str(store.get("state", ""))
        info.add_metric([*labels, state, str(store.get("deploymentVersion", ""))], 1)
        for metric_name, (field, factor, _) in SETTINGS.items():
            if store.get(field) is not None:
                settings[metric_name].add_metric(labels, store[field] * factor)
    return [info, *settings.values()]


def store_labels(store: dict, names: Names) -> list[str]:
    return [
        *cluster_labels(names, str(store.get("clusterExtId") or "")),
        str(store.get("name") or store["extId"]),
    ]


def stats_path(ext_id: str) -> str:
    return f"/api/objects/v4.0/stats/object-stores/{ext_id}"


# One request per object store of the list. $statType was seen to change nothing, so it is
# not sent. objectCount, bucketCount and storageUsageBytes of this answer were seen at 0
# while the list gave the real figures, so they are not read here.
def collect_store_statistics(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    stores = [s for s in client.read_list(OBJECT_STORES) if s.get("extId") and s.get("name")]
    query = window_query(now())
    answers = []
    for store in stores:
        answer = client.read_one(stats_path(store["extId"]) + query)
        answers.append((store_labels(store, names), answer))
    return store_statistic_metrics(answers)


STATISTICS = {
    "nutscope_objects_store_object_operations_per_second": (
        "objectOperationsPerSecond",
        1,
        "Operations per second on the objects of this object store",
        "per second",
    ),
    "nutscope_objects_store_inbound_bytes_per_second": (
        "inboundBytesPerSecond",
        1,
        "Bytes written per second to this object store",
        "in bytes per second",
    ),
    "nutscope_objects_store_outbound_bytes_per_second": (
        "outboundBytesPerSecond",
        1,
        "Bytes read per second from this object store",
        "in bytes per second",
    ),
    "nutscope_objects_store_get_time_to_first_byte_seconds": (
        "getObjectTtfbMsecs",
        1000,
        "Time to the first byte of a request that gets an object, in seconds",
        "given in milliseconds, divided by 1000",
    ),
}


def store_statistic_metrics(answers: list[tuple[list[str], dict]]) -> list[Metric]:
    minutes = WINDOW.seconds // 60
    bound = (
        "One request per object store, bounded by the object stores list. An object store "
        "without a name or an identifier gives no series."
    )
    requests = GaugeMetricFamily(
        "nutscope_objects_store_requests_per_second",
        f"HTTP requests per second on this object store, per method, newest sample of the "
        f"last {minutes} minutes. {bound} Source: objects stats/object-stores, "
        f"{', '.join(METHODS.values())}.",
        labels=[*LABELS, "method"],
    )
    statistics = {
        name: GaugeMetricFamily(
            name,
            f"{what}, newest sample of the last {minutes} minutes. {bound} Source: objects "
            f"stats/object-stores, {field}, {unit}.",
            labels=LABELS,
        )
        for name, (field, _, what, unit) in STATISTICS.items()
    }
    for labels, answer in answers:
        for method, field in METHODS.items():
            value = newest_value(answer.get(field))
            if value is not None:
                requests.add_metric([*labels, method], value)
        for name, (field, divide, _, _) in STATISTICS.items():
            value = newest_value(answer.get(field))
            if value is not None:
                statistics[name].add_metric(labels, value / divide)
    return [requests, *statistics.values()]
