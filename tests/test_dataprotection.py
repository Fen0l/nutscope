from helpers import NAMES, FakePrismCentral, exposition
from nutscope.dataprotection import (
    capability_metrics,
    collect_capabilities,
    collect_consistency_groups,
    collect_entity_sync_policies,
    collect_protection_policies,
    collect_recovery_plan_jobs,
    collect_recovery_plans,
    collect_recovery_points,
    collect_storage_policies,
    consistency_group_metrics,
    entity_sync_policy_metrics,
    protection_policy_metrics,
    recovery_plan_job_metrics,
    recovery_plan_metrics,
    recovery_point_metrics,
)

DATAPROTECTION = {
    "/api/dataprotection/v4.2/config/recovery-points": "dataprotection_recovery_points.json",
    "/api/dataprotection/v4.2/config/cluster-capabilities": (
        "dataprotection_cluster_capabilities.json"
    ),
    "/api/dataprotection/v4.2/config/consistency-groups": "dataprotection_empty.json",
    "/api/dataprotection/v4.2/config/recovery-plan-jobs": "dataprotection_empty.json",
    "/api/datapolicies/v4.2/config/protection-policies": "dataprotection_protection_policies.json",
    "/api/datapolicies/v4.2/config/recovery-plans": "dataprotection_empty.json",
    "/api/datapolicies/v4.2/config/entity-sync-policies": "dataprotection_empty.json",
    "/api/datapolicies/v4.2/config/storage-policies": "dataprotection_storage_policies.json",
    "/api/vmm/v4.2/ahv/config/vms": "dataprotection_vms.json",
}

CLUSTER_A = 'cluster="cluster-a",cluster_ext_id="00000000-0000-4000-8000-00000000000a"'
UNNAMED = "00000000-0000-4000-8000-00000000000c"
CRASH = f'{{{CLUSTER_A},status="COMPLETE",type="CRASH_CONSISTENT"}}'
APPLICATION = f'{{{CLUSTER_A},status="COMPLETE",type="APPLICATION_CONSISTENT"}}'
HOURLY = '{policy="example-hourly",policy_ext_id="00000000-0000-4000-8000-0000000000f1"}'
REPLICATED = '{policy="example-replicated",policy_ext_id="00000000-0000-4000-8000-0000000000f2"}'


def scrape(collect=collect_recovery_points) -> str:
    metrics = collect(FakePrismCentral(DATAPROTECTION).client(), NAMES)
    return exposition(metrics)


def test_recovery_points_are_counted_per_cluster_type_and_status():
    output = scrape()

    assert f"nutscope_dataprotection_recovery_points{CRASH} 3.0" in output
    assert f"nutscope_dataprotection_recovery_points{APPLICATION} 1.0" in output


def test_there_is_no_series_per_recovery_point():
    output = scrape()

    assert "example-recovery-point" not in output
    assert "00000000-0000-4000-8000-0000000000c1" not in output
    assert "00000000-0000-4000-8000-0000000000d1" not in output


def test_a_cluster_without_a_known_name_is_shown_by_its_identifier():
    labels = f'{{cluster="{UNNAMED}",cluster_ext_id="{UNNAMED}",status="COMPLETE"'

    assert f"nutscope_dataprotection_recovery_points{labels}" in scrape()


def test_the_newest_and_the_oldest_creation_time_of_each_group_are_kept():
    output = scrape()
    name = "nutscope_dataprotection_recovery_point"

    assert f"{name}_newest_timestamp_seconds{CRASH} 1.7698265793692e+09" in output
    assert f"{name}_oldest_timestamp_seconds{CRASH} 1.7680032e+09" in output
    assert f"{name}_newest_timestamp_seconds{APPLICATION} 1.7684352e+09" in output
    assert f"{name}_oldest_timestamp_seconds{APPLICATION} 1.7684352e+09" in output


def test_the_exclusive_usage_is_summed_over_the_recovery_points_that_report_it():
    output = scrape()
    name = "nutscope_dataprotection_recovery_point_exclusive_usage_bytes"

    assert f"{name}{CRASH} 1500.0" in output
    assert f"{name}{APPLICATION} 0.0" in output
    assert f'{name}{{cluster="{UNNAMED}"' not in output


def test_vms_and_volume_groups_with_a_recovery_point_are_counted_once_each():
    output = scrape()

    assert f"nutscope_dataprotection_vms_with_recovery_point{{{CLUSTER_A}}} 3.0" in output
    unlisted = "nutscope_dataprotection_unlisted_vms_with_recovery_point"
    assert f"{unlisted}{{{CLUSTER_A}}} 1.0" in output
    assert f"nutscope_dataprotection_volume_groups_with_recovery_point{{{CLUSTER_A}}} 1.0" in output
    assert f'nutscope_dataprotection_vms_with_recovery_point{{cluster="{UNNAMED}"' not in output


def test_a_recovery_point_without_its_fields_is_still_counted():
    metrics = recovery_point_metrics([{}], NAMES)
    output = exposition(metrics)

    labels = '{cluster="",cluster_ext_id="",status="",type=""}'
    assert f"nutscope_dataprotection_recovery_points{labels} 1.0" in output
    assert all(metric.samples == [] for metric in metrics[1:])


def test_the_recovery_points_cost_one_request_per_page_and_one_per_page_of_vms():
    server = FakePrismCentral(DATAPROTECTION)

    collect_recovery_points(server.client(), NAMES)

    assert len(server.asked) == 2
    assert server.asked[0].startswith("/api/dataprotection/v4.2/config/recovery-points?")


