import re
from pathlib import Path

import pytest

from helpers import IAM, KEYS, NAMES, FakePrismCentral, exposition
from nutscope.iam import (
    authorization_policy_metrics,
    collect,
    collect_authorization_policies,
    collect_directory_services,
    collect_roles,
    collect_user_groups,
    directory_service_metrics,
    role_metrics,
)
from nutscope.prism import RequestFailed

REPO = Path(__file__).resolve().parent.parent
AUTHN = "/api/iam/v4.0/authn"
AUTHZ = "/api/iam/v4.0/authz"
ACCESS = {
    f"{AUTHN}/directory-services": "iam_directory_services.json",
    f"{AUTHN}/user-groups": "iam_user_groups.json",
    f"{AUTHZ}/roles": "iam_roles.json",
    f"{AUTHZ}/authorization-policies": "iam_authorization_policies.json",
}
ACCESS_COLLECTORS = (
    collect_directory_services,
    collect_user_groups,
    collect_roles,
    collect_authorization_policies,
)


def scrape(server: FakePrismCentral) -> str:
    metrics = collect(server.client(), NAMES)
    return exposition(metrics)


def test_users_are_counted_per_type_and_status():
    output = scrape(FakePrismCentral(IAM))

    assert 'nutscope_iam_users{status="ACTIVE",user_type="LOCAL"} 1.0' in output
    assert 'nutscope_iam_users{status="ACTIVE",user_type="LDAP"} 1.0' in output


def test_the_last_login_is_published_for_local_users_and_service_accounts_only():
    output = scrape(FakePrismCentral(IAM))

    assert (
        'nutscope_iam_user_last_login_timestamp_seconds{user_type="LOCAL",username="admin"}'
        " 1.769826579e+09" in output
    )
    assert 'username="svc-example"' in output
    assert "someone@example.com" not in output


def test_keys_are_read_for_service_accounts_only():
    server = FakePrismCentral(IAM)

    scrape(server)

    assert [path.split("?")[0] for path in server.asked].count(KEYS) == 1
    assert len(server.asked) == 2


def test_each_key_says_whether_it_is_valid_and_when_it_expires():
    output = scrape(FakePrismCentral(IAM))
    monitoring = '{key_name="monitoring",key_type="API_KEY",username="svc-example"}'
    old = '{key_name="old",key_type="API_KEY",username="svc-example"}'

    assert f"nutscope_iam_key_valid{monitoring} 1.0" in output
    assert f"nutscope_iam_key_valid{old} 0.0" in output
    assert f"nutscope_iam_key_expiry_timestamp_seconds{monitoring} 1.7723232e+09" in output


def scrape_one(collect_one, answers: dict[str, str | int] = ACCESS) -> str:
    return exposition(collect_one(FakePrismCentral(answers).client(), NAMES))


def test_a_directory_service_is_a_series_with_its_type_domain_and_group_search():
    output = scrape_one(collect_directory_services)

    assert (
        'nutscope_iam_directory_service_info{directory_type="ACTIVE_DIRECTORY",'
        'domain="example.com",group_search_type="NON_RECURSIVE",name="directory-a"} 1.0' in output
    )


def test_neither_the_account_nor_the_address_of_a_directory_is_published():
    directory = {
        "name": "directory-a",
        "url": "ldaps://dc.example.com:636",
        "serviceAccount": {"username": "reader", "password": "not-a-real-one"},
    }

    output = exposition(directory_service_metrics([directory]))

    assert 'name="directory-a"' in output
    assert "ldaps" not in output
    assert "reader" not in output
    assert "not-a-real-one" not in output
    assert "serviceAccount" not in (REPO / "tests/fixtures/iam_directory_services.json").read_text()


def test_user_groups_are_counted_per_type():
    output = scrape_one(collect_user_groups)

    assert 'nutscope_iam_user_groups{group_type="LDAP"} 2.0' in output
    assert "group-a" not in output


