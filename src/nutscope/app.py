import http.client
import logging
import threading
import time
from collections.abc import Callable
from functools import partial
from typing import TypeVar

from prometheus_client import CollectorRegistry, Info, Metric, start_http_server
from prometheus_client.core import GaugeMetricFamily

from nutscope import (
    __version__,
    capacity,
    clusters,
    clustersettings,
    dataprotection,
    files,
    flow,
    hardware,
    iam,
    licensing,
    lifecycle,
    monitoring,
    network,
    objects,
    pcie,
    prismcentral,
    resilience,
    security,
    storage,
    vms,
    volumes,
)
from nutscope.clusters import Names
from nutscope.prism import Client, CredentialRejected, RequestFailed

log = logging.getLogger("nutscope")
T = TypeVar("T")

Collector = Callable[[Client, Names], list[Metric]]
COLLECTORS: dict[str, Collector] = {
    "lcm_entities": lifecycle.collect_entities,
    "lcm_summaries": lifecycle.collect_summaries,
    "lifecycle_config": lifecycle.collect_config,
    "lifecycle_status": lifecycle.collect_status,
    "lifecycle_histories": lifecycle.collect_histories,
    "lifecycle_bundles": lifecycle.collect_bundles,
    "security_summaries": security.collect_summaries,
    "security_stigs": security.collect_stigs,
    "security_passwords": security.collect_passwords,
    "security_certificates": security.collect_certificates,
    "iam_users_and_keys": iam.collect,
    "iam_directory_services": iam.collect_directory_services,
    "iam_user_groups": iam.collect_user_groups,
    "iam_roles": iam.collect_roles,
    "iam_authorization_policies": iam.collect_authorization_policies,
    "monitoring_alerts": monitoring.collect_alerts,
    "monitoring_events": monitoring.collect_events,
    "monitoring_email_config": monitoring.collect_email_config,
    "capacity_clusters": capacity.collect_clusters,
    "capacity_hosts": capacity.collect_hosts,
    "capacity_storage_containers": capacity.collect_storage_containers,
    "storage_container_settings": storage.collect_container_settings,
    "storage_container_stats": storage.collect_container_stats,
    "resilience_clusters": resilience.collect_cluster_state,
    "resilience_cluster_profiles": resilience.collect_cluster_profiles,
    "capacity_host_stats": capacity.collect_host_stats,
    "licensing_licenses": licensing.collect_licenses,
    "licensing_license_consumption": licensing.collect_license_consumption,
    "licensing_eula": licensing.collect_eula,
    "licensing_entitlements": licensing.collect_entitlements,
    "licensing_compliances": licensing.collect_compliances,
    "licensing_violations": licensing.collect_violations,
    "licensing_settings": licensing.collect_settings,
    "dataprotection_recovery_points": dataprotection.collect_recovery_points,
    "dataprotection_capabilities": dataprotection.collect_capabilities,
    "dataprotection_protection_policies": dataprotection.collect_protection_policies,
    "dataprotection_storage_policies": dataprotection.collect_storage_policies,
    "dataprotection_recovery_plans": dataprotection.collect_recovery_plans,
    "dataprotection_recovery_plan_jobs": dataprotection.collect_recovery_plan_jobs,
    "dataprotection_consistency_groups": dataprotection.collect_consistency_groups,
    "dataprotection_entity_sync_policies": dataprotection.collect_entity_sync_policies,
    "volumes_volume_groups": volumes.collect_volume_groups,
    "volumes_iscsi_clients": volumes.collect_iscsi_clients,
    "hardware_disks": hardware.collect_disks,
    "hardware_nics": hardware.collect_nics,
    "hardware_hosts": hardware.collect_hosts,
    "hardware_pcie_devices": pcie.collect_devices,
    "network_subnets": network.collect_subnets,
    "network_subnet_usage": network.collect_subnet_usage,
    "network_virtual_switches": network.collect_virtual_switches,
    "network_uplink_bonds": network.collect_uplink_bonds,
    "network_controllers": network.collect_controllers,
    "network_gateways": network.collect_gateways,
    "network_vpn_connections": network.collect_vpn_connections,
    "network_bgp_sessions": network.collect_bgp_sessions,
    "network_ipfix_exporters": network.collect_ipfix_exporters,
    "flow_security_policies": flow.collect_security_policies,
    "flow_vpcs": flow.collect_vpcs,
    "flow_floating_ips": flow.collect_floating_ips,
    "flow_routing_policies": flow.collect_routing_policies,
    "flow_layer2_stretches": flow.collect_layer2_stretches,
    "vms_inventory": vms.collect_vms,
    "vms_images": vms.collect_images,
    "vms_templates": vms.collect_templates,
    "vms_details": vms.collect_vm_details,
    "vms_stats": vms.collect_vm_stats,
    "vms_anti_affinity_policies": vms.collect_anti_affinity_policies,
    "vms_vm_anti_affinity_policies": vms.collect_vm_anti_affinity_policies,
    "vms_vm_host_affinity_policies": vms.collect_vm_host_affinity_policies,
    "vms_vm_startup_policies": vms.collect_vm_startup_policies,
    "vms_image_rate_limit_policies": vms.collect_image_rate_limit_policies,
    "vms_image_placement_policies": vms.collect_image_placement_policies,
    "files_file_servers": files.collect_file_servers,
    "prismcentral_domain_managers": prismcentral.collect_domain_managers,
    "prismcentral_backup_targets": prismcentral.collect_backup_targets,
    "prismcentral_tasks": prismcentral.collect_tasks,
    "prismcentral_categories": prismcentral.collect_categories,
    "prismcentral_report_configs": prismcentral.collect_report_configs,
    "objects_object_stores": objects.collect_object_stores,
    "objects_store_statistics": objects.collect_store_statistics,
    "files_file_server_settings": files.collect_file_server_settings,
    "clustersettings_snmp": clustersettings.collect_snmp,
    "clustersettings_rsyslog_servers": clustersettings.collect_rsyslog_servers,
    "clustersettings_rackable_units": clustersettings.collect_rackable_units,
    "clustersettings_cvms": clustersettings.collect_cvms,
    "prismcentral_products": prismcentral.collect_products,
    "prismcentral_registrations": prismcentral.collect_registrations,
    "hardware_disk_stats": hardware.collect_disk_stats,
    "vms_vm_anti_affinity_policy_clusters": vms.collect_vm_anti_affinity_policy_clusters,
    "vms_vm_host_affinity_policy_clusters": vms.collect_vm_host_affinity_policy_clusters,
    "vms_vm_startup_policy_clusters": vms.collect_vm_startup_policy_clusters,
    "licensing_allowances": licensing.collect_allowances,
    "flow_routes": flow.collect_routes,
    "flow_address_groups": flow.collect_address_groups,
    "flow_entity_groups": flow.collect_entity_groups,
    "network_bgp_routes": network.collect_bgp_routes,
    "monitoring_user_defined_policies": monitoring.collect_user_defined_policies,
}