def test_each_capability_of_a_cluster_is_reported_as_1_or_0():
    output = scrape(collect_capabilities)
    name = "nutscope_dataprotection_capability_supported"

    assert f'{name}{{capability="SUPPORTS_NEAR_SYNC",{CLUSTER_A}}} 1.0' in output
    assert f'{name}{{capability="SUPPORTS_POLICY_BASED_RP_RETENTION",{CLUSTER_A}}} 0.0' in output
    assert "Not in the published specification." in output


def test_a_cluster_without_capabilities_gives_no_series():
    assert capability_metrics([{"clusterExtId": "x"}], NAMES)[0].samples == []


def test_protection_policies_are_counted():
    assert "nutscope_dataprotection_protection_policies 2.0" in scrape(collect_protection_policies)


def test_the_smallest_objective_of_a_protection_policy_is_kept():
    output = scrape(collect_protection_policies)
    name = "nutscope_dataprotection_protection_policy_rpo_seconds"

    assert f"{name}{HOURLY} 3600.0" in output
    assert f"{name}{REPLICATED} 900.0" in output


def test_the_categories_and_locations_of_a_protection_policy_are_counted():
    output = scrape(collect_protection_policies)

    assert f"nutscope_dataprotection_protection_policy_categories{HOURLY} 2.0" in output
    assert f"nutscope_dataprotection_protection_policy_locations{HOURLY} 1.0" in output
    assert f"nutscope_dataprotection_protection_policy_locations{REPLICATED} 2.0" in output
    assert f"nutscope_dataprotection_protection_policy_categories{REPLICATED}" not in output


def test_a_protection_policy_without_its_fields_is_only_counted():
    total, *others = protection_policy_metrics([{}], NAMES)

    assert total.samples[0].value == 1
    assert all(metric.samples == [] for metric in others)


def test_each_storage_policy_is_a_series_with_what_it_sets():
    output = scrape(collect_storage_policies)

    assert (
        'nutscope_dataprotection_storage_policy_info{compression="INLINE",'
        'encryption="SYSTEM_DERIVED",policy="example-storage",'
        'policy_ext_id="00000000-0000-4000-8000-0000000000f3",replication_factor="TWO",'
        'type="SYSTEM"} 1.0' in output
    )
    assert 'compression="",encryption="",policy="example-bare"' in output


def test_an_empty_list_is_reported_as_0():
    counted = {
        collect_recovery_plans: "nutscope_dataprotection_recovery_plans",
        collect_recovery_plan_jobs: "nutscope_dataprotection_recovery_plan_jobs",
        collect_consistency_groups: "nutscope_dataprotection_consistency_groups",
        collect_entity_sync_policies: "nutscope_dataprotection_entity_sync_policies",
    }
    for collect, name in counted.items():
        assert f"{name} 0.0" in scrape(collect)


def test_the_lists_without_a_measured_shape_are_only_counted():
    for count in (
        recovery_plan_metrics,
        recovery_plan_job_metrics,
        consistency_group_metrics,
        entity_sync_policy_metrics,
    ):
        metrics = count([{}, {}], NAMES)

        assert len(metrics) == 1
        assert [sample.value for sample in metrics[0].samples] == [2]


def test_each_list_costs_one_request_when_it_fits_in_a_page():
    server = FakePrismCentral(DATAPROTECTION)

    for collect in (
        collect_capabilities,
        collect_protection_policies,
        collect_storage_policies,
        collect_recovery_plans,
        collect_recovery_plan_jobs,
        collect_consistency_groups,
        collect_entity_sync_policies,
    ):
        collect(server.client(), NAMES)

    assert len(server.asked) == 7


def test_the_help_text_names_the_field():
    assert "Source: dataprotection recovery-points, creationTime." in scrape()


def test_each_vm_with_a_recovery_point_is_shown_by_name_with_its_newest_and_last_expiry():
    output = scrape()
    vm_1 = f'{{{CLUSTER_A},vm="vm-example-1"}}'

    assert f"nutscope_dataprotection_vm_recovery_points{vm_1} 2.0" in output
    newest = "nutscope_dataprotection_vm_newest_recovery_point_timestamp_seconds"
    assert f"{newest}{vm_1} 1.7698265793692e+09" in output
    last = "nutscope_dataprotection_vm_recovery_point_last_expiry_timestamp_seconds"
    assert f"{last}{vm_1} 1.769904e+09" in output
    assert "vm-example-3" not in output


def test_a_vm_that_is_not_in_the_list_of_vms_is_counted_and_never_shown():
    points = [{"vmRecoveryPoints": [{"vmExtId": "00000000-0000-4000-8000-0000000000d9"}]}]

    output = exposition(recovery_point_metrics(points, NAMES))

    assert "0000000000d9" not in output
    assert "nutscope_dataprotection_unlisted_vms_with_recovery_point{" in output
    assert "nutscope_dataprotection_vm_recovery_points{" not in output


def test_the_first_and_the_last_expiry_of_the_recovery_points_are_reported():
    output = scrape()

    name = "nutscope_dataprotection_recovery_point"
    assert f"{name}_next_expiry_timestamp_seconds{CRASH} 1.769904e+09" in output
    assert f"{name}_last_expiry_timestamp_seconds{APPLICATION} 3.94440247e+09" in output


def test_vms_are_counted_per_cluster_and_protection_type():
    output = scrape()

    assert (
        f'nutscope_dataprotection_vms{{{CLUSTER_A},protection_type="RULE_PROTECTED"}} 2.0' in output
    )
    assert f'nutscope_dataprotection_vms{{{CLUSTER_A},protection_type="UNPROTECTED"}} 1.0' in output