def test_roles_are_counted_apart_when_prism_central_came_with_them():
    output = scrape_one(collect_roles)

    assert 'nutscope_iam_roles{system_defined="true"} 2.0' in output
    assert 'nutscope_iam_roles{system_defined="false"} 1.0' in output


def test_authorization_policies_are_counted_and_each_says_how_many_it_is_assigned_to():
    output = scrape_one(collect_authorization_policies)
    name = "nutscope_iam_authorization_policy_assigned"

    assert 'nutscope_iam_authorization_policies{system_defined="true"} 2.0' in output
    assert 'nutscope_iam_authorization_policies{system_defined="false"} 1.0' in output
    assert f'{name}_users{{policy="Policy A",system_defined="true"}} 3.0' in output
    assert f'{name}_user_groups{{policy="Policy A",system_defined="true"}} 1.0' in output
    assert f'{name}_users{{policy="Policy C",system_defined="false"}} 1.0' in output
    assert f'{name}_user_groups{{policy="Policy C",system_defined="false"}} 2.0' in output


def test_a_policy_assigned_to_nobody_says_0_and_a_missing_count_gives_no_series():
    output = scrape_one(collect_authorization_policies)

    assert (
        'nutscope_iam_authorization_policy_assigned_users{policy="Policy B",system_defined="true"}'
        " 0.0" in output
    )

    count, users, groups = authorization_policy_metrics([{"displayName": "Policy A"}])

    assert [sample.labels for sample in count.samples] == [{"system_defined": ""}]
    assert users.samples == []
    assert groups.samples == []


def test_two_policies_with_the_same_name_are_told_apart_by_their_identifier():
    policies = [
        {"extId": "00000000-0000-4000-8000-000000000131", "displayName": "Policy A"},
        {"extId": "00000000-0000-4000-8000-000000000132", "displayName": "Policy A"},
    ]
    for policy in policies:
        policy["assignedUsersCount"] = 1

    output = exposition(authorization_policy_metrics(policies))

    assert 'policy="Policy A 00000000-0000-4000-8000-000000000131"' in output
    assert 'policy="Policy A 00000000-0000-4000-8000-000000000132"' in output


def test_a_role_without_the_field_is_counted_with_an_empty_label():
    (metric,) = role_metrics([{"displayName": "Role A"}])

    assert [(sample.labels, sample.value) for sample in metric.samples] == [
        ({"system_defined": ""}, 1)
    ]


@pytest.mark.parametrize("collect_one", ACCESS_COLLECTORS)
def test_each_list_costs_one_request(collect_one):
    server = FakePrismCentral(ACCESS)

    collect_one(server.client(), NAMES)

    assert len(server.asked) == 1


def test_a_refused_list_fails_its_collector():
    with pytest.raises(RequestFailed):
        scrape_one(collect_roles, ACCESS | {f"{AUTHZ}/roles": 403})


def exposed_metrics() -> set[str]:
    output = scrape(FakePrismCentral(IAM))
    for collect_one in ACCESS_COLLECTORS:
        output += scrape_one(collect_one)
    return set(re.findall(r"^(nutscope_iam_\w+)", output, re.M))


def test_the_dashboard_uses_only_metrics_that_are_exposed():
    used = set(re.findall(r"nutscope_\w+", (REPO / "dashboards/iam.json").read_text()))

    assert used
    assert used <= exposed_metrics() | {
        "nutscope_last_refresh_timestamp_seconds",
        "nutscope_collector_success",
    }


def test_every_metric_is_on_a_panel_of_the_dashboard():
    dashboard = (REPO / "dashboards/iam.json").read_text()

    assert exposed_metrics() <= set(re.findall(r"nutscope_iam_\w+", dashboard))


def test_no_metric_has_a_cluster_label_and_the_dashboard_has_no_cluster_variable():
    output = "".join(scrape_one(collect_one) for collect_one in ACCESS_COLLECTORS)

    assert "cluster=" not in output
    assert "$cluster" not in (REPO / "dashboards/iam.json").read_text()
