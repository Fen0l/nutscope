from collections import Counter

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names
from nutscope.prism import Client, RequestFailed

POLICIES = "/api/microseg/v4.2/config/policies"
VPCS = "/api/networking/v4.2/config/vpcs"
FLOATING_IPS = "/api/networking/v4.2/config/floating-ips"
ROUTING_POLICIES = "/api/networking/v4.2/config/routing-policies"
LAYER2_STRETCHES = "/api/networking/v4.2/config/layer2-stretches"
ROUTE_TABLES = "/api/networking/v4.2/config/route-tables"
ADDRESS_GROUPS = "/api/microseg/v4.2/config/address-groups"
ENTITY_GROUPS = "/api/microseg/v4.2/config/entity-groups"
NOT_ENABLED = (403, "MIC-10014")


def collect_security_policies(client: Client, names: Names) -> list[Metric]:
    try:
        policies = client.read_list(POLICIES)
    except RequestFailed as error:
        if (error.status, error.code) != NOT_ENABLED:
            raise
        return [enabled_metric(False)]
    return [enabled_metric(True), *security_policy_metrics(policies)]


def enabled_metric(enabled: bool) -> Metric:
    return GaugeMetricFamily(
        "nutscope_flow_network_security_enabled",
        "1 when Flow Network Security is enabled on Prism Central, 0 when it is not. "
        "Source: microseg policies: 0 when the list answers 403 with the code MIC-10014, "
        "1 when it answers.",
        value=int(enabled),
    )


def security_policy_metrics(policies: list[dict]) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_flow_security_policies",
        "Number of network security policies. type is APPLICATION, ISOLATION or "
        "QUARANTINE as seen. state is ENFORCE when the policy blocks traffic and MONITOR "
        "when it only records what it would block. system_defined is true for the "
        "policies Nutanix ships. Source: microseg policies, type, state, isSystemDefined.",
        labels=["type", "state", "system_defined"],
    )
    counts = Counter(
        (
            str(policy.get("type", "")),
            str(policy.get("state", "")),
            str(bool(policy.get("isSystemDefined"))).lower(),
        )
        for policy in policies
    )
    for labels, count in sorted(counts.items()):
        metric.add_metric(list(labels), count)
    hitlog = GaugeMetricFamily(
        "nutscope_flow_security_policies_with_hitlog",
        "Number of network security policies that log the traffic they match. "
        "Source: microseg policies, isHitlogEnabled.",
        value=sum(1 for policy in policies if policy.get("isHitlogEnabled")),
    )
    return [metric, hitlog]


def vpc_names(vpcs: list[dict]) -> dict[str, str]:
    return {str(vpc.get("extId", "")): str(vpc.get("name") or vpc.get("extId", "")) for vpc in vpcs}


def collect_vpcs(client: Client, names: Names) -> list[Metric]:
    return vpc_metrics(client.read_list(VPCS))


def vpc_metrics(vpcs: list[dict]) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_flow_vpc_info",
        "1 for each virtual private cloud (VPC). type is REGULAR or TRANSIT as seen. "
        "Source: networking vpcs, name and vpcType.",
        labels=["vpc", "type"],
    )
    subnets = GaugeMetricFamily(
        "nutscope_flow_vpc_external_subnets",
        "Number of external subnets the VPC is attached to. With 0 the VPC reaches "
        "nothing outside itself. Source: networking vpcs, number of items of "
        "externalSubnets.",
        labels=["vpc"],
    )
    gateways = GaugeMetricFamily(
        "nutscope_flow_vpc_active_gateways",
        "Number of active gateway nodes of the VPC, added over its external subnets. "
        "Source: networking vpcs, externalSubnets.activeGatewayCount.",
        labels=["vpc"],
    )
    used = Counter(str(vpc.get("name") or vpc.get("extId", "")) for vpc in vpcs)
    for vpc in vpcs:
        name = str(vpc.get("name") or vpc.get("extId", ""))
        if used[name] > 1:
            name = f"{name} {vpc.get('extId', '')}"
        external = vpc.get("externalSubnets") or []
        info.add_metric([name, str(vpc.get("vpcType", ""))], 1)
        subnets.add_metric([name], len(external))
        counts = [subnet.get("activeGatewayCount") for subnet in external]
        if all(count is not None for count in counts):
            gateways.add_metric([name], sum(counts))
    return [info, subnets, gateways]


def collect_floating_ips(client: Client, names: Names) -> list[Metric]:
    return floating_ip_metrics(client.read_list(FLOATING_IPS))


def floating_ip_metrics(floating_ips: list[dict]) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_flow_floating_ips",
        "Number of floating IPs per status. ASSOCIATED_TO_VNIC is in use by a VM, "
        "NOT_ASSOCIATED is reserved and unused, as seen. "
        "Source: networking floating-ips, associationStatus.",
        labels=["status"],
    )
    counts = Counter(str(item.get("associationStatus", "")) for item in floating_ips)
    for status, count in sorted(counts.items()):
        metric.add_metric([status], count)
    return [metric]


def collect_routing_policies(client: Client, names: Names) -> list[Metric]:
    return routing_policy_metrics(client.read_list(ROUTING_POLICIES), client.read_list(VPCS))


