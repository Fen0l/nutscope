from collections import Counter

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names, cluster_labels
from nutscope.hardware import HOSTS
from nutscope.prism import Client

NETWORKING = "/api/networking/v4.2/config"
SUBNETS = f"{NETWORKING}/subnets"
VIRTUAL_SWITCHES = f"{NETWORKING}/virtual-switches"
UPLINK_BONDS = f"{NETWORKING}/uplink-bonds"
CONTROLLERS = f"{NETWORKING}/controllers"
GATEWAYS = f"{NETWORKING}/gateways"
VPN_CONNECTIONS = f"{NETWORKING}/vpn-connections"
BGP_SESSIONS = f"{NETWORKING}/bgp-sessions"
IPFIX_EXPORTERS = f"{NETWORKING}/ipfix-exporters"

LABELS = ["cluster", "cluster_ext_id"]
SUBNET_LABELS = [*LABELS, "subnet", "type", "network_id"]
VIRTUAL_SWITCH_LABELS = [*LABELS, "virtual_switch", "bond_mode"]
BOND_LABELS = [*LABELS, "host", "bond"]
HEALTH = "controllerHealth"
HEALTH_NOT_LISTED = (
    "The specification describes these entries but does not list controllerHealth as a "
    "field of the network controller. Not in the published specification."
)


def counted(name: str, text: str, labels: list[str], counts: Counter) -> Metric:
    metric = GaugeMetricFamily(name, text, labels=labels)
    for values, count in counts.items():
        metric.add_metric(list(values), count)
    return metric


def collect_subnets(client: Client, names: Names) -> list[Metric]:
    return subnet_metrics(client.read_list(SUBNETS), names)


def subnet_metrics(subnets: list[dict], names: Names) -> list[Metric]:
    subnet_count: Counter = Counter()
    pool_count: Counter = Counter()
    for subnet in subnets:
        key = subnet_key(subnet, names)
        subnet_count[key] += 1
        for ip_config in subnet.get("ipConfig") or []:
            pools = (ip_config.get("ipv4") or {}).get("poolList")
            if pools is not None:
                pool_count[key] += len(pools)
    return [
        counted(
            "nutscope_network_subnets",
            "Number of subnets with this name: 1 unless two subnets share a name. type is "
            "VLAN or OVERLAY. network_id is the VLAN id of a VLAN subnet and the VNI of "
            "an overlay subnet. Source: networking subnets, name, subnetType, networkId "
            "and clusterReference.",
            SUBNET_LABELS,
            subnet_count,
        ),
        counted(
            "nutscope_network_subnet_ip_pools",
            "Number of IPv4 address pools of the subnet. No series for a subnet that the "
            "list gives no pool list for. Source: networking subnets, "
            "ipConfig.ipv4.poolList, one per entry.",
            SUBNET_LABELS,
            pool_count,
        ),
    ]


def subnet_key(subnet: dict, names: Names) -> tuple[str, ...]:
    return (
        *cluster_labels(names, str(subnet.get("clusterReference", ""))),
        str(subnet.get("name", "")),
        str(subnet.get("subnetType", "")),
        str(subnet.get("networkId", "")),
    )


def collect_subnet_usage(client: Client, names: Names) -> list[Metric]:
    managed = [
        subnet
        for subnet in client.read_list(SUBNETS)
        if subnet.get("ipConfig") and "extId" in subnet
    ]
    return subnet_usage_metrics(
        [client.read_one(f"{SUBNETS}/{subnet['extId']}") for subnet in managed], names
    )


def subnet_usage_metrics(subnets: list[dict], names: Names) -> list[Metric]:
    assigned: Counter = Counter()
    free: Counter = Counter()
    pool_size: Counter = Counter()
    pool_free: Counter = Counter()
    for subnet in subnets:
        key = subnet_key(subnet, names)
        usage = subnet.get("ipUsage") or {}
        if "numAssignedIPs" in usage:
            assigned[key] += usage["numAssignedIPs"]
        if "numFreeIPs" in usage:
            free[key] += usage["numFreeIPs"]
        for pool in usage.get("ipPoolUsages") or []:
            if "numTotalIPs" in pool:
                pool_size[key] += pool["numTotalIPs"]
            if "numFreeIPs" in pool:
                pool_free[key] += pool["numFreeIPs"]
    source = "Source: networking subnets/{extId}, ipUsage"
    return [
        counted(
            "nutscope_network_subnet_assigned_ips",
            f"Number of IP addresses of the subnet that are assigned. {source}.numAssignedIPs.",
            SUBNET_LABELS,
            assigned,
        ),
        counted(
            "nutscope_network_subnet_free_ips",
            f"Number of IP addresses of the subnet that are free. {source}.numFreeIPs.",
            SUBNET_LABELS,
            free,
        ),
        counted(
            "nutscope_network_subnet_pool_ips",
            "Number of IP addresses in the address pools of the subnet, added up over "
            f"its pools. No series for a subnet without a pool. {source}"
            ".ipPoolUsages.numTotalIPs.",
            SUBNET_LABELS,
            pool_size,
        ),
        counted(
            "nutscope_network_subnet_pool_free_ips",
            "Number of free IP addresses in the address pools of the subnet, added up "
            f"over its pools. No series for a subnet without a pool. {source}"
            ".ipPoolUsages.numFreeIPs.",
            SUBNET_LABELS,
            pool_free,
        ),
    ]


