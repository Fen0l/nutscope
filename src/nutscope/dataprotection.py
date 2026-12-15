from collections import Counter
from collections.abc import Sequence
from datetime import datetime

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client
from nutscope.vms import VM_FIELDS, VMS

RECOVERY_POINTS = "/api/dataprotection/v4.2/config/recovery-points"
CAPABILITIES = "/api/dataprotection/v4.2/config/cluster-capabilities"
CONSISTENCY_GROUPS = "/api/dataprotection/v4.2/config/consistency-groups"
RECOVERY_PLAN_JOBS = "/api/dataprotection/v4.2/config/recovery-plan-jobs"
PROTECTION_POLICIES = "/api/datapolicies/v4.2/config/protection-policies"
RECOVERY_PLANS = "/api/datapolicies/v4.2/config/recovery-plans"
ENTITY_SYNC_POLICIES = "/api/datapolicies/v4.2/config/entity-sync-policies"
STORAGE_POLICIES = "/api/datapolicies/v4.2/config/storage-policies"

CLUSTER = ["cluster", "cluster_ext_id"]
GROUP = [*CLUSTER, "type", "status"]
VM = [*CLUSTER, "vm"]
POLICY = ["policy", "policy_ext_id"]
RP_SOURCE = "Source: dataprotection recovery-points"
RP_GROUP = (
    "The cluster is the one where the recovery point is stored "
    "(locationReferences.locationExtId), type is recoveryPointType and status is status."
)


def collect_recovery_points(client: Client, names: Names) -> list[Metric]:
    recovery_points = client.read_list(RECOVERY_POINTS)
    vms = client.read_list(VMS, select=VM_FIELDS)
    return recovery_point_metrics(recovery_points, names, vms)


