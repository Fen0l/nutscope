import re
from datetime import UTC, datetime
from pathlib import Path

from helpers import LIFECYCLE, NAMES, FakePrismCentral, exposition
from nutscope.lifecycle import (
    best_update,
    bundle_metrics,
    collect_bundles,
    collect_config,
    collect_entities,
    collect_histories,
    collect_status,
    collect_summaries,
    config_metrics,
    entity_metrics,
    history_metrics,
    status_metrics,
    summary_metrics,
)

CLUSTER_A = "00000000-0000-4000-8000-00000000000a"
CLUSTER_B = "00000000-0000-4000-8000-00000000000b"
REPO = Path(__file__).resolve().parent.parent
CONFIG = "/api/lifecycle/v4.2/resources/config"
HISTORIES = "/api/lifecycle/v4.2/resources/lcm-histories"
STATUS = "/api/lifecycle/v4.2/resources/status"
BUNDLES = "/api/lifecycle/v4.2/resources/bundles"
ANSWERS = LIFECYCLE | {
    CONFIG: "lifecycle_config.json",
    HISTORIES: "lifecycle_histories.json",
    STATUS: "lifecycle_status.json",
    BUNDLES: "lifecycle_bundles.json",
}
NOW = datetime(2026, 1, 31, 10, 30, 15, tzinfo=UTC)
OPERATIONS = "nutscope_lifecycle_operations_last_7d"


def test_entities_are_counted_per_group():
    output = exposition(collect_entities(FakePrismCentral(LIFECYCLE).client(), NAMES))

    ahv_11_0 = (
        f'{{cluster="cluster-a",cluster_ext_id="{CLUSTER_A}",entity_class="Hypervisor",'
        'entity_model="AHV",entity_type="SOFTWARE",entity_version="11.0"}'
    )
    disks = (
        f'{{cluster="cluster-a",cluster_ext_id="{CLUSTER_A}",entity_class="SATA Drives",'
        'entity_model="Example Disk 4TB",entity_type="FIRMWARE",entity_version="FW01"}'
    )
    assert f"nutscope_lcm_entities{ahv_11_0} 2.0" in output
    assert f"nutscope_lcm_entities{disks} 2.0" in output


def test_entities_with_an_update_carry_the_version_they_can_go_to():
    output = exposition(collect_entities(FakePrismCentral(LIFECYCLE).client(), NAMES))

    assert (
        'nutscope_lcm_entities_with_update{available_status="AVAILABLE",'
        f'available_version="11.2",cluster="cluster-a",cluster_ext_id="{CLUSTER_A}",'
        'entity_class="Hypervisor",entity_model="AHV",entity_type="SOFTWARE",'
        'entity_version="11.0"} 2.0' in output
    )
    assert "nutscope_lcm_entities_with_update{" in output
    assert "Example Disk 4TB" not in output.split("# HELP nutscope_lcm_entities_with_update")[1]


def test_the_update_shown_is_the_one_prism_central_ranks_highest():
    entity = {
        "availableVersions": [
            {"version": "7.6", "order": 20},
            {"version": "7.5.1", "order": 21, "status": "RECOMMENDED"},
        ]
    }

    assert best_update(entity) == {"version": "7.5.1", "order": 21, "status": "RECOMMENDED"}


def test_an_update_that_prism_central_disabled_does_not_count():
    disabled = {"version": "3", "order": 9, "isEnabled": False}

    assert best_update({"availableVersions": [{"version": "2"}, disabled]}) == {"version": "2"}
    assert best_update({"availableVersions": [disabled]}) is None
    assert best_update({"availableVersions": []}) is None
    assert best_update({}) is None


def test_a_cluster_without_a_known_name_is_shown_by_its_identifier():
    output = exposition(collect_summaries(FakePrismCentral(LIFECYCLE).client(), {}))

    assert f'cluster="{CLUSTER_A}",cluster_ext_id="{CLUSTER_A}"' in output


