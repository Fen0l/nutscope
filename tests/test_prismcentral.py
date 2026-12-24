import json
import re
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pytest

from helpers import NAMES, FakePrismCentral, exposition, fixture
from nutscope.prism import Reply, RequestFailed
from nutscope.prismcentral import (
    backup_target_metrics,
    category_metrics,
    collect_backup_targets,
    collect_categories,
    collect_domain_managers,
    collect_products,
    collect_registrations,
    collect_report_configs,
    collect_tasks,
    failed_task_metrics,
    open_task_metrics,
    product_metrics,
    registration_metrics,
    report_config_metrics,
)

REPO = Path(__file__).resolve().parent.parent
DOMAIN_MANAGERS = "/api/prism/v4.2/config/domain-managers"
BACKUP_TARGETS = (
    "/api/prism/v4.2/management/domain-managers/00000000-0000-4000-8000-00000000000b/backup-targets"
)
MANAGEMENT = "/api/prism/v4.2/management/domain-managers/00000000-0000-4000-8000-00000000000b"
PRODUCTS = f"{MANAGEMENT}/products"
REGISTRATIONS = f"{MANAGEMENT}/registrations"
TASKS = "/api/prism/v4.2/config/tasks"
CATEGORIES = "/api/prism/v4.2/config/categories"
REPORT_CONFIGS = "/api/opsmgmt/v4.0/config/report-configs"
PRISMCENTRAL = {
    CATEGORIES: "prismcentral_categories.json",
    REPORT_CONFIGS: "prismcentral_report_configs.json",
    DOMAIN_MANAGERS: "prismcentral_domain_managers.json",
    BACKUP_TARGETS: "prismcentral_backup_targets.json",
    TASKS: "prismcentral_tasks_failed.json",
    PRODUCTS: "prismcentral_products.json",
    REGISTRATIONS: "prismcentral_registrations.json",
}
TASKS_BY_STATUS = {
    "FAILED": "prismcentral_tasks_failed.json",
    "RUNNING": "prismcentral_tasks_running.json",
    "QUEUED": "prismcentral_empty.json",
}
STATUS = "Prism.Config.TaskStatus"

PC = 'prism_central="prism-central"'
FAILED = "nutscope_prismcentral_failed_tasks"
OPEN = "nutscope_prismcentral_tasks"
OLDEST = "nutscope_prismcentral_oldest_task_created_timestamp_seconds"
LAST_SYNC = "nutscope_prismcentral_backup_target_last_sync_timestamp_seconds"
PAUSED = "nutscope_prismcentral_backup_target_paused"
ENABLED = "nutscope_prismcentral_product_enabled"
VCPUS = "nutscope_prismcentral_product_vcpus"
MEMORY = "nutscope_prismcentral_product_memory_bytes"
REGISTERED = "nutscope_prismcentral_registrations"
NOT_SEEN = "Built from the specification, not yet seen in an answer."


class PrismCentral(FakePrismCentral):
    def __call__(self, request: urllib.request.Request) -> Reply:
        path, _, query = request.selector.partition("?")
        if path == TASKS and self.answers[TASKS] == "by status":
            self.asked.append(request.selector)
            status = re.search(r"TaskStatus%27(\w+)%27", query).group(1)
            return Reply(200, {}, fixture(TASKS_BY_STATUS[status]), 0.0)
        return super().__call__(request)


def noon() -> datetime:
    return datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def scrape(answers: dict[str, str | int] | None = None) -> str:
    client = PrismCentral(PRISMCENTRAL | {TASKS: "by status"} | (answers or {})).client()
    return exposition(
        [
            *collect_domain_managers(client, NAMES),
            *collect_backup_targets(client, NAMES),
            *collect_products(client, NAMES),
            *collect_registrations(client, NAMES),
            *collect_tasks(client, NAMES, now=noon),
            *collect_categories(client, NAMES),
            *collect_report_configs(client, NAMES),
        ]
    )


def test_the_version_and_the_size_are_labels_of_one_series():
    assert f'nutscope_prismcentral_info{{{PC},size="LARGE",version="pc.7.5"}} 1.0' in scrape()


def test_the_nodes_the_scale_out_and_the_resources_are_published():
    output = scrape()

    assert f"nutscope_prismcentral_nodes{{{PC}}} 3.0" in output
    assert f"nutscope_prismcentral_scale_out_enabled{{{PC}}} 1.0" in output
    assert f"nutscope_prismcentral_registered_with_hosting_cluster{{{PC}}} 1.0" in output
    assert f"nutscope_prismcentral_vcpus{{{PC}}} 30.0" in output
    assert f"nutscope_prismcentral_memory_bytes{{{PC}}} 1.9327352832e+11" in output
    assert f"nutscope_prismcentral_data_disk_bytes{{{PC}}} 8.05306368e+12" in output