def recovery_point_metrics(
    recovery_points: list[dict], names: Names, vms: Sequence[dict] = ()
) -> list[Metric]:
    vm_names = {vm["extId"]: vm.get("name") or vm["extId"] for vm in vms}
    unlisted: dict[tuple, set] = {}
    next_expiry: dict[tuple, float] = {}
    last_expiry: dict[tuple, float] = {}
    vm_counts: Counter = Counter()
    vm_newest: dict[tuple, float] = {}
    vm_last_expiry: dict[tuple, float] = {}
    counts: Counter = Counter()
    newest: dict[tuple, float] = {}
    oldest: dict[tuple, float] = {}
    usage: dict[tuple, int] = {}
    with_point: dict[tuple, set] = {}
    volume_groups: dict[tuple, set] = {}
    for point in recovery_points:
        cluster = tuple(cluster_labels(names, location_of(point)))
        group = (*cluster, str(point.get("recoveryPointType", "")), str(point.get("status", "")))
        counts[group] += 1
        created = seconds(point.get("creationTime"))
        expires = seconds(point.get("expirationTime"))
        if created is not None:
            newest[group] = max(created, newest.get(group, created))
            oldest[group] = min(created, oldest.get(group, created))
        if expires is not None:
            next_expiry[group] = min(expires, next_expiry.get(group, expires))
            last_expiry[group] = max(expires, last_expiry.get(group, expires))
        if point.get("totalExclusiveUsageBytes") is not None:
            usage[group] = usage.get(group, 0) + point["totalExclusiveUsageBytes"]
        for vm in point.get("vmRecoveryPoints") or []:
            if "vmExtId" not in vm:
                continue
            with_point.setdefault(cluster, set()).add(vm["vmExtId"])
            if vm["vmExtId"] not in vm_names:
                unlisted.setdefault(cluster, set()).add(vm["vmExtId"])
                continue
            one_vm = (*cluster, vm_names[vm["vmExtId"]])
            vm_counts[one_vm] += 1
            if created is not None:
                vm_newest[one_vm] = max(created, vm_newest.get(one_vm, created))
            if expires is not None:
                vm_last_expiry[one_vm] = max(expires, vm_last_expiry.get(one_vm, expires))
        for volume_group in point.get("volumeGroupRecoveryPoints") or []:
            if "volumeGroupExtId" in volume_group:
                volume_groups.setdefault(cluster, set()).add(volume_group["volumeGroupExtId"])

    return [
        gauge(
            "nutscope_dataprotection_recovery_points",
            f"Number of recovery points. {RP_GROUP} {RP_SOURCE}, one per entry.",
            GROUP,
            counts,
        ),
        gauge(
            "nutscope_dataprotection_recovery_point_newest_timestamp_seconds",
            "Unix time at which the newest recovery point of this cluster, type and status "
            f"was created. {RP_SOURCE}, creationTime.",
            GROUP,
            newest,
        ),
        gauge(
            "nutscope_dataprotection_recovery_point_oldest_timestamp_seconds",
            "Unix time at which the oldest recovery point of this cluster, type and status "
            f"was created. {RP_SOURCE}, creationTime.",
            GROUP,
            oldest,
        ),
        gauge(
            "nutscope_dataprotection_recovery_point_exclusive_usage_bytes",
            "Space that deleting the recovery points of this cluster, type and status would "
            "free, in bytes. The sum over the recovery points that report the figure. No "
            f"series when none reports it. {RP_SOURCE}, totalExclusiveUsageBytes.",
            GROUP,
            usage,
        ),
        gauge(
            "nutscope_dataprotection_vms_with_recovery_point",
            "Number of distinct VMs that have at least one recovery point stored on this "
            f"cluster. {RP_SOURCE}, vmRecoveryPoints.vmExtId.",
            CLUSTER,
            {cluster: len(ext_ids) for cluster, ext_ids in with_point.items()},
        ),
        gauge(
            "nutscope_dataprotection_unlisted_vms_with_recovery_point",
            "Number of distinct VMs that have at least one recovery point stored on this "
            "cluster and that the vmm list of VMs does not have. Their recovery points "
            f"still take space. {RP_SOURCE}, vmRecoveryPoints.vmExtId, compared with the "
            "vmm list of VMs.",
            CLUSTER,
            {cluster: len(ext_ids) for cluster, ext_ids in unlisted.items()},
        ),
        gauge(
            "nutscope_dataprotection_volume_groups_with_recovery_point",
            "Number of distinct volume groups that have at least one recovery point stored "
            f"on this cluster. {RP_SOURCE}, volumeGroupRecoveryPoints.volumeGroupExtId.",
            CLUSTER,
            {cluster: len(ext_ids) for cluster, ext_ids in volume_groups.items()},
        ),
        gauge(
            "nutscope_dataprotection_recovery_point_next_expiry_timestamp_seconds",
            "Unix time at which the first recovery point of this cluster, type and status "
            "expires. It can be in the past: Prism Central still lists a recovery point "
            f"for a while after it expired. {RP_SOURCE}, expirationTime.",
            GROUP,
            next_expiry,
        ),
        gauge(
            "nutscope_dataprotection_recovery_point_last_expiry_timestamp_seconds",
            "Unix time at which the last recovery point of this cluster, type and status "
            f"expires. {RP_SOURCE}, expirationTime.",
            GROUP,
            last_expiry,
        ),
        gauge(
            "nutscope_dataprotection_vm_recovery_points",
            "Number of recovery points stored on this cluster that hold this VM. The VM "
            f"name comes from the vmm list of VMs. {RP_SOURCE}, vmRecoveryPoints.vmExtId.",
            VM,
            vm_counts,
        ),
        gauge(
            "nutscope_dataprotection_vm_newest_recovery_point_timestamp_seconds",
            "Unix time at which the newest recovery point that holds this VM was created. "
            f"{RP_SOURCE}, creationTime.",
            VM,
            vm_newest,
        ),
        gauge(
            "nutscope_dataprotection_vm_recovery_point_last_expiry_timestamp_seconds",
            "Unix time at which the last recovery point that holds this VM expires. After "
            f"it, the VM has no recovery point unless a new one is taken. {RP_SOURCE}, "
            "expirationTime.",
            VM,
            vm_last_expiry,
        ),
        vm_protection_metric(vms, names),
    ]