# Collectors of settings and inventories that change when somebody changes them. They are
# read at one refresh out of `slow_every`; in between, their last result is served again.
SLOW_PREFIXES = (
    "licensing_",
    "iam_",
    "security_",
    "lcm_",
    "lifecycle_config",
    "lifecycle_bundles",
    "lifecycle_histories",
    "prismcentral_categories",
    "prismcentral_report_configs",
    "vms_images",
    "vms_templates",
    "vms_anti_affinity_policies",
    "vms_vm_",
    "vms_image_",
    "flow_security_policies",
    "flow_routing_policies",
    "resilience_cluster_profiles",
    "dataprotection_protection_policies",
    "dataprotection_storage_policies",
    "dataprotection_recovery_plans",
    "dataprotection_capabilities",
    "dataprotection_consistency_groups",
    "dataprotection_entity_sync_policies",
    "network_virtual_switches",
    "network_ipfix_exporters",
    "storage_container_settings",
    "hardware_pcie_devices",
    "clustersettings_",
    "prismcentral_products",
    "flow_routes",
    "flow_address_groups",
    "flow_entity_groups",
    "monitoring_user_defined_policies",
)
SLOW = frozenset(name for name in COLLECTORS if name.startswith(SLOW_PREFIXES))


class Snapshot:
    def __init__(self) -> None:
        self.metrics: dict[str, list[Metric]] = {}

    def collect(self) -> list[Metric]:
        joined: dict[str, Metric] = {}
        for metrics in list(self.metrics.values()):
            for metric in metrics:
                if metric.name not in joined:
                    joined[metric.name] = Metric(
                        metric.name, metric.documentation, metric.type, metric.unit
                    )
                joined[metric.name].samples += metric.samples
        return list(joined.values())


def labelled(metrics: list[Metric], pc: str) -> list[Metric]:
    for metric in metrics:
        metric.samples = [
            sample._replace(labels={**sample.labels, "pc": pc}) for sample in metric.samples
        ]
    return metrics


def build_registry(snapshot: Snapshot) -> CollectorRegistry:
    registry = CollectorRegistry()
    build = Info("nutscope_build", "Version of the running nutscope exporter", registry=registry)
    build.info({"version": __version__})
    registry.register(snapshot)
    return registry


