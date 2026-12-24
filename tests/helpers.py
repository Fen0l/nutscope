import json
import urllib.request
from pathlib import Path

from prometheus_client import CollectorRegistry, Metric, generate_latest

from nutscope.prism import Client, Reply, api_key

FIXTURES = Path(__file__).parent / "fixtures"
ENTITIES = "/api/lifecycle/v4.2/resources/entities"
SUMMARIES = "/api/lifecycle/v4.2/resources/lcm-summaries"
CLUSTERS = "/api/clustermgmt/v4.2/config/clusters"
LIFECYCLE = {
    CLUSTERS: "clusters.json",
    ENTITIES: "lcm_entities.json",
    SUMMARIES: "lcm_summaries.json",
    "/api/lifecycle/v4.2/resources/config": "lifecycle_config.json",
    "/api/lifecycle/v4.2/resources/status": "lifecycle_status.json",
    "/api/lifecycle/v4.2/resources/lcm-histories": "lifecycle_histories.json",
    "/api/lifecycle/v4.2/resources/bundles": "lifecycle_bundles.json",
}
SECURITY_SUMMARIES = "/api/security/v4.1/report/security-summaries"
STIGS = "/api/security/v4.1/report/stigs"
PASSWORDS = "/api/clustermgmt/v4.2/config/system-user-passwords"
SECURITY = {
    SECURITY_SUMMARIES: "security_summaries.json",
    STIGS: "security_stigs.json",
    PASSWORDS: "system_user_passwords.json",
    f"{CLUSTERS}/00000000-0000-4000-8000-00000000000a/ssl-certificate": "ssl_certificate_a.json",
    f"{CLUSTERS}/00000000-0000-4000-8000-00000000000b/ssl-certificate": "ssl_certificate_b.json",
}
USERS = "/api/iam/v4.0/authn/users"
KEYS = f"{USERS}/00000000-0000-4000-8000-0000000000e2/keys"
IAM = {
    USERS: "iam_users.json",
    KEYS: "iam_keys.json",
    "/api/iam/v4.0/authn/directory-services": "iam_directory_services.json",
    "/api/iam/v4.0/authn/user-groups": "iam_user_groups.json",
    "/api/iam/v4.0/authz/roles": "iam_roles.json",
    "/api/iam/v4.0/authz/authorization-policies": "iam_authorization_policies.json",
}
MONITORING = {
    "/api/monitoring/v4.2/serviceability/alerts": "monitoring_alerts.json",
    "/api/monitoring/v4.2/serviceability/events": "monitoring_events.json",
    "/api/monitoring/v4.2/serviceability/alerts/email-config": "monitoring_email_config.json",
}
DP = "/api/dataprotection/v4.2/config"
POLICIES = "/api/datapolicies/v4.2/config"
DATAPROTECTION = {
    f"{DP}/recovery-points": "dataprotection_recovery_points.json",
    f"{DP}/cluster-capabilities": "dataprotection_cluster_capabilities.json",
    f"{DP}/consistency-groups": "dataprotection_empty.json",
    f"{DP}/recovery-plan-jobs": "dataprotection_empty.json",
    f"{POLICIES}/protection-policies": "dataprotection_protection_policies.json",
    f"{POLICIES}/recovery-plans": "dataprotection_empty.json",
    f"{POLICIES}/entity-sync-policies": "dataprotection_empty.json",
    f"{POLICIES}/storage-policies": "dataprotection_storage_policies.json",
    "/api/vmm/v4.2/ahv/config/vms": "dataprotection_vms.json",
}
LICENSING = {
    "/api/licensing/v4.3/config/licenses": "licensing_licenses_consumption.json",
    "/api/licensing/v4.3/agreements/eula": "licensing_eula.json",
    "/api/licensing/v4.3/config/entitlements": "licensing_entitlements.json",
    "/api/licensing/v4.3/config/compliances": "licensing_compliances.json",
    "/api/licensing/v4.3/config/violations": "licensing_violations.json",
    "/api/licensing/v4.3/config/settings": "licensing_settings.json",
}
CLUSTER_A = "00000000-0000-4000-8000-00000000000a"
HOST_STATS = (
    f"/api/clustermgmt/v4.2/stats/clusters/{CLUSTER_A}/hosts/00000000-0000-4000-8000-0000000000c"
)
CONTAINER_STATS = (
    "/api/clustermgmt/v4.2/stats/storage-containers/00000000-0000-4000-8000-0000000000d"
)
CAPACITY = {
    f"/api/clustermgmt/v4.2/stats/clusters/{CLUSTER_A}": "capacity_cluster_stats_a.json",
    "/api/clustermgmt/v4.2/config/hosts": "capacity_hosts.json",
    f"{HOST_STATS}1": "capacity_host_stats_1.json",
    f"{HOST_STATS}2": "capacity_host_stats_2.json",
    "/api/clustermgmt/v4.2/config/storage-containers": "storage_containers_settings.json",
    f"{CONTAINER_STATS}1": "storage_container_stats_1.json",
    f"{CONTAINER_STATS}2": "storage_container_stats_2.json",
}
VOLUMES = {
    "/api/volumes/v4.2/config/volume-groups": "volumes_volume_groups.json",
    "/api/volumes/v4.2/config/iscsi-clients": "volumes_iscsi_clients.json",
}
HARDWARE = {
    "/api/clustermgmt/v4.2/config/disks": "hardware_disks.json",
    "/api/clustermgmt/v4.2/config/host-nics": "hardware_host_nics.json",
    "/api/clustermgmt/v4.2/ahv/config/pcie-devices": "hardware_pcie_devices.json",
}
SUBNET = "/api/networking/v4.2/config/subnets/00000000-0000-4000-8000-0000000000f"
NETWORK = {
    "/api/networking/v4.2/config/subnets": "network_subnets.json",
    "/api/networking/v4.2/config/virtual-switches": "network_virtual_switches.json",
    "/api/networking/v4.2/config/uplink-bonds": "network_uplink_bonds.json",
    "/api/networking/v4.2/config/controllers": "network_controllers.json",
    "/api/networking/v4.2/config/gateways": "network_empty.json",
    "/api/networking/v4.2/config/vpn-connections": "network_empty.json",
    "/api/networking/v4.2/config/bgp-sessions": "network_empty.json",
    "/api/networking/v4.2/config/ipfix-exporters": "network_ipfix_exporters.json",
    f"{SUBNET}1": "network_subnet_1.json",
    f"{SUBNET}4": "network_subnet_4.json",
    f"{SUBNET}5": "network_subnet_5.json",
}
VMS = {
    "/api/vmm/v4.2/ahv/config/vms": "vms_vms.json",
    "/api/vmm/v4.2/ahv/stats/vms": "vms_stats.json",
    "/api/vmm/v4.2/content/images": "vms_images.json",
    "/api/vmm/v4.2/content/templates": "vms_templates.json",
    "/api/vmm/v4.2/ahv/policies/legacy-vm-anti-affinity-policies": (
        "vms_anti_affinity_policies.json"
    ),
    "/api/vmm/v4.2/images/config/placement-policies": "vms_image_placement_policies.json",
    "/api/vmm/v4.2/ahv/policies/vm-anti-affinity-policies": "vms_vm_anti_affinity_policies.json",
    "/api/vmm/v4.2/ahv/policies/vm-host-affinity-policies": "vms_vm_host_affinity_policies.json",
    "/api/vmm/v4.2/ahv/policies/vm-startup-policies": "vms_vm_startup_policies.json",
    "/api/vmm/v4.2/images/config/rate-limit-policies": "vms_image_rate_limit_policies.json",
}
PRISMCENTRAL = {
    "/api/prism/v4.2/config/domain-managers": "prismcentral_domain_managers.json",
    "/api/prism/v4.2/management/domain-managers/00000000-0000-4000-8000-00000000000b"
    "/backup-targets": "prismcentral_backup_targets.json",
    "/api/prism/v4.2/config/tasks": "prismcentral_tasks_failed.json",
    "/api/prism/v4.2/config/categories": "prismcentral_categories.json",
    "/api/opsmgmt/v4.0/config/report-configs": "prismcentral_report_configs.json",
}
FLOW = {
    "/api/microseg/v4.2/config/policies": "flow_security_policies.json",
    "/api/networking/v4.2/config/vpcs": "flow_vpcs.json",
    "/api/networking/v4.2/config/floating-ips": "flow_floating_ips.json",
    "/api/networking/v4.2/config/routing-policies": "flow_routing_policies.json",
    "/api/networking/v4.2/config/layer2-stretches": "flow_layer2_stretches.json",
    "/api/clustermgmt/v4.2/config/cluster-profiles": "resilience_cluster_profiles.json",
}
FILE_SERVER = "00000000-0000-4000-8000-00000000f001"
FILES = {
    "/api/files/v4.0/config/file-servers": "files_file_servers.json",
    f"/api/files/v4.0/config/file-servers/{FILE_SERVER}/mount-targets": "files_mount_targets.json",
    f"/api/files/v4.0/stats/file-servers/{FILE_SERVER}": "files_server_stats.json",
}


