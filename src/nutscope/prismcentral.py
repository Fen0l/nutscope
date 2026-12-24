from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names
from nutscope.iam import true_or_false
from nutscope.prism import Client

DOMAIN_MANAGERS = "/api/prism/v4.2/config/domain-managers"
TASKS = "/api/prism/v4.2/config/tasks"
CATEGORIES = "/api/prism/v4.2/config/categories"
REPORT_CONFIGS = "/api/opsmgmt/v4.0/config/report-configs"

FAILED = "status eq Prism.Config.TaskStatus'FAILED'"
OPEN_STATUSES = ("RUNNING", "QUEUED")
FAILED_WINDOW = timedelta(hours=24)

ENABLEMENT = {"ENABLED": 1, "DISABLED": 0}

NOT_SEEN = "Built from the specification, not yet seen in an answer."

Now = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def backup_targets_path(domain_manager_ext_id: str) -> str:
    return f"/api/prism/v4.2/management/domain-managers/{domain_manager_ext_id}/backup-targets"


def products_path(domain_manager_ext_id: str) -> str:
    return f"/api/prism/v4.2/management/domain-managers/{domain_manager_ext_id}/products"


def registrations_path(domain_manager_ext_id: str) -> str:
    return f"/api/prism/v4.2/management/domain-managers/{domain_manager_ext_id}/registrations"


def name_of(manager: dict) -> str:
    return str((manager.get("config") or {}).get("name") or "")


def collect_domain_managers(client: Client, names: Names) -> list[Metric]:
    return domain_manager_metrics(client.read_list(DOMAIN_MANAGERS))


def domain_manager_metrics(managers: list[dict]) -> list[Metric]:
    source = "Source: prism domain-managers"
    info = GaugeMetricFamily(
        "nutscope_prismcentral_info",
        "Always 1. The version of Prism Central and its size (STARTER, SMALL, LARGE or "
        f"EXTRALARGE). {source}, config.name, config.buildInfo.version and config.size.",
        labels=["prism_central", "version", "size"],
    )
    nodes = GaugeMetricFamily(
        "nutscope_prismcentral_nodes",
        "Number of nodes (virtual machines) that Prism Central is made of. The "
        f"specification allows 1 to 3. {source}, number of items of nodeExtIds.",
        labels=["prism_central"],
    )
    scale_out = GaugeMetricFamily(
        "nutscope_prismcentral_scale_out_enabled",
        "1 when Prism Central is deployed in scale-out mode, else 0. "
        f"{source}, shouldEnableHighAvailability.",
        labels=["prism_central"],
    )
    registered = GaugeMetricFamily(
        "nutscope_prismcentral_registered_with_hosting_cluster",
        "1 when Prism Central is registered with the cluster that hosts it, else 0. "
        f"{source}, isRegisteredWithHostingCluster.",
        labels=["prism_central"],
    )
    vcpus = GaugeMetricFamily(
        "nutscope_prismcentral_vcpus",
        "Number of virtual CPUs allocated to Prism Central. "
        f"{source}, config.resourceConfig.numVcpus.",
        labels=["prism_central"],
    )
    memory = GaugeMetricFamily(
        "nutscope_prismcentral_memory_bytes",
        "Memory allocated to Prism Central, in bytes. "
        f"{source}, config.resourceConfig.memorySizeBytes.",
        labels=["prism_central"],
    )
    data_disk = GaugeMetricFamily(
        "nutscope_prismcentral_data_disk_bytes",
        "Size of the data disks allocated to Prism Central, in bytes. "
        f"{source}, config.resourceConfig.dataDiskSizeBytes.",
        labels=["prism_central"],
    )
    for manager in managers:
        config = manager.get("config") or {}
        resources = config.get("resourceConfig") or {}
        name = name_of(manager)
        version = str((config.get("buildInfo") or {}).get("version") or "")
        info.add_metric([name, version, str(config.get("size") or "")], 1)
        if "nodeExtIds" in manager:
            nodes.add_metric([name], len(manager["nodeExtIds"]))
        if "shouldEnableHighAvailability" in manager:
            scale_out.add_metric([name], 1 if manager["shouldEnableHighAvailability"] else 0)
        if "isRegisteredWithHostingCluster" in manager:
            registered.add_metric([name], 1 if manager["isRegisteredWithHostingCluster"] else 0)
        if "numVcpus" in resources:
            vcpus.add_metric([name], resources["numVcpus"])
        if "memorySizeBytes" in resources:
            memory.add_metric([name], resources["memorySizeBytes"])
        if "dataDiskSizeBytes" in resources:
            data_disk.add_metric([name], resources["dataDiskSizeBytes"])
    return [info, nodes, scale_out, registered, vcpus, memory, data_disk]