def test_the_domain_manager_is_asked_for_in_one_request():
    server = FakePrismCentral(PRISMCENTRAL)

    collect_domain_managers(server.client(), NAMES)

    assert server.asked == [f"{DOMAIN_MANAGERS}?$page=0&$limit=100"]


def test_a_field_that_the_answer_lacks_gives_no_series():
    client = FakePrismCentral({DOMAIN_MANAGERS: "prismcentral_empty.json"}).client()

    assert all(metric.samples == [] for metric in collect_domain_managers(client, NAMES))


def test_no_identifier_and_no_address_of_prism_central_becomes_a_label():
    output = scrape()

    assert "192.0.2." not in output
    assert "00000000-0000-4000-8000-0000000000b" not in output


def test_a_prism_central_without_backup_target_says_zero():
    output = scrape({BACKUP_TARGETS: "prismcentral_empty.json"})

    assert f"nutscope_prismcentral_backup_targets{{{PC}}} 0.0" in output
    assert f"{LAST_SYNC}{{" not in output
    assert f"{PAUSED}{{" not in output


def test_the_backup_targets_are_counted():
    assert f"nutscope_prismcentral_backup_targets{{{PC}}} 3.0" in scrape()


def test_the_backup_targets_are_asked_for_the_domain_manager_in_two_requests():
    server = FakePrismCentral(PRISMCENTRAL)

    collect_backup_targets(server.client(), NAMES)

    paged = "?$page=0&$limit=100"
    assert server.asked == [DOMAIN_MANAGERS + paged, BACKUP_TARGETS + paged]


def test_a_refused_list_of_backup_targets_fails_only_the_backup_collector():
    server = FakePrismCentral(PRISMCENTRAL | {BACKUP_TARGETS: 403})

    assert collect_domain_managers(server.client(), NAMES)
    with pytest.raises(RequestFailed, match="answered 403"):
        collect_backup_targets(server.client(), NAMES)


def test_a_backup_target_says_when_it_was_last_synchronised_and_whether_it_is_paused():
    output = scrape()
    cluster = f'{{{PC},target="cluster-a",target_type="cluster"}}'
    bucket = f'{{{PC},target="pc-backup-example",target_type="object_store"}}'

    assert f"{LAST_SYNC}{cluster} 1.7680032e+09" in output
    assert f"{LAST_SYNC}{bucket} 1.7679168e+09" in output
    assert f"{PAUSED}{cluster} 0.0" in output
    assert f"{PAUSED}{bucket} 1.0" in output
    assert "upgrade in progress" not in output


def test_a_backup_target_without_these_fields_is_counted_but_gives_no_series():
    assert "00000000-0000-4000-8000-0000000000f9" not in scrape()


def test_a_cluster_target_without_a_name_gets_the_name_from_the_cluster_names():
    cluster = {"config": {"extId": "00000000-0000-4000-8000-00000000000a"}}
    target = {"location": cluster, "isBackupPaused": False}

    output = exposition(backup_target_metrics({"prism-central": [target]}, NAMES))

    assert f'{PAUSED}{{{PC},target="cluster-a",target_type="cluster"}} 0.0' in output


def test_the_metrics_not_seen_in_an_answer_say_so():
    output = scrape()

    for line in output.splitlines():
        if line.startswith("# HELP"):
            assert ("backup_target_" in line) == line.endswith(NOT_SEEN), line


def product(name: str) -> str:
    return f'{{{PC},product="{name}"}}'


def registration(remote: str, remote_type: str, version: str, status: str) -> str:
    return (
        f'{REGISTERED}{{connectivity_status="{status}",{PC},remote="{remote}",'
        f'remote_type="{remote_type}",version="{version}"}}'
    )


def test_an_enabled_product_says_one_and_a_disabled_product_says_zero():
    output = scrape()

    assert f"{ENABLED}{product('FLOW_NETWORK_SECURITY')} 1.0" in output
    assert f"{ENABLED}{product('NUTANIX_DISASTER_RECOVERY')} 1.0" in output
    assert f"{ENABLED}{product('NUTANIX_CLOUD_MANAGER')} 0.0" in output


def test_a_product_in_another_state_gives_no_series():
    assert "FLOW_VIRTUAL_NETWORKING" not in scrape()


