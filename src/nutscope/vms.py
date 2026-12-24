from collections import Counter
from datetime import datetime

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.capacity import WINDOW, Now, utc_now, window_query
from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

VMS = "/api/vmm/v4.2/ahv/config/vms"
VM_STATS = "/api/vmm/v4.2/ahv/stats/vms"
IMAGES = "/api/vmm/v4.2/content/images"
TEMPLATES = "/api/vmm/v4.2/content/templates"
ANTI_AFFINITY_POLICIES = "/api/vmm/v4.2/ahv/policies/legacy-vm-anti-affinity-policies"
VM_ANTI_AFFINITY_POLICIES = "/api/vmm/v4.2/ahv/policies/vm-anti-affinity-policies"
VM_HOST_AFFINITY_POLICIES = "/api/vmm/v4.2/ahv/policies/vm-host-affinity-policies"
VM_STARTUP_POLICIES = "/api/vmm/v4.2/ahv/policies/vm-startup-policies"
IMAGE_RATE_LIMIT_POLICIES = "/api/vmm/v4.2/images/config/rate-limit-policies"
IMAGE_PLACEMENT_POLICIES = "/api/vmm/v4.2/images/config/placement-policies"

VM_FIELDS = (
    "name,cluster,host,powerState,protectionType,numSockets,numCoresPerSocket,"
    "numThreadsPerCore,memorySizeBytes,disks,nics,createTime,guestTools"
)
HOSTS = "/api/clustermgmt/v4.2/config/hosts"

CLUSTER = ["cluster", "cluster_ext_id"]
VM = [*CLUSTER, "vm"]

STATISTICS = {
    "cpu_usage_ratio": (
        "hypervisorCpuUsagePpm",
        1,
        1000000,
        "CPU usage of the VM, 0 to 1",
        "in parts per million, divided by 1000000",
    ),
    "memory_usage_ratio": (
        "memoryUsagePpm",
        1,
        1000000,
        "Memory usage of the VM, 0 to 1",
        "in parts per million, divided by 1000000",
    ),
    "iops": (
        "controllerNumIops",
        1,
        1,
        "Storage I/O operations per second of the VM",
        "per second",
    ),
    "io_latency_seconds": (
        "controllerAvgIoLatencyMicros",
        1,
        1000000,
        "Average latency of a storage I/O operation of the VM, in seconds",
        "in microseconds, divided by 1000000",
    ),
    "io_throughput_bytes_per_second": (
        "controllerIoBandwidthKbps",
        1000,
        1,
        "Storage I/O throughput of the VM, in bytes per second",
        "in kilobytes per second, multiplied by 1000",
    ),
}
STATISTIC_FIELDS = ",".join(f"stats/{field}" for field, *_ in STATISTICS.values())


def collect_vms(client: Client, names: Names) -> list[Metric]:
    return vm_metrics(client.read_list(VMS, select=VM_FIELDS), names)


def vm_metrics(vms: list[dict], names: Names) -> list[Metric]:
    counts: Counter = Counter()
    vcpus: Counter = Counter()
    memory: Counter = Counter()
    for vm in vms:
        cluster_ext_id = str((vm.get("cluster") or {}).get("extId", ""))
        group = (*cluster_labels(names, cluster_ext_id), str(vm.get("powerState", "")))
        counts[group] += 1
        topology = [vm.get("numSockets"), vm.get("numCoresPerSocket"), vm.get("numThreadsPerCore")]
        if None not in topology:
            vcpus[group] += topology[0] * topology[1] * topology[2]
        if vm.get("memorySizeBytes") is not None:
            memory[group] += vm["memorySizeBytes"]

    labels = [*CLUSTER, "power_state"]
    return [
        counted(
            "nutscope_vms_count",
            "Number of VMs of the cluster with this power state: ON, OFF, PAUSED or "
            "UNDETERMINED. Source: vmm ahv/config/vms, cluster.extId and powerState.",
            labels,
            counts,
        ),
        counted(
            "nutscope_vms_vcpus",
            "Number of vCPUs given to the VMs of the cluster with this power state. The "
            "vCPUs of a VM are numSockets times numCoresPerSocket times numThreadsPerCore, "
            "added up over the VMs. Source: vmm ahv/config/vms, numSockets, "
            "numCoresPerSocket and numThreadsPerCore.",
            labels,
            vcpus,
        ),
        counted(
            "nutscope_vms_memory_bytes",
            "Memory given to the VMs of the cluster with this power state, in bytes, added "
            "up over the VMs. Source: vmm ahv/config/vms, memorySizeBytes, in bytes.",
            labels,
            memory,
        ),
    ]