def test_the_update_source_is_reported_per_cluster():
    output = exposition(collect_summaries(FakePrismCentral(LIFECYCLE).client(), NAMES))

    assert (
        f'nutscope_lcm_url_accessible{{cluster="cluster-a",cluster_ext_id="{CLUSTER_A}",'
        'cluster_type="AOS"} 1.0' in output
    )
    assert (
        f'nutscope_lcm_url_accessible{{cluster="prism-central",cluster_ext_id="{CLUSTER_B}",'
        'cluster_type="PRISM_CENTRAL"} 0.0' in output
    )


def test_a_summary_without_the_field_gives_no_series():
    assert summary_metrics([{"clusterExtId": CLUSTER_A}], NAMES)[0].samples == []


def test_the_state_of_the_last_inventory_and_upgrade_is_reported_per_cluster():
    output = exposition(collect_summaries(FakePrismCentral(LIFECYCLE).client(), NAMES))
    a = f'{{cluster="cluster-a",cluster_ext_id="{CLUSTER_A}",cluster_type="AOS"}}'
    b = f'{{cluster="prism-central",cluster_ext_id="{CLUSTER_B}",cluster_type="PRISM_CENTRAL"}}'

    assert f"nutscope_lcm_upgrades_available{a} 1.0" in output
    assert f"nutscope_lcm_upgrades_available{b} 0.0" in output
    assert f"nutscope_lcm_last_inventory_successful{b} 0.0" in output
    assert f"nutscope_lcm_last_upgrade_successful{a} 1.0" in output
    assert f"nutscope_lcm_last_inventory_timestamp_seconds{a} 1.769826579e+09" in output
    assert f"nutscope_lcm_last_upgrade_successful{b}" not in output
    assert f"nutscope_lcm_last_upgrade_timestamp_seconds{b}" not in output


def test_the_framework_versions_and_the_update_source_are_labels_of_an_info_metric():
    output = exposition(collect_summaries(FakePrismCentral(LIFECYCLE).client(), NAMES))

    assert (
        f'nutscope_lcm_framework_info{{available_version="3.4",cluster="cluster-a",'
        f'cluster_ext_id="{CLUSTER_A}",cluster_type="AOS",connectivity_type="CONNECTED_SITE",'
        'current_version="3.4"} 1.0' in output
    )


def test_a_metric_from_a_field_outside_the_specification_says_so():
    output = exposition(collect_summaries(FakePrismCentral(LIFECYCLE).client(), NAMES))

    assert "hasAvailableUpgrades. Not in the published specification." in output
    assert "isUrlAccessible.\n" in output


def test_every_version_offered_is_a_series_with_its_rank():
    entity = {
        "clusterExtId": CLUSTER_A,
        "entityModel": "AOS",
        "entityVersion": "7.5",
        "availableVersions": [
            {"version": "7.6", "order": 20, "status": "AVAILABLE"},
            {"version": "7.5.1", "order": 21, "status": "RECOMMENDED"},
            {"version": "7.7", "order": 22, "isEnabled": False},
        ],
    }

    ranks = entity_metrics([entity, entity], NAMES)[2]

    offered = {
        (s.labels["available_version"], s.labels["available_status"]): s.value
        for s in ranks.samples
    }
    assert offered == {("7.6", "AVAILABLE"): 20, ("7.5.1", "RECOMMENDED"): 21}


def test_the_lcm_version_of_prism_central_is_its_display_version():
    output = exposition(collect_config(FakePrismCentral(ANSWERS).client(), NAMES))

    assert (
        'nutscope_lifecycle_lcm_info{connectivity_type="CONNECTED_SITE",version="3.4"} 1.0'
        in output
    )


def test_the_settings_of_lcm_are_1_or_0():
    output = exposition(collect_config(FakePrismCentral(ANSWERS).client(), NAMES))

    assert "nutscope_lifecycle_lcm_auto_inventory_enabled 0.0" in output
    assert "nutscope_lifecycle_lcm_https_enabled 1.0" in output
    assert "nutscope_lifecycle_lcm_module_auto_upgrade_enabled 0.0" in output