def test_a_product_without_a_name_gives_no_series():
    output = scrape()

    assert 'product=""' not in output
    assert len(re.findall(rf"^{ENABLED}{{", output, re.M)) == 3


def test_the_resources_of_a_product_are_published_as_given():
    output = scrape()

    assert f"{VCPUS}{product('FLOW_NETWORK_SECURITY')} 2.0" in output
    assert f"{MEMORY}{product('FLOW_NETWORK_SECURITY')} 4.294967296e+09" in output
    assert f"{VCPUS}{product('NUTANIX_CLOUD_MANAGER')} 0.0" in output
    assert f"{MEMORY}{product('NUTANIX_CLOUD_MANAGER')} 0.0" in output


def test_a_product_without_resources_gives_no_resource_series():
    output = scrape()

    assert f"{VCPUS}{product('NUTANIX_DISASTER_RECOVERY')}" not in output
    assert f"{MEMORY}{product('NUTANIX_DISASTER_RECOVERY')}" not in output


def named(state: str, cpu_count: int = 2) -> dict:
    return {
        "name": "SELF_SERVICE",
        "enablementState": state,
        "resourceSpec": {"cpuCount": cpu_count, "memorySizeBytes": 1024},
    }


@pytest.mark.parametrize("states", [("ENABLED", "DISABLED"), ("DISABLED", "ENABLED")])
def test_a_name_given_twice_is_enabled_when_one_item_is_whatever_the_order(states):
    items = [named(state) for state in states]

    output = exposition(product_metrics({"prism-central": items}))

    assert f"{ENABLED}{product('SELF_SERVICE')} 1.0" in output
    assert len(re.findall(rf"^{ENABLED}{{", output, re.M)) == 1


def test_a_name_given_twice_and_disabled_twice_says_zero():
    output = exposition(product_metrics({"prism-central": [named("DISABLED")] * 2}))

    assert f"{ENABLED}{product('SELF_SERVICE')} 0.0" in output


def test_items_of_one_name_that_agree_on_the_resources_give_them_once():
    output = exposition(product_metrics({"prism-central": [named("ENABLED")] * 2}))

    assert f"{VCPUS}{product('SELF_SERVICE')} 2.0" in output
    assert f"{MEMORY}{product('SELF_SERVICE')} 1024.0" in output


def test_items_of_one_name_that_differ_on_a_resource_give_no_series_for_it():
    items = [named("ENABLED", cpu_count=2), named("ENABLED", cpu_count=4)]

    output = exposition(product_metrics({"prism-central": items}))

    assert f"{VCPUS}{{" not in output
    assert f"{MEMORY}{product('SELF_SERVICE')} 1024.0" in output


def test_a_product_in_another_state_still_gives_its_resources():
    output = exposition(product_metrics({"prism-central": [named("$UNKNOWN")]}))

    assert f"{ENABLED}{{" not in output
    assert f"{VCPUS}{product('SELF_SERVICE')} 2.0" in output
    assert f"{MEMORY}{product('SELF_SERVICE')} 1024.0" in output


def test_a_domain_manager_without_identifier_is_not_asked_for_products_or_registrations():
    server = FakePrismCentral(PRISMCENTRAL | {DOMAIN_MANAGERS: "prismcentral_no_identifier.json"})
    client = server.client()

    metrics = [*collect_products(client, NAMES), *collect_registrations(client, NAMES)]

    assert server.asked == [f"{DOMAIN_MANAGERS}?$page=0&$limit=100"]
    assert all(metric.samples == [] for metric in metrics)


def test_the_products_are_asked_for_the_domain_manager_in_two_requests():
    server = FakePrismCentral(PRISMCENTRAL)

    collect_products(server.client(), NAMES)

    paged = "?$page=0&$limit=100"
    assert server.asked == [DOMAIN_MANAGERS + paged, PRODUCTS + paged]


def test_no_product_gives_no_series():
    client = FakePrismCentral(PRISMCENTRAL | {PRODUCTS: "prismcentral_empty.json"}).client()

    assert all(metric.samples == [] for metric in collect_products(client, NAMES))


def test_a_refused_list_of_products_fails_only_the_product_collector():
    server = FakePrismCentral(PRISMCENTRAL | {PRODUCTS: 403})

    assert f"{REGISTERED}{{" in exposition(collect_registrations(server.client(), NAMES))
    with pytest.raises(RequestFailed, match="answered 403"):
        collect_products(server.client(), NAMES)