def counted(name: str, help_text: str, labels: list[str], values: Counter) -> Metric:
    metric = GaugeMetricFamily(name, help_text, labels=labels)
    for key in sorted(values):
        metric.add_metric(key, values[key])
    return metric


def collect_vm_details(client: Client, names: Names) -> list[Metric]:
    vms = client.read_list(VMS, select=VM_FIELDS)
    hosts = {host["extId"]: str(host.get("hostName", "")) for host in client.read_list(HOSTS)}
    return vm_detail_metrics(vms, hosts, names)


def vm_detail_metrics(vms: list[dict], hosts: dict[str, str], names: Names) -> list[Metric]:
    labels = vm_labels(vms, names)
    info = GaugeMetricFamily(
        "nutscope_vms_vm_info",
        "Always 1. The labels say what the VM is: its power state (ON, OFF, PAUSED or "
        "UNDETERMINED), the host it runs on (empty when it runs on none) and how it is "
        "protected (UNPROTECTED, PD_PROTECTED or RULE_PROTECTED). "
        "Source: vmm ahv/config/vms, powerState, host.extId and protectionType; the name "
        "of the host is hostName in clustermgmt hosts.",
        labels=[*VM, "power_state", "host", "protection_type"],
    )
    vcpus = per_vm(
        "vcpus",
        "Number of vCPUs of the VM: numSockets times numCoresPerSocket times "
        "numThreadsPerCore. Source: vmm ahv/config/vms, these three fields.",
    )
    memory = per_vm(
        "memory_bytes",
        "Memory given to the VM, in bytes. Source: vmm ahv/config/vms, memorySizeBytes, in bytes.",
    )
    disks = per_vm(
        "disks",
        "Number of disks of the VM, virtual disks and volume groups attached as a disk. "
        "Source: vmm ahv/config/vms, number of items of disks.",
    )
    disk_size = per_vm(
        "disk_size_bytes",
        "Size of the virtual disks of the VM, in bytes, added up. A volume group "
        "attached as a disk carries no size and adds nothing. "
        "Source: vmm ahv/config/vms, disks.backingInfo.diskSizeBytes, in bytes.",
    )
    nics = per_vm(
        "nics",
        "Number of network cards of the VM. Source: vmm ahv/config/vms, number of items of nics.",
    )
    created = per_vm(
        "created_timestamp_seconds",
        "Unix time at which the VM was created. Source: vmm ahv/config/vms, createTime.",
    )
    tools_info = GaugeMetricFamily(
        "nutscope_vms_vm_guest_tools_info",
        "Always 1, only for a VM for which Prism Central returns guest tools. The labels "
        "say the version of Nutanix Guest Tools installed on the VM (empty when Prism "
        "Central returns none) and the version available on the cluster. "
        "Source: vmm ahv/config/vms, guestTools.version and guestTools.availableVersion.",
        labels=[*VM, "version", "available_version"],
    )
    tools_installed = per_vm(
        "guest_tools_installed",
        "1 when Nutanix Guest Tools is installed on the VM, 0 when not. "
        "Source: vmm ahv/config/vms, guestTools.isInstalled.",
    )
    tools_enabled = per_vm(
        "guest_tools_enabled",
        "1 when Nutanix Guest Tools is enabled for the VM, 0 when not. "
        "Source: vmm ahv/config/vms, guestTools.isEnabled.",
    )
    tools_reachable = per_vm(
        "guest_tools_reachable",
        "1 when the communication from the VM to the controller VM is active, 0 when "
        "not. "
        "Source: vmm ahv/config/vms, guestTools.isReachable.",
    )
    tools_flags = [
        (tools_installed, "isInstalled"),
        (tools_enabled, "isEnabled"),
        (tools_reachable, "isReachable"),
    ]
    for vm in vms:
        if vm.get("extId") not in labels:
            continue
        of_vm = labels[vm["extId"]]
        host_ext_id = str((vm.get("host") or {}).get("extId", ""))
        info.add_metric(
            [
                *of_vm,
                str(vm.get("powerState", "")),
                hosts.get(host_ext_id) or host_ext_id,
                str(vm.get("protectionType", "")),
            ],
            1,
        )
        topology = [vm.get("numSockets"), vm.get("numCoresPerSocket"), vm.get("numThreadsPerCore")]
        if None not in topology:
            vcpus.add_metric(of_vm, topology[0] * topology[1] * topology[2])
        if vm.get("memorySizeBytes") is not None:
            memory.add_metric(of_vm, vm["memorySizeBytes"])
        backings = [disk.get("backingInfo") or {} for disk in vm.get("disks") or []]
        disks.add_metric(of_vm, len(backings))
        disk_size.add_metric(of_vm, sum(backing.get("diskSizeBytes", 0) for backing in backings))
        nics.add_metric(of_vm, len(vm.get("nics") or []))
        if vm.get("createTime"):
            created.add_metric(of_vm, datetime.fromisoformat(vm["createTime"]).timestamp())
        tools = vm.get("guestTools")
        if tools is not None:
            versions = [str(tools.get("version", "")), str(tools.get("availableVersion", ""))]
            tools_info.add_metric([*of_vm, *versions], 1)
            for metric, field in tools_flags:
                if tools.get(field) is not None:
                    metric.add_metric(of_vm, int(tools[field]))
    return [
        info,
        vcpus,
        memory,
        disks,
        disk_size,
        nics,
        created,
        tools_info,
        tools_installed,
        tools_enabled,
        tools_reachable,
    ]