def vm_protection_metric(vms: Sequence[dict], names: Names) -> Metric:
    counts: Counter = Counter()
    for vm in vms:
        cluster = cluster_labels(names, str((vm.get("cluster") or {}).get("extId", "")))
        counts[(*cluster, str(vm.get("protectionType", "")))] += 1
    return gauge(
        "nutscope_dataprotection_vms",
        "Number of VMs of the cluster per protection type: UNPROTECTED, PD_PROTECTED "
        "(a protection domain of Prism Element) or RULE_PROTECTED (a protection policy). "
        "Source: vmm vms, cluster.extId and protectionType.",
        [*CLUSTER, "protection_type"],
        counts,
    )


def seconds(time: str | None) -> float | None:
    return datetime.fromisoformat(time).timestamp() if time else None


def location_of(recovery_point: dict) -> str:
    for reference in recovery_point.get("locationReferences") or []:
        return str(reference.get("locationExtId", ""))
    return ""


def gauge(name: str, text: str, labels: list[str], values: dict[tuple, float]) -> Metric:
    metric = GaugeMetricFamily(name, text, labels=labels)
    for key in sorted(values):
        metric.add_metric(list(key), values[key])
    return metric


def collect_capabilities(client: Client, names: Names) -> list[Metric]:
    return capability_metrics(client.read_list(CAPABILITIES), names)


def capability_metrics(clusters: list[dict], names: Names) -> list[Metric]:
    supported = GaugeMetricFamily(
        "nutscope_dataprotection_capability_supported",
        "1 when the cluster supports this data protection capability, else 0. "
        "SUPPORTS_NEAR_SYNC means NearSync replication. Source: dataprotection "
        "cluster-capabilities, capabilities.capabilityName and isSupported. Prism Central "
        "also returns capability names other than SUPPORTS_NEAR_SYNC. Not in the "
        "published specification.",
        labels=[*CLUSTER, "capability"],
    )
    for cluster in clusters:
        labels = cluster_labels(names, str(cluster.get("clusterExtId", "")))
        for capability in cluster.get("capabilities") or []:
            if "capabilityName" in capability and "isSupported" in capability:
                value = 1 if capability["isSupported"] else 0
                supported.add_metric([*labels, str(capability["capabilityName"])], value)
    return [supported]


def collect_protection_policies(client: Client, names: Names) -> list[Metric]:
    return protection_policy_metrics(client.read_list(PROTECTION_POLICIES), names)


def protection_policy_metrics(policies: list[dict], names: Names) -> list[Metric]:
    source = "Source: datapolicies protection-policies"
    total = count_metric(
        "nutscope_dataprotection_protection_policies",
        "protection policies",
        "datapolicies protection-policies",
        policies,
    )
    objective = GaugeMetricFamily(
        "nutscope_dataprotection_protection_policy_rpo_seconds",
        "Recovery point objective of the protection policy in seconds: how often a "
        "recovery point is taken. When the policy has several schedules, the smallest. "
        f"{source}, replicationConfigurations.schedule.recoveryPointObjectiveTimeSeconds.",
        labels=POLICY,
    )
    categories = GaugeMetricFamily(
        "nutscope_dataprotection_protection_policy_categories",
        "Number of categories the protection policy protects. A VM or volume group is "
        f"protected when it has one of them. {source}, categoryIds.",
        labels=POLICY,
    )
    locations = GaugeMetricFamily(
        "nutscope_dataprotection_protection_policy_locations",
        "Number of locations that take part in the protection policy. With 1 the "
        f"recovery points stay where they are taken. {source}, replicationLocations.",
        labels=POLICY,
    )
    for policy in policies:
        labels = [str(policy.get("name", "")), str(policy.get("extId", ""))]
        objectives = [
            (configuration.get("schedule") or {}).get("recoveryPointObjectiveTimeSeconds")
            for configuration in policy.get("replicationConfigurations") or []
        ]
        objectives = [seconds for seconds in objectives if seconds is not None]
        if objectives:
            objective.add_metric(labels, min(objectives))
        if "categoryIds" in policy:
            categories.add_metric(labels, len(policy["categoryIds"]))
        if "replicationLocations" in policy:
            locations.add_metric(labels, len(policy["replicationLocations"]))
    return [total, objective, categories, locations]