def routing_policy_metrics(policies: list[dict], vpcs: list[dict]) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_flow_routing_policies",
        "Number of routing policies of the VPC. A VPC that is not in the list of VPCs is "
        "shown by its identifier. Source: networking routing-policies, vpcExtId, with "
        "the name from networking vpcs.",
        labels=["vpc"],
    )
    known = vpc_names(vpcs)
    counts = Counter(str(policy.get("vpcExtId", "")) for policy in policies)
    for vpc_ext_id, count in sorted(counts.items()):
        metric.add_metric([known.get(vpc_ext_id, vpc_ext_id)], count)
    return [metric]


def collect_layer2_stretches(client: Client, names: Names) -> list[Metric]:
    return layer2_stretch_metrics(client.read_list(LAYER2_STRETCHES))


def layer2_stretch_metrics(stretches: list[dict]) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_flow_layer2_stretch_remote_interfaces",
        "Number of remote interfaces of the layer 2 stretch, a subnet extended to "
        "another site, per state. Only UP was seen. connection_type is VXLAN as seen. "
        "Source: networking layer2-stretches, remoteStretchStatus.status.interfaceState, "
        "with name and connectionType.",
        labels=["stretch", "connection_type", "state"],
    )
    for stretch in stretches:
        name = str(stretch.get("name") or stretch.get("extId", ""))
        states = Counter(
            str((remote.get("status") or {}).get("interfaceState", ""))
            for remote in stretch.get("remoteStretchStatus") or []
        )
        for state, count in sorted(states.items()):
            metric.add_metric([name, str(stretch.get("connectionType", "")), state], count)
    return [metric]


def collect_routes(client: Client, names: Names) -> list[Metric]:
    tables = client.read_list(ROUTE_TABLES)
    routes = [
        route
        for table in tables
        if "extId" in table
        for route in client.read_list(f"{ROUTE_TABLES}/{table['extId']}/routes")
    ]
    return route_metrics(tables, routes, client.read_list(VPCS))


def route_metrics(tables: list[dict], routes: list[dict], vpcs: list[dict]) -> list[Metric]:
    table_count = GaugeMetricFamily(
        "nutscope_flow_route_tables",
        "Number of route tables. Source: networking route-tables, one per entry.",
        value=len(tables),
    )
    metric = GaugeMetricFamily(
        "nutscope_flow_vpc_routes",
        "Number of routes in the route tables of the VPC. type is LOCAL or STATIC as "
        "seen, the specification also lists DYNAMIC. active is true when the route is "
        "active in the forwarding plane. A route that does not say whether it is active "
        "is not counted. A VPC that is not in the list of VPCs is shown by its "
        "identifier. A route that names no VPC has an empty vpc. Source: networking "
        "route-tables/{extId}/routes, vpcReference, "
        "routeType and isActive, with the name from networking vpcs. One request per "
        "route table and per 100 routes, bounded by the list of route tables.",
        labels=["vpc", "type", "active"],
    )
    known = vpc_names(vpcs)
    counts = Counter(
        (
            known.get(str(route.get("vpcReference", "")), str(route.get("vpcReference", ""))),
            str(route.get("routeType", "")),
            str(route["isActive"]).lower(),
        )
        for route in routes
        if isinstance(route.get("isActive"), bool)
    )
    for labels, count in sorted(counts.items()):
        metric.add_metric(list(labels), count)
    return [table_count, metric]


def read_when_enabled(client: Client, path: str) -> list[dict] | None:
    try:
        return client.read_list(path)
    except RequestFailed as error:
        if (error.status, error.code) != NOT_ENABLED:
            raise
        return None


def collect_address_groups(client: Client, names: Names) -> list[Metric]:
    groups = read_when_enabled(client, ADDRESS_GROUPS)
    return [] if groups is None else address_group_metrics(groups)


def address_group_metrics(groups: list[dict]) -> list[Metric]:
    return [
        GaugeMetricFamily(
            "nutscope_flow_address_groups",
            "Number of address groups of Flow Network Security. No series when Flow "
            "Network Security is not enabled. Source: microseg address-groups, one per "
            "entry.",
            value=len(groups),
        ),
        GaugeMetricFamily(
            "nutscope_flow_address_groups_in_policies",
            "Number of address groups that at least one network security policy refers "
            "to. A group that carries no such list counts as in no policy. Source: microseg "
            "address-groups, policyReferences.",
            value=sum(1 for group in groups if group.get("policyReferences")),
        ),
    ]


def collect_entity_groups(client: Client, names: Names) -> list[Metric]:
    groups = read_when_enabled(client, ENTITY_GROUPS)
    return [] if groups is None else entity_group_metrics(groups)


def entity_group_metrics(groups: list[dict]) -> list[Metric]:
    return [
        GaugeMetricFamily(
            "nutscope_flow_entity_groups",
            "Number of entity groups of Flow Network Security. No series when Flow "
            "Network Security is not enabled. Source: microseg entity-groups, one per "
            "entry.",
            value=len(groups),
        ),
        GaugeMetricFamily(
            "nutscope_flow_entity_groups_in_policies",
            "Number of entity groups that at least one network security policy refers "
            "to. A group that carries no such list counts as in no policy. Source: "
            "microseg entity-groups, policyExtIds.",
            value=sum(1 for group in groups if group.get("policyExtIds")),
        ),
    ]