def per_vm(end: str, help_text: str) -> GaugeMetricFamily:
    return GaugeMetricFamily(f"nutscope_vms_vm_{end}", help_text, labels=VM)


def collect_vm_stats(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    vms = client.read_list(VMS, select=VM_FIELDS)
    window = window_query(now()).lstrip("?")
    stats = client.read_list(VM_STATS, select=STATISTIC_FIELDS, query=window)
    return vm_stat_metrics(stats, vms, names)


def vm_stat_metrics(stats: list[dict], vms: list[dict], names: Names) -> list[Metric]:
    labels = vm_labels(vms, names)
    metrics: list[Metric] = []
    for end, (field, multiply, divide, what, unit) in STATISTICS.items():
        metric = GaugeMetricFamily(
            f"nutscope_vms_vm_{end}",
            f"{what}, last sample of the last {WINDOW.seconds // 60} minutes. "
            f"Source: vmm ahv/stats/vms, stats.{field}, {unit}.",
            labels=VM,
        )
        for entry in stats:
            ext_id = str(entry.get("extId", ""))
            value = last_value(entry.get("stats"), field)
            if value is not None and ext_id in labels:
                metric.add_metric(labels[ext_id], value * multiply / divide)
        metrics.append(metric)
    return metrics


def vm_labels(vms: list[dict], names: Names) -> dict[str, list[str]]:
    described = [
        (
            vm["extId"],
            str((vm.get("cluster") or {}).get("extId", "")),
            str(vm.get("name") or vm["extId"]),
        )
        for vm in vms
        if "extId" in vm
    ]
    used = Counter((cluster_ext_id, name) for _, cluster_ext_id, name in described)
    return {
        ext_id: [
            *cluster_labels(names, cluster_ext_id),
            name if used[(cluster_ext_id, name)] == 1 else f"{name} {ext_id}",
        ]
        for ext_id, cluster_ext_id, name in described
    }


def last_value(samples: list[dict] | None, field: str) -> float | None:
    values = [sample[field] for sample in samples or [] if sample.get(field) is not None]
    return values[-1] if values else None


def collect_images(client: Client, names: Names) -> list[Metric]:
    return image_metrics(client.read_list(IMAGES))


def image_metrics(images: list[dict]) -> list[Metric]:
    counts: Counter = Counter()
    sizes: Counter = Counter()
    for image in images:
        image_type = (str(image.get("type", "")),)
        counts[image_type] += 1
        if image.get("sizeBytes") is not None:
            sizes[image_type] += image["sizeBytes"]
    return [
        counted(
            "nutscope_vms_images",
            "Number of images of this type: DISK_IMAGE or ISO_IMAGE. "
            "Source: vmm content/images, type.",
            ["type"],
            counts,
        ),
        counted(
            "nutscope_vms_images_size_bytes",
            "Size of the images of this type, in bytes, added up over the images. "
            "Source: vmm content/images, sizeBytes, in bytes.",
            ["type"],
            sizes,
        ),
    ]


def collect_templates(client: Client, names: Names) -> list[Metric]:
    return template_metrics(client.read_list(TEMPLATES))


def template_metrics(templates: list[dict]) -> list[Metric]:
    return [
        GaugeMetricFamily(
            "nutscope_vms_templates",
            "Number of VM templates. Source: vmm content/templates, number of items.",
            value=len(templates),
        )
    ]


def collect_anti_affinity_policies(client: Client, names: Names) -> list[Metric]:
    return anti_affinity_policy_metrics(client.read_list(ANTI_AFFINITY_POLICIES), names)


def anti_affinity_policy_metrics(policies: list[dict], names: Names) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_vms_anti_affinity_policy_vms",
        "Number of VMs in this legacy VM-VM anti-affinity policy, a policy made of a VM "
        "group through aCLI in Prism Element. The policy asks to keep its VMs on "
        "different hosts, so with fewer than 2 VMs it separates nothing. "
        "Source: vmm ahv/policies/legacy-vm-anti-affinity-policies, number of items of "
        "vms, with name and cluster.extId.",
        labels=[*CLUSTER, "policy"],
    )
    described = [
        (
            str((policy.get("cluster") or {}).get("extId", "")),
            str(policy.get("name") or policy.get("extId", "")),
            policy,
        )
        for policy in policies
    ]
    used = Counter((cluster_ext_id, name) for cluster_ext_id, name, _ in described)
    for cluster_ext_id, name, policy in described:
        if used[(cluster_ext_id, name)] > 1:
            name = f"{name} {policy.get('extId', '')}"
        labels = [*cluster_labels(names, cluster_ext_id), name]
        metric.add_metric(labels, len(policy.get("vms") or []))
    return [metric]