def collect_storage_policies(client: Client, names: Names) -> list[Metric]:
    return storage_policy_metrics(client.read_list(STORAGE_POLICIES), names)


def storage_policy_metrics(policies: list[dict], names: Names) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_dataprotection_storage_policy_info",
        "Always 1. One series per storage policy, with what it sets for the entities it "
        "governs. A setting the policy lacks is an empty label. Source: datapolicies "
        "storage-policies, name, policyType, compressionSpec.compressionState, "
        "encryptionSpec.encryptionState and faultToleranceSpec.replicationFactor.",
        labels=[*POLICY, "type", "compression", "encryption", "replication_factor"],
    )
    for policy in policies:
        info.add_metric(
            [
                str(policy.get("name", "")),
                str(policy.get("extId", "")),
                str(policy.get("policyType", "")),
                str((policy.get("compressionSpec") or {}).get("compressionState", "")),
                str((policy.get("encryptionSpec") or {}).get("encryptionState", "")),
                str((policy.get("faultToleranceSpec") or {}).get("replicationFactor", "")),
            ],
            1,
        )
    return [info]


def collect_recovery_plans(client: Client, names: Names) -> list[Metric]:
    return recovery_plan_metrics(client.read_list(RECOVERY_PLANS), names)


def recovery_plan_metrics(plans: list[dict], names: Names) -> list[Metric]:
    return [
        count_metric(
            "nutscope_dataprotection_recovery_plans",
            "recovery plans",
            "datapolicies recovery-plans",
            plans,
        )
    ]


def collect_recovery_plan_jobs(client: Client, names: Names) -> list[Metric]:
    return recovery_plan_job_metrics(client.read_list(RECOVERY_PLAN_JOBS), names)


def recovery_plan_job_metrics(jobs: list[dict], names: Names) -> list[Metric]:
    return [
        count_metric(
            "nutscope_dataprotection_recovery_plan_jobs",
            "recovery plan jobs that Prism Central lists, whatever their result",
            "dataprotection recovery-plan-jobs",
            jobs,
        )
    ]


def collect_consistency_groups(client: Client, names: Names) -> list[Metric]:
    return consistency_group_metrics(client.read_list(CONSISTENCY_GROUPS), names)


def consistency_group_metrics(groups: list[dict], names: Names) -> list[Metric]:
    return [
        count_metric(
            "nutscope_dataprotection_consistency_groups",
            "consistency groups",
            "dataprotection consistency-groups",
            groups,
        )
    ]


def collect_entity_sync_policies(client: Client, names: Names) -> list[Metric]:
    return entity_sync_policy_metrics(client.read_list(ENTITY_SYNC_POLICIES), names)


def entity_sync_policy_metrics(policies: list[dict], names: Names) -> list[Metric]:
    return [
        count_metric(
            "nutscope_dataprotection_entity_sync_policies",
            "entity sync policies",
            "datapolicies entity-sync-policies",
            policies,
        )
    ]


def count_metric(name: str, what: str, endpoint: str, items: list[dict]) -> Metric:
    text = f"Number of {what}. Source: {endpoint}, one per entry."
    return GaugeMetricFamily(name, text, value=len(items))
