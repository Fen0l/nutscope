from collections import Counter
from datetime import datetime, timedelta

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.capacity import Now, utc_now
from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

ENTITIES = "/api/lifecycle/v4.2/resources/entities"
SUMMARIES = "/api/lifecycle/v4.2/resources/lcm-summaries"
CONFIG = "/api/lifecycle/v4.2/resources/config"
HISTORIES = "/api/lifecycle/v4.2/resources/lcm-histories"
HISTORY_WINDOW = timedelta(days=7)
HISTORY_FIELDS = "operationType,operationStatus,clusterExtId"
STATUS = "/api/lifecycle/v4.2/resources/status"
NO_OPERATION = "NONE"
BUNDLES = "/api/lifecycle/v4.2/resources/bundles"

ENTITY_LABELS = {
    "entity_type": "entityType",
    "entity_class": "entityClass",
    "entity_model": "entityModel",
    "entity_version": "entityVersion",
}
CLUSTER_LABELS = ["cluster", "cluster_ext_id"]


def collect_entities(client: Client, names: Names) -> list[Metric]:
    return entity_metrics(client.read_list(ENTITIES), names)


def collect_summaries(client: Client, names: Names) -> list[Metric]:
    return summary_metrics(client.read_list(SUMMARIES), names)


def collect_config(client: Client, names: Names) -> list[Metric]:
    return config_metrics(client.read_one(CONFIG))