def collect_virtual_switches(client: Client, names: Names) -> list[Metric]:
    return virtual_switch_metrics(client.read_list(VIRTUAL_SWITCHES), names)


def virtual_switch_metrics(switches: list[dict], names: Names) -> list[Metric]:
    mtu = GaugeMetricFamily(
        "nutscope_network_virtual_switch_mtu",
        "MTU of the virtual switch. The specification gives no unit. bond_mode is "
        "ACTIVE_BACKUP, BALANCE_SLB, BALANCE_TCP or NONE. Source: networking "
        "virtual-switches, mtu, bondMode and clusters.extId.",
        labels=VIRTUAL_SWITCH_LABELS,
    )
    deployment_error = GaugeMetricFamily(
        "nutscope_network_virtual_switch_deployment_error",
        "1 when the configuration of the virtual switch is not deployed on every node, "
        "else 0. Source: networking virtual-switches, hasDeploymentError.",
        labels=VIRTUAL_SWITCH_LABELS,
    )
    update_in_progress = GaugeMetricFamily(
        "nutscope_network_virtual_switch_update_in_progress",
        "1 when an update of the virtual switch is being processed, else 0. Source: "
        "networking virtual-switches, hasUpdateInProgress.",
        labels=VIRTUAL_SWITCH_LABELS,
    )
    seen = set()
    for switch in switches:
        for cluster in switch.get("clusters") or []:
            labels = [
                *cluster_labels(names, str(cluster.get("extId", ""))),
                str(switch.get("name", "")),
                str(switch.get("bondMode", "")),
            ]
            if tuple(labels) in seen:
                continue
            seen.add(tuple(labels))
            if switch.get("mtu") is not None:
                mtu.add_metric(labels, switch["mtu"])
            if switch.get("hasDeploymentError") is not None:
                deployment_error.add_metric(labels, int(switch["hasDeploymentError"]))
            if switch.get("hasUpdateInProgress") is not None:
                update_in_progress.add_metric(labels, int(switch["hasUpdateInProgress"]))
    return [mtu, deployment_error, update_in_progress]


def collect_uplink_bonds(client: Client, names: Names) -> list[Metric]:
    bonds = client.read_list(UPLINK_BONDS)
    host_names = {
        host["extId"]: host["hostName"]
        for host in client.read_list(HOSTS)
        if "extId" in host and host.get("hostName")
    }
    return uplink_bond_metrics(bonds, host_names, names)


def uplink_bond_metrics(
    bonds: list[dict], host_names: dict[str, str], names: Names
) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_network_uplink_bond_info",
        "Always 1. The labels describe one uplink bond, the group of host NICs behind a "
        "virtual switch on one host. type is ACTIVE_BACKUP, BALANCE_SLB or BALANCE_TCP. "
        "lacp_status is NIL when LACP is off, else CONFIGURED or NEGOTIATED. Source: "
        "networking uplink-bonds, name, clusterReference, hostReference, type, lacpStatus "
        "and virtualSwitchInfo.name. virtualSwitchInfo.name is not in the published "
        "specification.",
        labels=[*BOND_LABELS, "virtual_switch", "type", "lacp_status"],
    )
    nics = GaugeMetricFamily(
        "nutscope_network_uplink_bond_nics",
        "Number of host NICs in the uplink bond, a count of items. No series for a bond "
        "that the list gives no NIC list for. Source: networking uplink-bonds, "
        "hostNicReferences, one per entry.",
        labels=BOND_LABELS,
    )
    seen = set()
    for bond in bonds:
        host = str(bond.get("hostReference", ""))
        labels = [
            *cluster_labels(names, str(bond.get("clusterReference", ""))),
            host_names.get(host, host),
            str(bond.get("name", "")),
        ]
        if tuple(labels) in seen:
            continue
        seen.add(tuple(labels))
        described = [
            str((bond.get("virtualSwitchInfo") or {}).get("name", "")),
            str(bond.get("type", "")),
            str(bond.get("lacpStatus", "")),
        ]
        info.add_metric(labels + described, 1)
        if bond.get("hostNicReferences") is not None:
            nics.add_metric(labels, len(bond["hostNicReferences"]))
    return [info, nics]


def collect_controllers(client: Client, names: Names) -> list[Metric]:
    return controller_metrics(client.read_list(CONTROLLERS), names)