def test_the_address_of_the_update_source_is_never_published():
    output = exposition(collect_config(FakePrismCentral(ANSWERS).client(), NAMES))

    assert "example.com" not in output
    assert "cluster" not in output


def test_the_settings_of_lcm_cost_one_request_without_a_cluster():
    server = FakePrismCentral(ANSWERS)

    collect_config(server.client(), NAMES)

    assert server.asked == [CONFIG]


def test_a_setting_that_the_answer_lacks_gives_no_series():
    info, *flags = config_metrics({"displayVersion": "3.4", "isHttpsEnabled": True})

    assert [sample.labels for sample in info.samples] == [
        {"version": "3.4", "connectivity_type": ""}
    ]
    assert [len(flag.samples) for flag in flags] == [0, 1, 0]
    assert all(metric.samples == [] for metric in config_metrics({}))


def scrape_histories() -> str:
    client = FakePrismCentral(ANSWERS).client()
    return exposition(collect_histories(client, NAMES, now=lambda: NOW))


def test_operations_are_counted_per_cluster_type_and_status():
    output = scrape_histories()
    a = f'{OPERATIONS}{{cluster="cluster-a",cluster_ext_id="{CLUSTER_A}",'
    pc = f'{OPERATIONS}{{cluster="prism-central",cluster_ext_id="{CLUSTER_B}",'

    assert f'{a}operation_type="INVENTORY",status="SUCCEEDED"}} 2.0' in output
    assert f'{a}operation_type="UPGRADE",status="FAILED"}} 1.0' in output
    assert f'{a}operation_type="UPGRADE",status="SUCCEEDED"}} 1.0' in output
    assert f'{pc}operation_type="UPLOAD",status="SUCCEEDED"}} 1.0' in output
    unknown = "00000000-0000-4000-8000-0000000000ff"
    assert f'{OPERATIONS}{{cluster="{unknown}",cluster_ext_id="{unknown}",' in output


def test_only_the_operations_of_the_last_7_days_and_three_fields_are_asked_for():
    server = FakePrismCentral(ANSWERS)

    collect_histories(server.client(), NAMES, now=lambda: NOW)

    assert server.asked == [
        f"{HISTORIES}?$page=0&$limit=100"
        "&$filter=startTime%20ge%202026-01-24T10%3A30%3A15Z"
        "&$select=operationType%2CoperationStatus%2CclusterExtId"
    ]


def test_nothing_of_an_operation_but_its_cluster_type_and_status_is_published():
    output = scrape_histories()

    assert "example-software" not in output
    assert "2026-01" not in output
    assert history_metrics([], NAMES)[0].samples == []


def test_the_state_of_the_lcm_of_prism_central_costs_one_request_without_a_cluster():
    server = FakePrismCentral(ANSWERS)

    output = exposition(collect_status(server.client(), NAMES))

    assert server.asked == [STATUS]
    assert "nutscope_lifecycle_lcm_framework_update_needed 0.0" in output
    assert "nutscope_lifecycle_lcm_restricted_mode 0.0" in output
    assert "cluster" not in output


def test_an_lcm_that_runs_nothing_has_no_operation_in_progress():
    output = exposition(collect_status(FakePrismCentral(ANSWERS).client(), NAMES))

    assert "nutscope_lifecycle_lcm_operation_in_progress{" not in output
    none = {"inProgressOperation": {"operationType": "NONE"}}
    assert status_metrics(none)[1].samples == []


def test_the_operation_in_progress_is_a_series_with_its_type():
    running = {
        "frameworkVersion": {"isUpdateNeeded": True},
        "inProgressOperation": {
            "operationId": "00000000-0000-4000-8000-000000000091",
            "operationType": "UPGRADE",
        },
        "isRestrictedMode": True,
    }

    output = exposition(status_metrics(running))

    assert 'nutscope_lifecycle_lcm_operation_in_progress{operation_type="UPGRADE"} 1.0' in output
    assert "nutscope_lifecycle_lcm_framework_update_needed 1.0" in output
    assert "nutscope_lifecycle_lcm_restricted_mode 1.0" in output
    assert "000000000091" not in output