def collect_histories(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    operations = client.read_list(HISTORIES, filter=started_since(now()), select=HISTORY_FIELDS)
    return history_metrics(operations, names)


def collect_status(client: Client, names: Names) -> list[Metric]:
    return status_metrics(client.read_one(STATUS))


def collect_bundles(client: Client, names: Names) -> list[Metric]:
    return bundle_metrics(client.read_list(BUNDLES), names)


def started_since(now: datetime) -> str:
    start = (now - HISTORY_WINDOW).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"startTime ge {start}"


def history_metrics(operations: list[dict], names: Names) -> list[Metric]:
    counts: Counter = Counter()
    for operation in operations:
        cluster = cluster_labels(names, str(operation.get("clusterExtId") or ""))
        kind = str(operation.get("operationType") or "")
        counts[(*cluster, kind, str(operation.get("operationStatus") or ""))] += 1

    metric = GaugeMetricFamily(
        "nutscope_lifecycle_operations_last_7d",
        "Number of LCM operations of this type and status that started on the cluster in "
        "the last 7 days. operation_type is INVENTORY, PRECHECKS, UPGRADE or UPLOAD. "
        "status is SUCCEEDED, FAILED, RUNNING, SUSPENDED, CANCELED, CANCELING or QUEUED. "
        "Source: lifecycle lcm-histories with startTime in the last 7 days, clusterExtId, "
        "operationType and operationStatus.",
        labels=[*CLUSTER_LABELS, "operation_type", "status"],
    )
    for key in sorted(counts):
        metric.add_metric(key, counts[key])
    return [metric]


def status_metrics(status: dict) -> list[Metric]:
    update_needed = GaugeMetricFamily(
        "nutscope_lifecycle_lcm_framework_update_needed",
        "1 when the LCM framework of Prism Central needs an update, else 0. Source: "
        "lifecycle status, frameworkVersion.isUpdateNeeded.",
    )
    framework = status.get("frameworkVersion") or {}
    if "isUpdateNeeded" in framework:
        update_needed.add_metric([], int(framework["isUpdateNeeded"]))

    in_progress = GaugeMetricFamily(
        "nutscope_lifecycle_lcm_operation_in_progress",
        "1 while the LCM of Prism Central runs an operation. operation_type is INVENTORY, "
        "PRECHECKS, UPGRADE or UPLOAD. No series when LCM runs nothing. Source: lifecycle "
        "status, inProgressOperation.operationType.",
        labels=["operation_type"],
    )
    running = str((status.get("inProgressOperation") or {}).get("operationType") or "")
    if running and running != NO_OPERATION:
        in_progress.add_metric([running], 1)

    restricted = GaugeMetricFamily(
        "nutscope_lifecycle_lcm_restricted_mode",
        "1 when the LCM of Prism Central runs in restricted mode, else 0. Source: "
        "lifecycle status, isRestrictedMode.",
    )
    if "isRestrictedMode" in status:
        restricted.add_metric([], int(status["isRestrictedMode"]))
    return [update_needed, in_progress, restricted]


def bundle_metrics(bundles: list[dict], names: Names) -> list[Metric]:
    counts: Counter = Counter()
    sizes: Counter = Counter()
    for bundle in bundles:
        cluster = cluster_labels(names, str(bundle.get("clusterExtId") or ""))
        group = (*cluster, str(bundle.get("type") or ""))
        counts[group] += 1
        if "sizeBytes" in bundle:
            sizes[group] += bundle["sizeBytes"]

    count_metric = GaugeMetricFamily(
        "nutscope_lifecycle_bundles",
        "Number of LCM bundles of this type on the cluster. A bundle is a file with "
        "updates that was uploaded to LCM. type is SOFTWARE, FIRMWARE, PRODUCT_META or "
        "FRAMEWORK. Source: lifecycle bundles, clusterExtId and type.",
        labels=[*CLUSTER_LABELS, "type"],
    )
    size_metric = GaugeMetricFamily(
        "nutscope_lifecycle_bundles_size_bytes",
        "Size of the LCM bundles of this type on the cluster, in bytes, added up over "
        "the bundles. Source: lifecycle bundles, clusterExtId, type and sizeBytes.",
        labels=[*CLUSTER_LABELS, "type"],
    )
    for group in sorted(counts):
        count_metric.add_metric(group, counts[group])
    for group in sorted(sizes):
        size_metric.add_metric(group, sizes[group])
    return [count_metric, size_metric]


def config_metrics(config: dict) -> list[Metric]:
    metrics: list[Metric] = []
    info = GaugeMetricFamily(
        "nutscope_lifecycle_lcm_info",
        "Always 1. The labels carry the display version of the LCM of Prism Central, "
        "which the specification calls user friendly, and where its LCM gets updates "
        "from: CONNECTED_SITE, DARKSITE_WEB_SERVER or DARKSITE_DIRECT_UPLOAD. Source: "
        "lifecycle config, displayVersion and connectivityType.",
        labels=["version", "connectivity_type"],
    )
    if config:
        labels = [str(config.get("displayVersion", "")), str(config.get("connectivityType", ""))]
        info.add_metric(labels, 1)
    metrics.append(info)
    for name, (field, meaning) in CONFIG_FLAGS.items():
        metric = GaugeMetricFamily(
            name, f"1 when {meaning}, else 0. Source: lifecycle config, {field}."
        )
        if field in config:
            metric.add_metric([], int(config[field]))
        metrics.append(metric)
    return metrics


def entity_metrics(entities: list[dict], names: Names) -> list[Metric]:
    total: Counter = Counter()
    with_update: Counter = Counter()
    ranks: dict[tuple, float] = {}
    for entity in entities:
        group = (
            *cluster_labels(names, str(entity.get("clusterExtId", ""))),
            *(str(entity.get(field, "")) for field in ENTITY_LABELS.values()),
        )
        total[group] += 1
        update = best_update(entity)
        if update:
            target = (str(update.get("version", "")), str(update.get("status", "")))
            with_update[(*group, *target)] += 1
        for offered in enabled_versions(entity):
            key = (*group, str(offered.get("version", "")), str(offered.get("status", "")))
            ranks[key] = max(ranks.get(key, 0), offered.get("order", 0))

    entities_metric = GaugeMetricFamily(
        "nutscope_lcm_entities",
        "Number of LCM entities (software and firmware components) with this cluster, "
        "type, class, model and current version. Source: lifecycle entities.",
        labels=[*CLUSTER_LABELS, *ENTITY_LABELS],
    )
    with_update_metric = GaugeMetricFamily(
        "nutscope_lcm_entities_with_update",
        "Number of those LCM entities that have an update. available_version is the "
        "enabled entry of availableVersions that Prism Central ranks highest (field order), "
        "available_status is its status, such as RECOMMENDED. Entities without an update "
        "have no series. Source: lifecycle entities.",
        labels=[*CLUSTER_LABELS, *ENTITY_LABELS, "available_version", "available_status"],
    )
    offered_metric = GaugeMetricFamily(
        "nutscope_lcm_available_version_rank",
        "One series per version that an LCM entity of this group can be updated to. The "
        "value is the rank Prism Central gives that version (field order of "
        "availableVersions): the highest is the one it puts first. available_status is "
        "its status, such as RECOMMENDED. Source: lifecycle entities.",
        labels=[*CLUSTER_LABELS, *ENTITY_LABELS, "available_version", "available_status"],
    )
    for key in sorted(ranks):
        offered_metric.add_metric(key, ranks[key])
    for group in sorted(total):
        entities_metric.add_metric(group, total[group])
    for group in sorted(with_update):
        with_update_metric.add_metric(group, with_update[group])
    return [entities_metric, with_update_metric, offered_metric]


def best_update(entity: dict) -> dict | None:
    return max(enabled_versions(entity), key=lambda version: version.get("order", 0), default=None)


def enabled_versions(entity: dict) -> list[dict]:
    versions = entity.get("availableVersions") or []
    return [version for version in versions if version.get("isEnabled", True)]


CONFIG_FLAGS = {
    "nutscope_lifecycle_lcm_auto_inventory_enabled": (
        "isAutoInventoryEnabled",
        "the LCM of Prism Central runs an inventory by itself on a schedule",
    ),
    "nutscope_lifecycle_lcm_https_enabled": (
        "isHttpsEnabled",
        "the address the LCM of Prism Central downloads updates from uses HTTPS",
    ),
    "nutscope_lifecycle_lcm_module_auto_upgrade_enabled": (
        "hasModuleAutoUpgradeEnabled",
        "the LCM of Prism Central is allowed to upgrade products by itself",
    ),
}
SUMMARY_FLAGS = {
    "nutscope_lcm_url_accessible": (
        "isUrlAccessible",
        "the cluster reaches the address LCM downloads updates from. "
        "When it is 0 the update counts cannot be trusted",
    ),
    "nutscope_lcm_upgrades_available": ("hasAvailableUpgrades", "LCM has upgrades to offer"),
    "nutscope_lcm_last_inventory_successful": (
        "isLastInventorySuccessful",
        "the last LCM inventory succeeded",
    ),
    "nutscope_lcm_last_upgrade_successful": (
        "isLastUpgradeSuccessful",
        "the last LCM upgrade succeeded",
    ),
    "nutscope_lcm_inventory_incomplete": (
        "isInventoryIncomplete",
        "the LCM inventory is incomplete",
    ),
}
SUMMARY_TIMES = {
    "nutscope_lcm_last_inventory_timestamp_seconds": ("lastInventoryTime", "LCM inventory"),
    "nutscope_lcm_last_upgrade_timestamp_seconds": ("lastUpgradeTime", "LCM upgrade"),
}
NOT_IN_SPECIFICATION = {
    "hasAvailableUpgrades",
    "isLastInventorySuccessful",
    "isLastUpgradeSuccessful",
    "isInventoryIncomplete",
    "lastInventoryTime",
    "lastUpgradeTime",
}
SUMMARY_LABELS = [*CLUSTER_LABELS, "cluster_type"]


def summary_metrics(summaries: list[dict], names: Names) -> list[Metric]:
    metrics: list[Metric] = []
    for name, (field, meaning) in SUMMARY_FLAGS.items():
        metric = GaugeMetricFamily(
            name, f"1 when {meaning}, else 0. {source(field)}", labels=SUMMARY_LABELS
        )
        for summary in summaries:
            if field in summary:
                metric.add_metric(labels_of(summary, names), int(summary[field]))
        metrics.append(metric)

    for name, (field, event) in SUMMARY_TIMES.items():
        metric = GaugeMetricFamily(
            name, f"Unix time of the last {event}. {source(field)}", labels=SUMMARY_LABELS
        )
        for summary in summaries:
            if field in summary:
                when = datetime.fromisoformat(summary[field])
                metric.add_metric(labels_of(summary, names), when.timestamp())
        metrics.append(metric)

    framework = GaugeMetricFamily(
        "nutscope_lcm_framework_info",
        "Always 1. The labels carry the LCM framework version of the cluster, the one "
        "available from the update source, and where LCM gets updates from: "
        "CONNECTED_SITE, DARKSITE_WEB_SERVER or DARKSITE_DIRECT_UPLOAD. On a dark site "
        "LCM only knows the updates that were brought to it. Source: lifecycle "
        "lcm-summaries, currentVersion, availableVersion and connectivityType.",
        labels=[*SUMMARY_LABELS, "current_version", "available_version", "connectivity_type"],
    )
    for summary in summaries:
        versions = [
            str(summary.get("currentVersion", "")),
            str(summary.get("availableVersion", "")),
            str(summary.get("connectivityType", "")),
        ]
        framework.add_metric(labels_of(summary, names) + versions, 1)
    return [*metrics, framework]


def labels_of(summary: dict, names: Names) -> list[str]:
    cluster = cluster_labels(names, str(summary.get("clusterExtId", "")))
    return [*cluster, str(summary.get("clusterType", ""))]


def source(field: str) -> str:
    note = " Not in the published specification." if field in NOT_IN_SPECIFICATION else ""
    return f"Source: lifecycle lcm-summaries, {field}.{note}"