def controller_metrics(controllers: list[dict], names: Names) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_network_controller_info",
        "Always 1. The label carries the software version of the network controller. "
        "Source: networking controllers, controllerVersion.",
        labels=["version"],
    )
    up = GaugeMetricFamily(
        "nutscope_network_controller_up",
        "1 when the status of the network controller is UP, else 0. The status is UP, "
        "DEGRADED (unhealthy and operating in a degraded state) or DOWN. Source: "
        "networking controllers, controllerStatus.",
    )
    service_up = GaugeMetricFamily(
        "nutscope_network_controller_service_up",
        "1 when the state of this service of the network controller is UP, else 0. "
        "service is CORE_SERVICE or CONFIGURATION_DATABASE. The state is UP, DEGRADED "
        f"or DOWN. Source: networking controllers, {HEALTH}.sharedServices, service and "
        f"state. {HEALTH_NOT_LISTED}",
        labels=["service"],
    )
    cluster_connected = GaugeMetricFamily(
        "nutscope_network_controller_cluster_connected",
        "1 when the status of the connection of the network controller to the cluster "
        "is UP, else 0. The status is UP, DEGRADED or DOWN. Source: networking "
        f"controllers, {HEALTH}.clusters, clusterExtId and connectionStatus. "
        f"{HEALTH_NOT_LISTED}",
        labels=LABELS,
    )
    node_services_down = GaugeMetricFamily(
        "nutscope_network_controller_node_services_down",
        "Number of networking services on the hosts of the cluster whose state is not "
        "UP, a count of items. A host has one such service, CONTROL_PLANE_AGENT. The "
        "state is UP, DEGRADED or DOWN. No series for a cluster that the answer gives "
        f"no host list for. Source: networking controllers, {HEALTH}.clusters.nodes"
        f".nodeServices, state. {HEALTH_NOT_LISTED}",
        labels=LABELS,
    )
    for controller in controllers[:1]:
        info.add_metric([str(controller.get("controllerVersion", ""))], 1)
        if "controllerStatus" in controller:
            up.add_metric([], int(controller["controllerStatus"] == "UP"))
        health = controller.get("controllerHealth") or {}
        services = set()
        for service in health.get("sharedServices") or []:
            name = str(service.get("service", ""))
            if "state" in service and name not in services:
                services.add(name)
                service_up.add_metric([name], int(service["state"] == "UP"))
        clusters = set()
        for cluster in health.get("clusters") or []:
            labels = cluster_labels(names, str(cluster.get("clusterExtId", "")))
            if tuple(labels) in clusters:
                continue
            clusters.add(tuple(labels))
            if "connectionStatus" in cluster:
                cluster_connected.add_metric(labels, int(cluster["connectionStatus"] == "UP"))
            if cluster.get("nodes") is not None:
                node_services_down.add_metric(labels, services_not_up(cluster["nodes"]))
    return [info, up, service_up, cluster_connected, node_services_down]


def services_not_up(nodes: list[dict]) -> int:
    states = [
        service["state"]
        for node in nodes
        for service in node.get("nodeServices") or []
        if "state" in service
    ]
    return len([state for state in states if state != "UP"])


def list_length(name: str, what: str, endpoint: str, items: list[dict]) -> Metric:
    text = f"Number of {what}. Source: networking {endpoint}, one per entry."
    return GaugeMetricFamily(name, text, value=len(items))


def collect_gateways(client: Client, names: Names) -> list[Metric]:
    gateways = client.read_list(GATEWAYS)
    return [list_length("nutscope_network_gateways", "network gateways", "gateways", gateways)]


def collect_vpn_connections(client: Client, names: Names) -> list[Metric]:
    connections = client.read_list(VPN_CONNECTIONS)
    return [
        list_length(
            "nutscope_network_vpn_connections", "VPN connections", "vpn-connections", connections
        )
    ]


def collect_bgp_sessions(client: Client, names: Names) -> list[Metric]:
    sessions = client.read_list(BGP_SESSIONS)
    return [list_length("nutscope_network_bgp_sessions", "BGP sessions", "bgp-sessions", sessions)]


def collect_ipfix_exporters(client: Client, names: Names) -> list[Metric]:
    exporters = client.read_list(IPFIX_EXPORTERS)
    return [
        list_length(
            "nutscope_network_ipfix_exporters", "IPFIX exporters", "ipfix-exporters", exporters
        )
    ]


def collect_bgp_routes(client: Client, names: Names) -> list[Metric]:
    counts: Counter = Counter()
    for session in client.read_list(BGP_SESSIONS):
        if "extId" not in session:
            continue
        for route in client.read_list(f"{BGP_SESSIONS}/{session['extId']}/bgp-routes"):
            counts[(str(route.get("bgpRouteType", "")),)] += 1
    return [bgp_route_metric(counts)]


def bgp_route_metric(counts: Counter) -> Metric:
    return counted(
        "nutscope_network_bgp_routes",
        "Number of routes of the BGP sessions, added over the sessions. type is "
        "ADVERTISED as seen, the specification also lists RECEIVED and "
        "RECEIVED_AND_IGNORED, a route that was received and is not programmed in the "
        "route table. Source: networking bgp-sessions/{extId}/bgp-routes, bgpRouteType. "
        "One request per BGP session and per 100 routes, bounded by the list of BGP "
        "sessions.",
        ["type"],
        counts,
    )