def collect_backup_targets(client: Client, names: Names) -> list[Metric]:
    targets_of = {
        name_of(manager): client.read_list(backup_targets_path(manager["extId"]))
        for manager in client.read_list(DOMAIN_MANAGERS)
        if "extId" in manager
    }
    return [*backup_count_metrics(targets_of), *backup_target_metrics(targets_of, names)]


def backup_count_metrics(targets_of: dict[str, list[dict]]) -> list[Metric]:
    count = GaugeMetricFamily(
        "nutscope_prismcentral_backup_targets",
        "Number of backup targets of Prism Central: the clusters and object stores its "
        "configuration is copied to. 0 means Prism Central has no backup. "
        "Source: prism domain-managers backup-targets, number of items.",
        labels=["prism_central"],
    )
    for name in sorted(targets_of):
        count.add_metric([name], len(targets_of[name]))
    return [count]


def backup_target_metrics(targets_of: dict[str, list[dict]], names: Names) -> list[Metric]:
    source = "Source: prism domain-managers backup-targets"
    labels = ["prism_central", "target", "target_type"]
    how_named = (
        "target is the name of the cluster (location.config.name) or of the bucket "
        "(location.providerConfig.bucketName), target_type is cluster or object_store."
    )
    last_sync = GaugeMetricFamily(
        "nutscope_prismcentral_backup_target_last_sync_timestamp_seconds",
        "Unix time at which Prism Central last copied its configuration to this backup "
        f"target. Prism Central refreshes it every 30 minutes. {how_named} "
        f"{source}, lastSyncTime. {NOT_SEEN}",
        labels=labels,
    )
    paused = GaugeMetricFamily(
        "nutscope_prismcentral_backup_target_paused",
        f"1 when the backup to this target is paused, else 0. {how_named} "
        f"{source}, isBackupPaused. {NOT_SEEN}",
        labels=labels,
    )
    for prism_central in sorted(targets_of):
        for target in targets_of[prism_central]:
            key = [prism_central, *target_labels(target, names)]
            if "lastSyncTime" in target:
                when = datetime.fromisoformat(target["lastSyncTime"])
                last_sync.add_metric(key, when.timestamp())
            if "isBackupPaused" in target:
                paused.add_metric(key, 1 if target["isBackupPaused"] else 0)
    return [last_sync, paused]


def target_labels(target: dict, names: Names) -> list[str]:
    location = target.get("location") or {}
    if "providerConfig" in location:
        return [str(location["providerConfig"].get("bucketName") or ""), "object_store"]
    cluster = location.get("config") or {}
    ext_id = str(cluster.get("extId") or "")
    return [str(cluster.get("name") or names.get(ext_id, ext_id)), "cluster"]


# The list of domain managers, shared within one refresh, then one request per domain manager.
def collect_products(client: Client, names: Names) -> list[Metric]:
    products_of = {
        name_of(manager): client.read_list(products_path(manager["extId"]))
        for manager in client.read_list(DOMAIN_MANAGERS)
        if "extId" in manager
    }
    return product_metrics(products_of)