def refresh(
    client: Client,
    collectors: dict[str, Collector] = COLLECTORS,
    known_names: Names | None = None,
    kept: dict[str, list[Metric]] | None = None,
    read_slow: bool = True,
) -> list[Metric]:
    success = GaugeMetricFamily(
        "nutscope_collector_success",
        "1 when the last refresh of this collector read everything it needs, else 0.",
        labels=["collector"],
    )
    failure = GaugeMetricFamily(
        "nutscope_collector_failure",
        "1 for a collector that failed at the last refresh. The label reason says why: the "
        "HTTP status Prism Central answered, such as 403 when the role of the account does "
        "not allow the endpoint, or credential_rejected, too_many_pages, network, unexpected.",
        labels=["collector", "reason"],
    )
    started = time.time()
    sent_before = client.sent
    client.forget()
    read_names = partial(clusters.read_names, client)
    names = attempt("cluster_names", read_names, success, failure)
    if known_names is not None:
        if names is None:
            names = dict(known_names)
        else:
            known_names.clear()
            known_names.update(names)
    names = names or {}
    metrics: list[Metric] = clusters.name_metrics(names)
    took = GaugeMetricFamily(
        "nutscope_collector_duration_seconds",
        "Time this collector took at the last refresh, in seconds. Requests are paced, so "
        "it grows with the number of requests.",
        labels=["collector"],
    )
    sent = GaugeMetricFamily(
        "nutscope_collector_requests",
        "Requests this collector sent to Prism Central at the last refresh. A list that an "
        "earlier collector already read in the same refresh is not asked again.",
        labels=["collector"],
    )
    for name, collect in collectors.items():
        before = (time.time(), client.sent)
        if kept is not None and name in SLOW and not read_slow and name in kept:
            metrics += kept[name]
            success.add_metric([name], 1)
        else:
            result = attempt(name, partial(collect, client, names), success, failure)
            metrics += result or []
            if kept is not None:
                # Only a good result is kept: a slow collector that failed is read again
                # at the next refresh.
                kept.pop(name, None)
                if result is not None:
                    kept[name] = result
        took.add_metric([name], time.time() - before[0])
        sent.add_metric([name], client.sent - before[1])

    rejected = GaugeMetricFamily(
        "nutscope_credential_rejected",
        "1 when Prism Central rejected the credential (401). nutscope then sends nothing "
        "more until it is restarted with a working credential.",
        value=int(client.rejected),
    )
    last_refresh = GaugeMetricFamily(
        "nutscope_last_refresh_timestamp_seconds",
        "Unix time at which the last refresh ended.",
        value=time.time(),
    )
    duration = GaugeMetricFamily(
        "nutscope_refresh_duration_seconds",
        "Time the last refresh took, in seconds. Requests are paced, so it grows with the "
        "number of requests. It should stay below the interval between two refreshes.",
        value=last_refresh.samples[0].value - started,
    )
    requests = GaugeMetricFamily(
        "nutscope_refresh_requests",
        "Requests sent to Prism Central during the last refresh.",
        value=client.sent - sent_before,
    )
    return [*metrics, success, failure, took, sent, rejected, last_refresh, duration, requests]


def attempt(
    name: str, read: Callable[[], T], success: GaugeMetricFamily, failure: GaugeMetricFamily
) -> T | None:
    try:
        result = read()
    except CredentialRejected as error:
        reason = "credential_rejected"
        log.warning("%s failed: %s", name, error)
    except RequestFailed as error:
        reason = str(error.status) if error.status else "too_many_pages"
        log.warning("%s failed: %s", name, error)
    except (OSError, http.client.HTTPException) as error:
        reason = "network"
        log.warning("%s failed: %s", name, error or type(error).__name__)
    except Exception:
        reason = "unexpected"
        log.exception("%s failed in an unexpected way", name)
    else:
        success.add_metric([name], 1)
        return result
    success.add_metric([name], 0)
    failure.add_metric([name, reason], 1)
    return None


def serve(
    address: str,
    port: int,
    clients: dict[str, Client],
    interval: float,
    collectors: dict[str, dict[str, Collector]] | None = None,
    slow_every: int = 1,
) -> None:
    snapshot = Snapshot()
    start_http_server(port, addr=address, registry=build_registry(snapshot))
    log.info("listening on http://%s:%s/metrics, refresh every %s s", address, port, interval)
    for name, client in clients.items():
        mine = (collectors or {}).get(name, COLLECTORS)
        loop = partial(keep_refreshing, snapshot, name, client, interval, mine, slow_every)
        threading.Thread(target=loop, name=name, daemon=True).start()
    threading.Event().wait()


def keep_refreshing(
    snapshot: Snapshot,
    name: str,
    client: Client,
    interval: float,
    collectors: dict[str, Collector],
    slow_every: int = 1,
) -> None:
    known_names: Names = {}
    kept: dict[str, list[Metric]] = {}
    turn = 0
    while True:
        read_slow = turn % max(slow_every, 1) == 0
        metrics = refresh(client, collectors, known_names, kept, read_slow)
        snapshot.metrics[name] = labelled(metrics, name)
        turn += 1
        time.sleep(interval)