def collect_image_placement_policies(client: Client, names: Names) -> list[Metric]:
    return image_placement_policy_metrics(client.read_list(IMAGE_PLACEMENT_POLICIES))


def image_placement_policy_metrics(policies: list[dict]) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_vms_image_placement_policy_info",
        "Always 1. One series per image placement policy. placement_type is SOFT when "
        "images can also be placed on clusters other than those of the policy, HARD "
        "when they can only be placed on those. enforcement_state is ACTIVE when the "
        "policy is being enforced, SUSPENDED when its enforcement is suspended. A label "
        "is empty when the answer lacks the field. Source: vmm "
        "images/config/placement-policies, name, placementType and enforcementState.",
        labels=["policy", "placement_type", "enforcement_state"],
    )
    used = Counter(str(policy.get("name") or policy.get("extId", "")) for policy in policies)
    for policy in policies:
        name = str(policy.get("name") or policy.get("extId", ""))
        if used[name] > 1:
            name = f"{name} {policy.get('extId', '')}"
        state = [str(policy.get("placementType", "")), str(policy.get("enforcementState", ""))]
        metric.add_metric([name, *state], 1)
    return [metric]


def collect_vm_anti_affinity_policies(client: Client, names: Names) -> list[Metric]:
    return [
        affinity_policy_vms(
            "nutscope_vms_vm_anti_affinity_policy_vms",
            "Number of VMs of this VM-VM anti-affinity policy of Prism Central, a policy "
            "that keeps the VMs of a category on different hosts, per state: compliant, "
            "non_compliant or pending. "
            "Source: vmm ahv/policies/vm-anti-affinity-policies, numCompliantVms, "
            "numNonCompliantVms and numPendingVms, with name.",
            client.read_list(VM_ANTI_AFFINITY_POLICIES),
        )
    ]


def collect_vm_host_affinity_policies(client: Client, names: Names) -> list[Metric]:
    policies = client.read_list(VM_HOST_AFFINITY_POLICIES)
    hosts = GaugeMetricFamily(
        "nutscope_vms_host_affinity_policy_hosts",
        "Number of hosts the VMs of this VM-host affinity policy may run on. "
        "Source: vmm ahv/policies/vm-host-affinity-policies, numHosts, with name.",
        labels=["policy"],
    )
    for policy_name, policy in zip(policy_names(policies), policies, strict=True):
        if policy.get("numHosts") is not None:
            hosts.add_metric([policy_name], policy["numHosts"])
    return [
        affinity_policy_vms(
            "nutscope_vms_host_affinity_policy_vms",
            "Number of VMs of this VM-host affinity policy of Prism Central, a policy "
            "that keeps the VMs of a category on the hosts of a category, per state: "
            "compliant or non_compliant. "
            "Source: vmm ahv/policies/vm-host-affinity-policies, numCompliantVms and "
            "numNonCompliantVms, with name.",
            policies,
        ),
        hosts,
    ]


STARTUP_CONFLICTS = {
    "dependency": "numDependencyConflicts",
    "start_condition": "numStartConditionConflicts",
}