def product_metrics(products_of: dict[str, list[dict]]) -> list[Metric]:
    source = "Source: prism domain-managers products"
    labels = ["prism_central", "product"]
    same_name = "A product without a name is not shown. Items that share a name are one product."
    enabled = GaugeMetricFamily(
        "nutscope_prismcentral_product_enabled",
        "1 when this product of Prism Central is enabled, 0 when it is disabled. No "
        "series for another state. product is the name as Prism Central writes it, such "
        f"as FLOW_NETWORK_SECURITY. {same_name} It is enabled when one of them is. "
        f"{source}, name and enablementState.",
        labels=labels,
    )
    vcpus = GaugeMetricFamily(
        "nutscope_prismcentral_product_vcpus",
        "Number of additional virtual CPUs that Prism Central is given for this product. "
        f"{same_name} No series when they give different values. "
        f"{source}, resourceSpec.cpuCount.",
        labels=labels,
    )
    memory = GaugeMetricFamily(
        "nutscope_prismcentral_product_memory_bytes",
        "Additional memory that Prism Central is given for this product, in bytes. "
        f"{same_name} No series when they give different values. "
        f"{source}, resourceSpec.memorySizeBytes.",
        labels=labels,
    )
    for prism_central in sorted(products_of):
        named: dict[str, list[dict]] = {}
        for product in products_of[prism_central]:
            if product.get("name"):
                named.setdefault(str(product["name"]), []).append(product)
        for name in sorted(named):
            key = [prism_central, name]
            states = {p.get("enablementState") for p in named[name]} & set(ENABLEMENT)
            if states:
                enabled.add_metric(key, max(ENABLEMENT[state] for state in states))
            cpu_counts = values_of(named[name], "cpuCount")
            if len(cpu_counts) == 1:
                vcpus.add_metric(key, cpu_counts.pop())
            sizes = values_of(named[name], "memorySizeBytes")
            if len(sizes) == 1:
                memory.add_metric(key, sizes.pop())
    return [enabled, vcpus, memory]


def values_of(products: list[dict], field: str) -> set:
    specs = [product.get("resourceSpec") or {} for product in products]
    return {spec[field] for spec in specs if field in spec}


# The list of domain managers, shared within one refresh, then one request per domain manager.
def collect_registrations(client: Client, names: Names) -> list[Metric]:
    registrations_of = {
        name_of(manager): client.read_list(registrations_path(manager["extId"]))
        for manager in client.read_list(DOMAIN_MANAGERS)
        if "extId" in manager
    }
    return registration_metrics(registrations_of, names)


def registration_metrics(registrations_of: dict[str, list[dict]], names: Names) -> list[Metric]:
    count = GaugeMetricFamily(
        "nutscope_prismcentral_registrations",
        "Number of clusters registered with Prism Central that have this name, type, "
        "version and connectivity status. 1 unless two registrations share all four. remote is "
        "the name "
        "of the registered cluster, remote_type is AOS for a cluster and DOMAIN_MANAGER "
        "for another Prism Central. connectivity_status is written as Prism Central "
        "gives it: the specification lists CONNECTED, DISCONNECTED and PENDING, and Prism "
        "Central also answers a value outside that list. "
        "Source: prism domain-managers registrations, remoteClusterDetails.name, "
        "remoteClusterDetails.clusterType, remoteClusterDetails.clusterVersion and "
        "connectivityStatus.",
        labels=["prism_central", "remote", "remote_type", "version", "connectivity_status"],
    )
    for prism_central in sorted(registrations_of):
        counts = Counter(
            registration_labels(registration, names)
            for registration in registrations_of[prism_central]
        )
        for labels in sorted(counts):
            count.add_metric([prism_central, *labels], counts[labels])
    return [count]