def test_a_state_that_the_answer_lacks_gives_no_series():
    assert all(metric.samples == [] for metric in status_metrics({}))


def test_the_versions_and_the_update_source_of_the_status_are_left_to_the_summaries():
    output = exposition(collect_status(FakePrismCentral(ANSWERS).client(), NAMES))

    assert "3.4.0.12345" not in output
    assert "url_accessible" not in output


def test_bundles_are_counted_and_their_size_added_up_per_cluster_and_type():
    output = exposition(collect_bundles(FakePrismCentral(ANSWERS).client(), NAMES))
    a = f'{{cluster="cluster-a",cluster_ext_id="{CLUSTER_A}",type="SOFTWARE"}}'
    pc = f'{{cluster="prism-central",cluster_ext_id="{CLUSTER_B}",type="SOFTWARE"}}'

    assert f"nutscope_lifecycle_bundles{a} 2.0" in output
    assert f"nutscope_lifecycle_bundles{pc} 2.0" in output
    assert f"nutscope_lifecycle_bundles_size_bytes{a} 9e+09" in output
    assert f"nutscope_lifecycle_bundles_size_bytes{pc} 4e+09" in output
    assert "tar.gz" not in output


def test_a_bundle_without_a_size_is_counted_and_adds_no_size():
    bundles = [
        {"clusterExtId": CLUSTER_A, "type": "FIRMWARE"},
        {"clusterExtId": CLUSTER_B, "type": "SOFTWARE", "sizeBytes": 5},
        {"clusterExtId": CLUSTER_B, "type": "SOFTWARE"},
    ]

    count, size = bundle_metrics(bundles, NAMES)

    assert [sample.value for sample in count.samples] == [1, 2]
    assert [(sample.labels["type"], sample.value) for sample in size.samples] == [("SOFTWARE", 5)]


def everything() -> str:
    client = FakePrismCentral(ANSWERS).client()
    collectors = (collect_entities, collect_summaries, collect_config, collect_bundles)
    output = "".join(exposition(collect(client, NAMES)) for collect in collectors)
    running = {"inProgressOperation": {"operationType": "INVENTORY"}}
    output += exposition(collect_status(client, NAMES)) + exposition(status_metrics(running))
    return output + scrape_histories()


def test_the_dashboard_and_the_alerts_use_only_metrics_that_are_exposed():
    exposed = set(re.findall(r"^(nutscope_\w+)", everything(), re.M))
    used = set()
    for path in ("dashboards/lifecycle.json", "alerts/lifecycle.yaml"):
        used |= set(re.findall(r"nutscope_(?:lcm|lifecycle)_\w+", (REPO / path).read_text()))

    assert used
    assert used <= exposed


def test_every_setting_of_lcm_is_on_a_panel_of_the_dashboard():
    settings = exposition(collect_config(FakePrismCentral(ANSWERS).client(), NAMES))
    exposed = set(re.findall(r"^(nutscope_\w+)", settings, re.M))
    dashboard = (REPO / "dashboards/lifecycle.json").read_text()

    assert len(exposed) == 4
    assert exposed <= set(re.findall(r"nutscope_lifecycle_\w+", dashboard))


def test_the_operations_the_state_and_the_bundles_are_on_a_panel_of_the_dashboard():
    client = FakePrismCentral(ANSWERS).client()
    output = scrape_histories()
    output += exposition(collect_status(client, NAMES))
    output += exposition(collect_bundles(client, NAMES))
    exposed = set(re.findall(r"^# HELP (nutscope_\w+)", output, re.M))
    dashboard = (REPO / "dashboards/lifecycle.json").read_text()

    assert len(exposed) == 6
    assert exposed <= set(re.findall(r"nutscope_lifecycle_\w+", dashboard))