def collect_vm_startup_policies(client: Client, names: Names) -> list[Metric]:
    policies = client.read_list(VM_STARTUP_POLICIES)
    conflicts = GaugeMetricFamily(
        "nutscope_vms_startup_policy_conflicts",
        "Number of conflicts of this VM startup policy, per type: dependency or "
        "start_condition. Source: vmm ahv/policies/vm-startup-policies, "
        "numDependencyConflicts and numStartConditionConflicts, with name.",
        labels=["policy", "type"],
    )
    for policy_name, policy in zip(policy_names(policies), policies, strict=True):
        for kind, field in STARTUP_CONFLICTS.items():
            if policy.get(field) is not None:
                conflicts.add_metric([policy_name, kind], policy[field])
    return [
        affinity_policy_vms(
            "nutscope_vms_startup_policy_vms",
            "Number of VMs of this VM startup policy of Prism Central, a policy that "
            "sets the order in which the VMs of categories are started, per state: "
            "compliant, non_compliant or pending. "
            "Source: vmm ahv/policies/vm-startup-policies, numCompliantVms, "
            "numNonCompliantVms and numPendingVms, with name.",
            policies,
        ),
        conflicts,
    ]


def collect_image_rate_limit_policies(client: Client, names: Names) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_vms_image_rate_limit_kbps",
        "Network bandwidth an image operation may use on the clusters of this image "
        "rate limit policy, in the unit the specification writes as KBps. "
        "Source: vmm images/config/rate-limit-policies, rateLimitKbps, with name.",
        labels=["policy"],
    )
    for policy in client.read_list(IMAGE_RATE_LIMIT_POLICIES):
        if policy.get("rateLimitKbps") is not None:
            name = str(policy.get("name") or policy.get("extId", ""))
            metric.add_metric([name], policy["rateLimitKbps"])
    return [metric]


AFFINITY_STATES = {
    "compliant": "numCompliantVms",
    "non_compliant": "numNonCompliantVms",
    "pending": "numPendingVms",
}


def policy_names(policies: list[dict]) -> list[str]:
    names = [str(policy.get("name") or policy.get("extId", "")) for policy in policies]
    used = Counter(names)
    return [
        f"{name} {policy.get('extId', '')}" if used[name] > 1 else name
        for name, policy in zip(names, policies, strict=True)
    ]


def affinity_policy_vms(name: str, documentation: str, policies: list[dict]) -> Metric:
    metric = GaugeMetricFamily(name, documentation, labels=["policy", "state"])
    for policy_name, policy in zip(policy_names(policies), policies, strict=True):
        for state, field in AFFINITY_STATES.items():
            if policy.get(field) is not None:
                metric.add_metric([policy_name, state], policy[field])
    return metric


# One request for the list of policies, then one per policy and one more per further 100 VMs
# of the policy. The endpoint has no filter, so every VM of the policy is read.
def collect_vm_anti_affinity_policy_clusters(client: Client, names: Names) -> list[Metric]:
    return [
        policy_cluster_vms(
            "nutscope_vms_vm_anti_affinity_policy_cluster_vms",
            "VM-VM anti-affinity policy",
            VM_ANTI_AFFINITY_POLICIES,
            client,
            names,
        )
    ]


def collect_vm_host_affinity_policy_clusters(client: Client, names: Names) -> list[Metric]:
    return [
        policy_cluster_vms(
            "nutscope_vms_host_affinity_policy_cluster_vms",
            "VM-host affinity policy",
            VM_HOST_AFFINITY_POLICIES,
            client,
            names,
        )
    ]


def collect_vm_startup_policy_clusters(client: Client, names: Names) -> list[Metric]:
    return [
        policy_cluster_vms(
            "nutscope_vms_startup_policy_cluster_vms",
            "VM startup policy",
            VM_STARTUP_POLICIES,
            client,
            names,
        )
    ]


def policy_cluster_vms(
    name: str, kind: str, policies_path: str, client: Client, names: Names
) -> Metric:
    documentation = (
        f"Number of VMs of this {kind} of Prism Central that are on this cluster. "
        "A policy without VMs gives no series. A VM whose answer lacks cluster is counted "
        "with empty cluster labels. A name used by several policies is followed by the "
        "identifier of the policy. "
        f"Source: vmm {policies_path.removeprefix('/api/vmm/v4.2/')}/{{extId}}/"
        "vm-compliance-states, number of items per cluster.extId."
    )
    policies = client.read_list(policies_path)
    counts: Counter = Counter()
    for policy_name, policy in zip(policy_names(policies), policies, strict=True):
        if not policy.get("extId"):
            continue
        states = client.read_list(f"{policies_path}/{policy['extId']}/vm-compliance-states")
        for state in states:
            cluster_ext_id = str((state.get("cluster") or {}).get("extId", ""))
            counts[(*cluster_labels(names, cluster_ext_id), policy_name)] += 1
    return counted(name, documentation, [*CLUSTER, "policy"], counts)