def under(folder: str, answers: dict[str, str]) -> dict[str, str]:
    return {f"{folder}/{name}": answer for name, answer in answers.items()}


REST: dict[str, str] = {}
REST |= under(
    "/api/objects/v4.0/config",
    {
        "object-stores": "objects_object_stores.json",
    },
)
REST |= under(
    "/api/objects/v4.0/stats/object-stores",
    {
        "00000000-0000-4000-8000-0000000b5001": "objects_store_stats_1.json",
        "00000000-0000-4000-8000-0000000b5002": "objects_store_stats_2.json",
    },
)
REST |= under(
    "/api/files/v4.0/config/file-servers/00000000-0000-4000-8000-00000000f001",
    {
        "snapshot-schedules": "files_snapshot_schedules.json",
        "partner-servers": "files_partner_servers.json",
        "dns-records": "files_dns_records.json",
    },
)
REST |= under(
    "/api/clustermgmt/v4.2/config/clusters/00000000-0000-4000-8000-00000000000a",
    {
        "snmp": "clustersettings_snmp.json",
        "rsyslog-servers": "clustersettings_rsyslog_servers.json",
        "rackable-units": "clustersettings_rackable_units.json",
        "cvms": "clustersettings_cvms.json",
    },
)
REST |= under(
    "/api/prism/v4.2/management/domain-managers/00000000-0000-4000-8000-00000000000b",
    {
        "products": "prismcentral_products.json",
        "registrations": "prismcentral_registrations.json",
    },
)
REST |= under(
    "/api/clustermgmt/v4.2/stats/disks",
    {
        "00000000-0000-4000-8000-0000000000d1": "hardware_disk_stats_1.json",
        "00000000-0000-4000-8000-0000000000d2": "hardware_disk_stats_2.json",
        "00000000-0000-4000-8000-0000000000d3": "hardware_disk_stats_3.json",
    },
)
REST |= under(
    "/api/vmm/v4.2/ahv/policies/vm-anti-affinity-policies/00000000-0000-4000-8000-000000000c01",
    {
        "vm-compliance-states": "vms_vm_anti_affinity_states_c01.json",
    },
)
REST |= under(
    "/api/vmm/v4.2/ahv/policies/vm-anti-affinity-policies/00000000-0000-4000-8000-000000000c02",
    {
        "vm-compliance-states": "vms_vm_anti_affinity_states_c02.json",
    },
)
REST |= under(
    "/api/vmm/v4.2/ahv/policies/vm-host-affinity-policies/00000000-0000-4000-8000-000000000d01",
    {
        "vm-compliance-states": "vms_vm_host_affinity_states_d01.json",
    },
)
REST |= under(
    "/api/vmm/v4.2/ahv/policies/vm-startup-policies/00000000-0000-4000-8000-000000000e01",
    {
        "vm-compliance-states": "vms_vm_startup_states_e01.json",
    },
)
REST |= under(
    "/api/licensing/v4.3/config",
    {
        "allowances": "licensing_allowances.json",
    },
)
REST |= under(
    "/api/networking/v4.2/config",
    {
        "route-tables": "flow_route_tables.json",
    },
)
REST |= under(
    "/api/networking/v4.2/config/route-tables/00000000-0000-4000-8000-000000000b01",
    {
        "routes": "flow_routes_1.json",
    },
)
REST |= under(
    "/api/networking/v4.2/config/route-tables/00000000-0000-4000-8000-000000000b02",
    {
        "routes": "flow_routes_2.json",
    },
)
REST |= under(
    "/api/networking/v4.2/config/route-tables/00000000-0000-4000-8000-000000000b03",
    {
        "routes": "flow_routes_3.json",
    },
)
REST |= under(
    "/api/microseg/v4.2/config",
    {
        "address-groups": "flow_address_groups.json",
        "entity-groups": "flow_entity_groups.json",
    },
)
REST |= under(
    "/api/monitoring/v4.2/serviceability/alerts",
    {
        "user-defined-policies": "monitoring_user_defined_policies.json",
    },
)
EVERYTHING = (
    LIFECYCLE
    | SECURITY
    | IAM
    | MONITORING
    | DATAPROTECTION
    | LICENSING
    | CAPACITY
    | VOLUMES
    | HARDWARE
    | NETWORK
    | VMS
    | PRISMCENTRAL
    | FLOW
    | FILES
    | REST
)
NAMES = {
    "00000000-0000-4000-8000-00000000000a": "cluster-a",
    "00000000-0000-4000-8000-00000000000b": "prism-central",
}


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class FakePrismCentral:
    def __init__(self, answers: dict[str, str | int]) -> None:
        self.answers = answers
        self.asked: list[str] = []

    def __call__(self, request: urllib.request.Request) -> Reply:
        self.asked.append(request.selector)
        answer = self.answers[request.selector.split("?")[0]]
        if isinstance(answer, int):
            return Reply(answer, {}, b"{}", 0.0)
        return Reply(200, {}, fixture(answer), 0.0)

    def client(self) -> Client:
        return Client("pc.example.com", api_key("k3y"), send=self, sleep=lambda seconds: None)


def page(items: list[dict], total: int) -> Reply:
    body = {"data": items, "metadata": {"totalAvailableResults": total}}
    return Reply(200, {}, json.dumps(body).encode(), 0.0)


def exposition(metrics: list[Metric]) -> str:
    class Fixed:
        def collect(self):
            return metrics

    registry = CollectorRegistry()
    registry.register(Fixed())
    return generate_latest(registry).decode()