def test_a_registration_carries_its_name_type_version_and_status():
    output = scrape()

    assert f"{registration('cluster-b', 'AOS', '7.3.1', 'DISCONNECTED')} 1.0" in output
    assert f"{registration('prism-central-2', 'DOMAIN_MANAGER', 'pc.7.5', 'PENDING')} 1.0" in output


def test_a_registration_without_a_name_gets_the_name_from_the_cluster_names():
    assert f"{registration('cluster-a', 'AOS', '7.5', 'CONNECTED')} 2.0" in scrape()


def test_a_registration_without_name_and_status_has_empty_labels_and_never_its_identifier():
    output = scrape()

    assert f"{registration('', 'AOS', '7.5', '')} 1.0" in output
    assert "00000000-0000-4000-8000-0000000000fa" not in output


def test_a_status_the_specification_does_not_list_is_published_as_given():
    unlisted = {"connectivityStatus": "SOMETHING_ELSE", "remoteClusterDetails": {"name": "x"}}

    output = exposition(registration_metrics({"prism-central": [unlisted]}, NAMES))

    assert f"{registration('x', '', '', 'SOMETHING_ELSE')} 1.0" in output


def test_no_address_of_a_registered_cluster_becomes_a_label():
    client = FakePrismCentral(PRISMCENTRAL).client()

    output = exposition(collect_registrations(client, NAMES))

    assert "192.0.2." not in output
    assert "example.com" not in output


def test_the_registrations_are_asked_for_the_domain_manager_in_two_requests():
    server = FakePrismCentral(PRISMCENTRAL)

    collect_registrations(server.client(), NAMES)

    paged = "?$page=0&$limit=100"
    assert server.asked == [DOMAIN_MANAGERS + paged, REGISTRATIONS + paged]


def test_products_and_registrations_share_the_list_of_domain_managers():
    server = FakePrismCentral(PRISMCENTRAL)
    client = server.client()

    collect_products(client, NAMES)
    collect_registrations(client, NAMES)

    assert len(server.asked) == 3


def test_no_registration_gives_no_series():
    client = FakePrismCentral(PRISMCENTRAL | {REGISTRATIONS: "prismcentral_empty.json"}).client()

    assert all(metric.samples == [] for metric in collect_registrations(client, NAMES))


def test_a_refused_list_of_registrations_fails_only_the_registration_collector():
    server = FakePrismCentral(PRISMCENTRAL | {REGISTRATIONS: 403})

    assert f"{ENABLED}{{" in exposition(collect_products(server.client(), NAMES))
    with pytest.raises(RequestFailed, match="answered 403"):
        collect_registrations(server.client(), NAMES)


def test_failed_tasks_are_counted_per_operation():
    output = scrape()

    assert f'{FAILED}{{operation="kVmCreate"}} 2.0' in output
    assert f'{FAILED}{{operation="kExampleParent"}} 1.0' in output


def test_the_task_list_is_never_read_whole():
    server = PrismCentral(PRISMCENTRAL | {TASKS: "by status"})

    collect_tasks(server.client(), NAMES, now=noon)

    assert server.asked == [
        f"{TASKS}?$page=0&$limit=100&$filter=status%20eq%20{STATUS}%27FAILED%27"
        "%20and%20createdTime%20ge%202026-01-14T12%3A00%3A00Z",
        f"{TASKS}?$page=0&$limit=100&$filter=status%20eq%20{STATUS}%27RUNNING%27",
        f"{TASKS}?$page=0&$limit=100&$filter=status%20eq%20{STATUS}%27QUEUED%27",
    ]


def test_the_time_of_the_filter_is_written_in_utc_whatever_the_zone_of_now():
    server = PrismCentral(PRISMCENTRAL | {TASKS: "by status"})

    collect_tasks(
        server.client(), NAMES, now=lambda: datetime.fromisoformat("2026-01-15T14:00:00+02:00")
    )

    assert "createdTime%20ge%202026-01-14T12%3A00%3A00Z" in server.asked[0]


def test_running_and_queued_tasks_are_counted_and_none_is_zero():
    output = scrape()

    assert f'{OPEN}{{status="RUNNING"}} 2.0' in output
    assert f'{OPEN}{{status="QUEUED"}} 0.0' in output


def test_the_oldest_task_of_a_status_is_kept():
    output = scrape()

    assert f'{OLDEST}{{status="RUNNING"}} 1.767312e+09' in output
    assert f'{OLDEST}{{status="QUEUED"}}' not in output


