from collections import Counter
from datetime import datetime

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names
from nutscope.prism import Client

USERS = "/api/iam/v4.0/authn/users"
DIRECTORY_SERVICES = "/api/iam/v4.0/authn/directory-services"
USER_GROUPS = "/api/iam/v4.0/authn/user-groups"
ROLES = "/api/iam/v4.0/authz/roles"
AUTHORIZATION_POLICIES = "/api/iam/v4.0/authz/authorization-policies"

OWN_USER_TYPES = ("LOCAL", "SERVICE_ACCOUNT")


def keys_path(user_ext_id: str) -> str:
    return f"{USERS}/{user_ext_id}/keys"


def collect(client: Client, names: Names) -> list[Metric]:
    users = client.read_list(USERS)
    keys_of: dict[str, list[dict]] = {}
    for user in users:
        if user.get("userType") == "SERVICE_ACCOUNT":
            keys_of[str(user.get("username", ""))] = client.read_list(keys_path(user["extId"]))
    return [*user_metrics(users), *key_metrics(keys_of)]


def user_metrics(users: list[dict]) -> list[Metric]:
    counts = Counter((str(u.get("userType", "")), str(u.get("status", ""))) for u in users)
    count_metric = GaugeMetricFamily(
        "nutscope_iam_users",
        "Number of users of Prism Central of this type (such as LOCAL, SERVICE_ACCOUNT, "
        "LDAP, SAML) and status. Source: iam users, userType and status.",
        labels=["user_type", "status"],
    )
    for key in sorted(counts):
        count_metric.add_metric(key, counts[key])

    login_metric = GaugeMetricFamily(
        "nutscope_iam_user_last_login_timestamp_seconds",
        "Unix time of the last login of a local user or a service account. Users from a "
        "directory or an identity provider are left out. Source: iam users, lastLoginTime.",
        labels=["username", "user_type"],
    )
    for user in users:
        if user.get("userType") in OWN_USER_TYPES and "lastLoginTime" in user:
            when = datetime.fromisoformat(user["lastLoginTime"])
            login_metric.add_metric(
                [str(user.get("username", "")), user["userType"]], when.timestamp()
            )
    return [count_metric, login_metric]


def key_metrics(keys_of: dict[str, list[dict]]) -> list[Metric]:
    labels = ["username", "key_name", "key_type"]
    valid_metric = GaugeMetricFamily(
        "nutscope_iam_key_valid",
        "1 when the status of this key of a service account is VALID, else 0, for "
        "example when it is EXPIRED or REVOKED. key_type is API_KEY or OBJECT_KEY. "
        "Source: iam user keys, name, keyType and status.",
        labels=labels,
    )
    expiry_metric = GaugeMetricFamily(
        "nutscope_iam_key_expiry_timestamp_seconds",
        "Unix time at which this key of a service account expires. Source: iam user "
        "keys, expiryTime.",
        labels=labels,
    )
    for username in sorted(keys_of):
        for key in keys_of[username]:
            key_labels = [username, str(key.get("name", "")), str(key.get("keyType", ""))]
            if "status" in key:
                valid_metric.add_metric(key_labels, int(key["status"] == "VALID"))
            if "expiryTime" in key:
                expiry = datetime.fromisoformat(key["expiryTime"])
                expiry_metric.add_metric(key_labels, expiry.timestamp())
    return [valid_metric, expiry_metric]


def collect_directory_services(client: Client, names: Names) -> list[Metric]:
    return directory_service_metrics(client.read_list(DIRECTORY_SERVICES))


def directory_service_metrics(directories: list[dict]) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_iam_directory_service_info",
        "Always 1. A directory that Prism Central reads its users and groups from. "
        "directory_type is ACTIVE_DIRECTORY or OPEN_LDAP. group_search_type is "
        "NON_RECURSIVE or RECURSIVE: whether groups inside groups are followed. Source: "
        "iam directory-services, name, directoryType, domainName and groupSearchType.",
        labels=["name", "directory_type", "domain", "group_search_type"],
    )
    for directory in directories:
        fields = ("name", "directoryType", "domainName", "groupSearchType")
        metric.add_metric([str(directory.get(field, "")) for field in fields], 1)
    return [metric]


def collect_user_groups(client: Client, names: Names) -> list[Metric]:
    return user_group_metrics(client.read_list(USER_GROUPS))


def user_group_metrics(groups: list[dict]) -> list[Metric]:
    counts = Counter(str(group.get("groupType", "")) for group in groups)
    metric = GaugeMetricFamily(
        "nutscope_iam_user_groups",
        "Number of user groups known to Prism Central of this type: LDAP for a group of "
        "a directory, SAML for a group of an identity provider. Source: iam user-groups, "
        "groupType.",
        labels=["group_type"],
    )
    for group_type in sorted(counts):
        metric.add_metric([group_type], counts[group_type])
    return [metric]


def collect_roles(client: Client, names: Names) -> list[Metric]:
    return role_metrics(client.read_list(ROLES))


def role_metrics(roles: list[dict]) -> list[Metric]:
    counts = Counter(true_or_false(role.get("isSystemDefined")) for role in roles)
    metric = GaugeMetricFamily(
        "nutscope_iam_roles",
        "Number of roles. system_defined is true for the roles Prism Central comes "
        "with and false for the others. Source: iam roles, isSystemDefined.",
        labels=["system_defined"],
    )
    for system_defined in sorted(counts):
        metric.add_metric([system_defined], counts[system_defined])
    return [metric]


def collect_authorization_policies(client: Client, names: Names) -> list[Metric]:
    return authorization_policy_metrics(client.read_list(AUTHORIZATION_POLICIES))


def authorization_policy_metrics(policies: list[dict]) -> list[Metric]:
    counts = Counter(true_or_false(policy.get("isSystemDefined")) for policy in policies)
    count_metric = GaugeMetricFamily(
        "nutscope_iam_authorization_policies",
        "Number of authorization policies. system_defined is true for the policies "
        "Prism Central comes with and false for the others. "
        "Source: iam authorization-policies, isSystemDefined.",
        labels=["system_defined"],
    )
    for system_defined in sorted(counts):
        count_metric.add_metric([system_defined], counts[system_defined])

    labels = ["policy", "system_defined"]
    users_metric = GaugeMetricFamily(
        "nutscope_iam_authorization_policy_assigned_users",
        "Number of users this authorization policy is assigned to. Source: iam "
        "authorization-policies, displayName, isSystemDefined and assignedUsersCount.",
        labels=labels,
    )
    groups_metric = GaugeMetricFamily(
        "nutscope_iam_authorization_policy_assigned_user_groups",
        "Number of user groups this authorization policy is assigned to. Source: iam "
        "authorization-policies, displayName, isSystemDefined and assignedUserGroupsCount.",
        labels=labels,
    )
    used = Counter(str(policy.get("displayName", "")) for policy in policies)
    for policy in policies:
        name = str(policy.get("displayName", ""))
        if used[name] > 1:
            name = f"{name} {policy.get('extId', '')}"
        policy_labels = [name, true_or_false(policy.get("isSystemDefined"))]
        if policy.get("assignedUsersCount") is not None:
            users_metric.add_metric(policy_labels, policy["assignedUsersCount"])
        if policy.get("assignedUserGroupsCount") is not None:
            groups_metric.add_metric(policy_labels, policy["assignedUserGroupsCount"])
    return [count_metric, users_metric, groups_metric]


def true_or_false(value: bool | None) -> str:
    if value is None:
        return ""
    return "true" if value else "false"