def registration_labels(registration: dict, names: Names) -> tuple[str, str, str, str]:
    remote = registration.get("remoteClusterDetails") or {}
    ext_id = str(registration.get("remoteClusterExtId") or "")
    return (
        str(remote.get("name") or names.get(ext_id, "")),
        str(remote.get("clusterType") or ""),
        str(remote.get("clusterVersion") or ""),
        str(registration.get("connectivityStatus") or ""),
    )


def with_status(status: str) -> str:
    return f"status eq Prism.Config.TaskStatus'{status}'"


def failed_since(now: datetime) -> str:
    start = (now - FAILED_WINDOW).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{FAILED} and createdTime ge {start}"


def collect_tasks(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    failed = client.read_list(TASKS, filter=failed_since(now()))
    open_tasks = {
        status: client.read_list(TASKS, filter=with_status(status)) for status in OPEN_STATUSES
    }
    return [*failed_task_metrics(failed), *open_task_metrics(open_tasks)]


def failed_task_metrics(tasks: list[dict]) -> list[Metric]:
    counts = Counter(str(task.get("operation") or "") for task in tasks)
    failed = GaugeMetricFamily(
        "nutscope_prismcentral_failed_tasks",
        "Number of tasks of this operation that were created in the last 24 hours and "
        "failed. A task and its subtasks are tasks of their own: when a subtask fails "
        "and fails its parent, both are counted. "
        "Source: prism tasks with status FAILED and createdTime in the last 24 hours, "
        "operation.",
        labels=["operation"],
    )
    for operation in sorted(counts):
        failed.add_metric([operation], counts[operation])
    return [failed]


def open_task_metrics(tasks_of: dict[str, list[dict]]) -> list[Metric]:
    count = GaugeMetricFamily(
        "nutscope_prismcentral_tasks",
        "Number of tasks of Prism Central that have this status now. Only RUNNING and "
        "QUEUED are read. Source: prism tasks with this status, number of items.",
        labels=["status"],
    )
    oldest = GaugeMetricFamily(
        "nutscope_prismcentral_oldest_task_created_timestamp_seconds",
        "Unix time at which the oldest task that has this status now was created. "
        "Source: prism tasks with this status, createdTime.",
        labels=["status"],
    )
    for status in sorted(tasks_of):
        tasks = tasks_of[status]
        count.add_metric([status], len(tasks))
        created = [
            datetime.fromisoformat(task["createdTime"]).timestamp()
            for task in tasks
            if "createdTime" in task
        ]
        if created:
            oldest.add_metric([status], min(created))
    return [count, oldest]


def collect_categories(client: Client, names: Names) -> list[Metric]:
    return category_metrics(client.read_list(CATEGORIES))


def category_metrics(categories: list[dict]) -> list[Metric]:
    counts = Counter(str(category.get("type", "")) for category in categories)
    metric = GaugeMetricFamily(
        "nutscope_prismcentral_categories",
        "Number of categories of this type. A category is one key with one value. USER "
        "is for the categories made by users, SYSTEM for those Prism Central comes with "
        "and shows, INTERNAL for those its own services use and its interface does not "
        "show. Source: prism categories, type.",
        labels=["type"],
    )
    for category_type in sorted(counts):
        metric.add_metric([category_type], counts[category_type])
    return [metric]


def collect_report_configs(client: Client, names: Names) -> list[Metric]:
    return report_config_metrics(client.read_list(REPORT_CONFIGS))


def report_config_metrics(configs: list[dict]) -> list[Metric]:
    counts = Counter(true_or_false(config.get("isSystemDefined")) for config in configs)
    metric = GaugeMetricFamily(
        "nutscope_prismcentral_report_configs",
        "Number of report definitions: what a report holds and when it is made, not "
        "the reports made from it. system_defined is true for the definitions Prism "
        "Central comes with and false for the others. "
        "Source: opsmgmt report-configs, isSystemDefined.",
        labels=["system_defined"],
    )
    for system_defined in sorted(counts):
        metric.add_metric([system_defined], counts[system_defined])
    return [metric]