def test_no_failed_task_gives_no_series():
    assert all(metric.samples == [] for metric in failed_task_metrics([]))
    assert open_task_metrics({"RUNNING": []})[1].samples == []


def test_only_the_operation_of_a_task_becomes_a_label():
    output = scrape()

    assert "vm-example-1" not in output
    assert "someone@example.com" not in output
    assert "Create VM" not in output


def test_a_refused_task_list_fails_the_collector():
    client = FakePrismCentral({TASKS: 400}).client()

    with pytest.raises(RequestFailed, match="answered 400"):
        collect_tasks(client, NAMES, now=noon)


CATEGORY_COUNT = "nutscope_prismcentral_categories"
REPORT_COUNT = "nutscope_prismcentral_report_configs"


def test_categories_are_counted_per_type():
    output = scrape()

    assert f'{CATEGORY_COUNT}{{type="USER"}} 3.0' in output
    assert f'{CATEGORY_COUNT}{{type="SYSTEM"}} 2.0' in output
    assert f'{CATEGORY_COUNT}{{type="INTERNAL"}} 1.0' in output


def test_no_key_and_no_value_of_a_category_becomes_a_label():
    output = scrape()

    assert "environment" not in output
    assert "production" not in output
    assert "Example category" not in output


def test_a_category_without_type_is_counted_with_an_empty_type():
    output = exposition(category_metrics([{"key": "k", "value": "v"}]))

    assert f'{CATEGORY_COUNT}{{type=""}} 1.0' in output


def test_report_definitions_are_counted_by_who_defined_them():
    output = scrape()

    assert f'{REPORT_COUNT}{{system_defined="true"}} 2.0' in output
    assert f'{REPORT_COUNT}{{system_defined="false"}} 1.0' in output
    assert "example-cluster-report" not in output


def test_a_report_definition_that_does_not_say_who_defined_it_has_an_empty_label():
    output = exposition(report_config_metrics([{"name": "bare"}]))

    assert f'{REPORT_COUNT}{{system_defined=""}} 1.0' in output


def test_no_category_and_no_report_definition_gives_no_series():
    assert category_metrics([])[0].samples == []
    assert report_config_metrics([])[0].samples == []


def test_categories_and_report_definitions_cost_one_request_each():
    server = FakePrismCentral(PRISMCENTRAL)

    collect_categories(server.client(), NAMES)
    collect_report_configs(server.client(), NAMES)

    paged = "?$page=0&$limit=100"
    assert server.asked == [CATEGORIES + paged, REPORT_CONFIGS + paged]


def test_the_help_text_of_the_counts_names_the_fields():
    output = scrape()

    assert "Source: prism categories, type." in output
    assert "Source: opsmgmt report-configs, isSystemDefined." in output


def test_the_help_text_names_the_fields():
    output = scrape()

    assert "config.buildInfo.version and config.size." in output
    assert "Source: prism domain-managers backup-targets, lastSyncTime." in output
    assert "createdTime in the last 24 hours, operation." in output
    assert "Source: prism domain-managers products, resourceSpec.cpuCount." in output
    assert "remoteClusterDetails.clusterVersion and connectivityStatus." in output


def test_no_metric_has_a_cluster_label_and_the_dashboard_has_no_cluster_variable():
    dashboard = json.loads((REPO / "dashboards/prismcentral.json").read_text())
    iam = json.loads((REPO / "dashboards/iam.json").read_text())

    assert "cluster=" not in scrape()
    assert dashboard["templating"] == iam["templating"]
    assert "$cluster" not in json.dumps(dashboard)


def test_the_dashboard_and_the_rules_use_only_metrics_of_the_collector():
    exposed = set(re.findall(r"^(nutscope_\w+)", scrape(), re.M))
    used = set()
    for name in ("dashboards/prismcentral.json", "alerts/prismcentral.yaml"):
        used |= set(re.findall(r"nutscope_prismcentral_\w+", (REPO / name).read_text()))

    assert used == exposed


def test_the_same_fixture_for_every_task_request_still_gives_every_metric_a_series():
    client = FakePrismCentral(PRISMCENTRAL).client()

    output = exposition(collect_tasks(client, NAMES, now=noon))

    for name in (FAILED, OPEN, OLDEST):
        assert f"{name}{{" in output


def test_the_alert_rules_are_one_group_named_after_the_area():
    rules = (REPO / "alerts/prismcentral.yaml").read_text()

    assert re.findall(r"- name: (\S+)", rules) == ["nutscope-prismcentral"]
    assert "nutscope_prismcentral_backup_targets == 0" in rules
