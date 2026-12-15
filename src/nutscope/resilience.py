from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import CLUSTERS, Names, cluster_labels
from nutscope.prism import Client

LABELS = ["cluster", "cluster_ext_id"]
SOURCE = "Source: clustermgmt clusters, config"
FAULT_TOLERANCE = f"{SOURCE}.faultToleranceState"
CLUSTER_PROFILES = "/api/clustermgmt/v4.2/config/cluster-profiles"


def collect_cluster_state(client: Client, names: Names) -> list[Metric]:
    return cluster_state_metrics(client.read_list(CLUSTERS), names)


def add_number(metric: GaugeMetricFamily, labels: list[str], value: int | bool | None) -> None:
    if value is not None:
        metric.add_metric(labels, int(value))


def text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def cluster_state_metrics(clusters: list[dict], names: Names) -> list[Metric]:
    operation_mode = GaugeMetricFamily(
        "nutscope_resilience_cluster_operation_mode",
        "Always 1. mode is the operation mode of the cluster: NORMAL, READ_ONLY, "
        "STAND_ALONE, SWITCH_TO_TWO_NODE or OVERRIDE. No series for a cluster without "
        f"an operation mode, such as Prism Central. {SOURCE}.operationMode.",
        labels=[*LABELS, "mode"],
    )
    available = GaugeMetricFamily(
        "nutscope_resilience_cluster_available",
        f"1 when the cluster is available to contact, else 0. {SOURCE}.isAvailable.",
        labels=LABELS,
    )
    tolerance_current = GaugeMetricFamily(
        "nutscope_resilience_cluster_fault_tolerance_current",
        "Maximum fault tolerance that the cluster supports currently: 0 when it can "
        "not handle any fault. The specification gives no unit. "
        f"{FAULT_TOLERANCE}.currentMaxFaultTolerance.",
        labels=LABELS,
    )
    tolerance_desired = GaugeMetricFamily(
        "nutscope_resilience_cluster_fault_tolerance_desired",
        "Maximum fault tolerance desired for the cluster. The specification gives no "
        f"unit. {FAULT_TOLERANCE}.desiredMaxFaultTolerance.",
        labels=LABELS,
    )
    tolerance_info = GaugeMetricFamily(
        "nutscope_resilience_cluster_fault_tolerance_info",
        "Always 1. domain_awareness_level is NODE, BLOCK, RACK or DISK. current and "
        "desired are CFT_0N_AND_0D (can not handle any fault with a node or a disk), "
        "CFT_1N_OR_1D (one node or one disk), CFT_2N_OR_2D (two nodes or two disks), "
        "CFT_1N_AND_1D (one node and one disk on the other node simultaneously), "
        "CFT_1N_OR_1D_STRICT or CFT_2N_OR_2D_STRICT. A label is empty when the "
        f"cluster lacks the field. {FAULT_TOLERANCE}, domainAwarenessLevel, "
        "currentClusterFaultTolerance and desiredClusterFaultTolerance.",
        labels=[*LABELS, "domain_awareness_level", "current", "desired"],
    )
    redundancy_factor = GaugeMetricFamily(
        "nutscope_resilience_cluster_redundancy_factor",
        f"Redundancy factor of the cluster. {SOURCE}.redundancyFactor.",
        labels=LABELS,
    )
    version_info = GaugeMetricFamily(
        "nutscope_resilience_cluster_version_info",
        "Always 1. version is the software version of the cluster and build_type its "
        "build type. lts is true when the release is categorized as long-term, false "
        "when it is not, and empty when the cluster lacks the field. No series for a "
        f"cluster without a version. {SOURCE}.buildInfo.version, "
        "config.buildInfo.buildType and config.isLts.",
        labels=[*LABELS, "version", "build_type", "lts"],
    )
    remote_support = GaugeMetricFamily(
        "nutscope_resilience_cluster_remote_support_enabled",
        f"1 when remote support is enabled on the cluster, else 0. {SOURCE}"
        ".isRemoteSupportEnabled.",
        labels=LABELS,
    )
    password_login = GaugeMetricFamily(
        "nutscope_resilience_cluster_password_remote_login_enabled",
        "1 when logging in to the cluster over SSH with a password is enabled, else 0. "
        f"{SOURCE}.isPasswordRemoteLoginEnabled.",
        labels=LABELS,
    )
    pulse = GaugeMetricFamily(
        "nutscope_resilience_cluster_pulse_enabled",
        f"1 when Pulse is enabled for the cluster, else 0. {SOURCE}.pulseStatus.isEnabled.",
        labels=LABELS,
    )
    upgrade_status = GaugeMetricFamily(
        "nutscope_resilience_cluster_upgrade_status",
        "Always 1. status is the upgrade status of the cluster: PENDING, DOWNLOADING, "
        "QUEUED, PREUPGRADE, UPGRADING, SUCCEEDED, FAILED, CANCELLED or SCHEDULED. "
        "SUCCEEDED says that the cluster was upgraded successfully. No series for a "
        "cluster without an upgrade status, such as Prism Central. Source: clustermgmt "
        "clusters, upgradeStatus.",
        labels=[*LABELS, "status"],
    )
    for cluster in clusters:
        labels = cluster_labels(names, str(cluster.get("extId", "")))
        if "upgradeStatus" in cluster:
            upgrade_status.add_metric([*labels, str(cluster["upgradeStatus"])], 1)
        config = cluster.get("config") or {}
        tolerance = config.get("faultToleranceState") or {}
        build = config.get("buildInfo") or {}
        if "operationMode" in config:
            operation_mode.add_metric([*labels, str(config["operationMode"])], 1)
        add_number(available, labels, config.get("isAvailable"))
        add_number(tolerance_current, labels, tolerance.get("currentMaxFaultTolerance"))
        add_number(tolerance_desired, labels, tolerance.get("desiredMaxFaultTolerance"))
        if tolerance:
            tolerance_info.add_metric(
                [
                    *labels,
                    text(tolerance.get("domainAwarenessLevel")),
                    text(tolerance.get("currentClusterFaultTolerance")),
                    text(tolerance.get("desiredClusterFaultTolerance")),
                ],
                1,
            )
        add_number(redundancy_factor, labels, config.get("redundancyFactor"))
        if "version" in build:
            version_info.add_metric(
                [
                    *labels,
                    str(build["version"]),
                    text(build.get("buildType")),
                    text(config.get("isLts")),
                ],
                1,
            )
        add_number(remote_support, labels, config.get("isRemoteSupportEnabled"))
        add_number(password_login, labels, config.get("isPasswordRemoteLoginEnabled"))
        add_number(pulse, labels, (config.get("pulseStatus") or {}).get("isEnabled"))
    return [
        operation_mode,
        available,
        tolerance_current,
        tolerance_desired,
        tolerance_info,
        redundancy_factor,
        version_info,
        remote_support,
        password_login,
        pulse,
        upgrade_status,
    ]


def collect_cluster_profiles(client: Client, names: Names) -> list[Metric]:
    return cluster_profile_metrics(client.read_list(CLUSTER_PROFILES), names)


def cluster_profile_metrics(profiles: list[dict], names: Names) -> list[Metric]:
    clusters = GaugeMetricFamily(
        "nutscope_resilience_cluster_profile_clusters",
        "Number of clusters the cluster profile is applied to. "
        "Source: clustermgmt cluster-profiles, clusterCount, with name.",
        labels=["profile"],
    )
    drifted = GaugeMetricFamily(
        "nutscope_resilience_cluster_profile_drifted_clusters",
        "Number of clusters whose settings no longer match the cluster profile. "
        "Source: clustermgmt cluster-profiles, driftedClusterCount, with name.",
        labels=["profile"],
    )
    compliant = GaugeMetricFamily(
        "nutscope_resilience_cluster_profile_compliant",
        "1 when the settings of the cluster match its cluster profile, 0 when they have "
        "drifted. Source: clustermgmt cluster-profiles, clusters.isCompliant.",
        labels=[*LABELS, "profile"],
    )
    drifts = GaugeMetricFamily(
        "nutscope_resilience_cluster_profile_drifts",
        "Number of settings of the cluster that differ from its cluster profile. "
        "Source: clustermgmt cluster-profiles, number of items of clusters.configDrifts.",
        labels=[*LABELS, "profile"],
    )
    for profile in profiles:
        name = str(profile.get("name") or profile.get("extId", ""))
        add_number(clusters, [name], profile.get("clusterCount"))
        add_number(drifted, [name], profile.get("driftedClusterCount"))
        for cluster in profile.get("clusters") or []:
            labels = [*cluster_labels(names, str(cluster.get("extId", ""))), name]
            add_number(compliant, labels, cluster.get("isCompliant"))
            if cluster.get("configDrifts") is not None:
                drifts.add_metric(labels, len(cluster["configDrifts"]))
    return [clusters, drifted, compliant, drifts]
