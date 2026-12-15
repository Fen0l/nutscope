import json
import re
from datetime import UTC, datetime
from pathlib import Path

from helpers import EVERYTHING, NAMES, FakePrismCentral, exposition
from nutscope import vms
from nutscope.vms import (
    anti_affinity_policy_metrics,
    collect_anti_affinity_policies,
    collect_image_placement_policies,
    collect_images,
    collect_templates,
    collect_vm_stats,
    collect_vms,
    image_metrics,
    image_placement_policy_metrics,
    last_value,
    template_metrics,
    vm_metrics,
    vm_stat_metrics,
)

REPO = Path(__file__).resolve().parent.parent
A = "00000000-0000-4000-8000-00000000000a"
B = "00000000-0000-4000-8000-00000000000b"
VM_1 = "00000000-0000-4000-8000-0000000000d1"
VM_2 = "00000000-0000-4000-8000-0000000000d2"
UNKNOWN_VM = "00000000-0000-4000-8000-0000000000d9"
VM_LIST = "/api/vmm/v4.2/ahv/config/vms"
VM_STATS = "/api/vmm/v4.2/ahv/stats/vms"
IMAGES = "/api/vmm/v4.2/content/images"
TEMPLATES = "/api/vmm/v4.2/content/templates"
HOSTS = "/api/clustermgmt/v4.2/config/hosts"
ANTI_AFFINITY = "/api/vmm/v4.2/ahv/policies/legacy-vm-anti-affinity-policies"
IMAGE_PLACEMENT = "/api/vmm/v4.2/images/config/placement-policies"
VMS = {
    ANTI_AFFINITY: "vms_anti_affinity_policies.json",
    IMAGE_PLACEMENT: "vms_image_placement_policies.json",
    VM_LIST: "vms_vms.json",
    VM_STATS: "vms_stats.json",
    IMAGES: "vms_images.json",
    TEMPLATES: "vms_templates.json",
    vms.VM_ANTI_AFFINITY_POLICIES: "vms_vm_anti_affinity_policies.json",
    vms.VM_HOST_AFFINITY_POLICIES: "vms_vm_host_affinity_policies.json",
    vms.VM_STARTUP_POLICIES: "vms_vm_startup_policies.json",
    vms.IMAGE_RATE_LIMIT_POLICIES: "vms_image_rate_limit_policies.json",
}

ON = f'{{cluster="cluster-a",cluster_ext_id="{A}",power_state="ON"}}'
OFF = f'{{cluster="cluster-a",cluster_ext_id="{A}",power_state="OFF"}}'
VM = f'{{cluster="cluster-a",cluster_ext_id="{A}",vm="%s"}}'
TOOLS = f'{{available_version="4.6",cluster="cluster-a",cluster_ext_id="{A}",version="%s",vm="%s"}}'
PAGE = "?$page=0&$limit=100"
WINDOW = (
    "$startTime=2026-01-31T10%3A45%3A00%2B00%3A00&$endTime=2026-01-31T10%3A55%3A00%2B00%3A00"
    "&$samplingInterval=60&$statType=AVG"
)
VM_FIELDS = (
    "name%2Ccluster%2Chost%2CpowerState%2CprotectionType%2CnumSockets%2CnumCoresPerSocket"
    "%2CnumThreadsPerCore%2CmemorySizeBytes%2Cdisks%2Cnics%2CcreateTime%2CguestTools"
)
STATISTIC_FIELDS = (
    "stats/hypervisorCpuUsagePpm%2Cstats/memoryUsagePpm%2Cstats/controllerNumIops"
    "%2Cstats/controllerAvgIoLatencyMicros%2Cstats/controllerIoBandwidthKbps"
)


def fixed_time() -> datetime:
    return datetime(2026, 1, 31, 10, 55, tzinfo=UTC)


def items(name: str) -> list[dict]:
    return json.loads((REPO / "tests/fixtures" / name).read_text())["data"]


def scrape(collect) -> str:
    return exposition(collect(FakePrismCentral(VMS).client(), NAMES))


def scrape_inventory() -> str:
    return exposition(vm_metrics(items("vms_vms.json"), NAMES))


def scrape_stats() -> str:
    return exposition(vm_stat_metrics(items("vms_stats.json"), items("vms_vms.json"), NAMES))


def test_vms_are_counted_per_cluster_and_power_state():
    output = scrape(collect_vms)

    assert f"nutscope_vms_count{ON} 2.0" in output
    assert f"nutscope_vms_count{OFF} 1.0" in output


def test_the_vcpus_of_a_vm_are_sockets_times_cores_times_threads():
    vm = {"cluster": {"extId": A}, "powerState": "ON", "numSockets": 2, "numCoresPerSocket": 4}

    output = exposition(vm_metrics([vm | {"numThreadsPerCore": 2}], NAMES))

    assert f"nutscope_vms_vcpus{ON} 16.0" in output


def test_vcpus_and_memory_are_added_up_per_cluster_and_power_state():
    output = scrape_inventory()

    assert f"nutscope_vms_vcpus{ON} 8.0" in output
    assert f"nutscope_vms_vcpus{OFF} 1.0" in output
    assert f"nutscope_vms_memory_bytes{ON} 2.4e+10" in output
    assert f"nutscope_vms_memory_bytes{OFF} 4e+09" in output


def test_a_vm_without_size_is_counted_and_adds_neither_vcpus_nor_memory():
    output = exposition(vm_metrics([{"cluster": {"extId": A}, "powerState": "ON"}], NAMES))

    assert f"nutscope_vms_count{ON} 1.0" in output
    assert "nutscope_vms_vcpus{" not in output
    assert "nutscope_vms_memory_bytes{" not in output


def test_the_inventory_has_no_series_per_vm():
    output = scrape_inventory()

    assert "vm-example" not in output
    assert VM_1 not in output


def test_the_vm_list_costs_one_request_with_the_fields_the_vm_collectors_share():
    server = FakePrismCentral(VMS)

    collect_vms(server.client(), NAMES)

    assert server.asked == [f"{VM_LIST}{PAGE}&$select={VM_FIELDS}"]


def test_parts_per_million_become_a_ratio():
    output = scrape_stats()

    assert f"nutscope_vms_vm_cpu_usage_ratio{VM % 'vm-example-1'} 0.25" in output
    assert f"nutscope_vms_vm_memory_usage_ratio{VM % 'vm-example-1'} 0.5" in output


def test_microseconds_become_seconds_and_kilobytes_become_bytes():
    output = scrape_stats()

    assert f"nutscope_vms_vm_io_latency_seconds{VM % 'vm-example-1'} 0.0015" in output
    assert f"nutscope_vms_vm_io_throughput_bytes_per_second{VM % 'vm-example-1'} 4e+06" in output
    assert f"nutscope_vms_vm_iops{VM % 'vm-example-1'} 120.0" in output


def test_the_last_sample_that_has_the_field_is_the_value():
    samples = [{"controllerNumIops": 5, "memoryUsagePpm": 1}, {"controllerNumIops": 0}]

    assert last_value(samples, "controllerNumIops") == 0
    assert last_value(samples, "memoryUsagePpm") == 1


def test_a_statistic_without_sample_gives_no_series():
    assert last_value([], "controllerNumIops") is None
    assert last_value(None, "controllerNumIops") is None

    output = scrape_stats()

    assert f"nutscope_vms_vm_cpu_usage_ratio{VM % 'vm-example-2'} 0.05" in output
    assert f"nutscope_vms_vm_iops{VM % 'vm-example-2'} 0.0" in output
    assert f"nutscope_vms_vm_memory_usage_ratio{VM % 'vm-example-2'}" not in output
    assert "vm-example-3" not in output


def test_statistics_of_a_vm_that_the_vm_list_does_not_have_are_left_out():
    output = scrape_stats()

    assert UNKNOWN_VM not in output


def test_two_vms_of_one_cluster_with_the_same_name_stay_two_series():
    vms = [
        {"extId": VM_1, "name": "twin", "cluster": {"extId": A}},
        {"extId": VM_2, "name": "twin", "cluster": {"extId": A}},
        {"extId": UNKNOWN_VM, "name": "twin", "cluster": {"extId": B}},
    ]
    stats = [
        {"extId": ext_id, "stats": [{"controllerNumIops": 7}]}
        for ext_id in (VM_1, VM_2, UNKNOWN_VM)
    ]

    output = exposition(vm_stat_metrics(stats, vms, NAMES))

    assert f"nutscope_vms_vm_iops{VM % f'twin {VM_1}'} 7.0" in output
    assert f"nutscope_vms_vm_iops{VM % f'twin {VM_2}'} 7.0" in output
    assert (
        f'nutscope_vms_vm_iops{{cluster="prism-central",cluster_ext_id="{B}",vm="twin"}}' in output
    )


def test_vm_statistics_cost_one_request_per_100_vms_and_never_one_per_vm():
    server = FakePrismCentral(VMS)

    collect_vm_stats(server.client(), NAMES, fixed_time)

    assert server.asked == [
        f"{VM_LIST}{PAGE}&$select={VM_FIELDS}",
        f"{VM_STATS}{PAGE}&$select={STATISTIC_FIELDS}&{WINDOW}",
    ]


def test_the_help_text_names_the_field_its_unit_and_the_conversion():
    output = scrape_stats() + scrape_inventory()

    assert (
        "Source: vmm ahv/stats/vms, stats.controllerAvgIoLatencyMicros, in microseconds, "
        "divided by 1000000." in output
    )
    assert "Source: vmm ahv/config/vms, memorySizeBytes, in bytes." in output


def test_images_are_counted_per_type_and_their_size_is_added_up():
    output = scrape(collect_images)

    assert 'nutscope_vms_images{type="DISK_IMAGE"} 2.0' in output
    assert 'nutscope_vms_images{type="ISO_IMAGE"} 1.0' in output
    assert 'nutscope_vms_images_size_bytes{type="DISK_IMAGE"} 3e+10' in output
    assert "image-example" not in output


def test_an_image_without_size_is_counted_and_adds_no_size():
    output = exposition(image_metrics([{"type": "ISO_IMAGE"}]))

    assert 'nutscope_vms_images{type="ISO_IMAGE"} 1.0' in output
    assert "nutscope_vms_images_size_bytes{" not in output


def test_templates_are_counted():
    assert "nutscope_vms_templates 2.0" in scrape(collect_templates)
    assert "nutscope_vms_templates 0.0" in exposition(template_metrics([]))


def test_images_and_templates_cost_one_request_each():
    server = FakePrismCentral(VMS)

    collect_images(server.client(), NAMES)
    collect_templates(server.client(), NAMES)

    assert server.asked == [f"{IMAGES}{PAGE}", f"{TEMPLATES}{PAGE}"]


def test_the_dashboard_uses_only_metrics_that_are_exposed():
    everything = (
        scrape_inventory()
        + scrape_details()
        + scrape_stats()
        + scrape(collect_images)
        + scrape(collect_templates)
        + scrape_policies()
        + scrape(vms.collect_vm_anti_affinity_policies)
        + scrape(vms.collect_vm_host_affinity_policies)
        + scrape(vms.collect_vm_startup_policies)
        + scrape(vms.collect_image_rate_limit_policies)
    )
    exposed = set(re.findall(r"^(nutscope_vms_\w+)", everything, re.M))
    used = set(re.findall(r"nutscope_vms_\w+", (REPO / "dashboards/vms.json").read_text()))

    assert used
    assert used <= exposed


def test_every_query_on_a_metric_per_cluster_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/vms.json").read_text())
    whole_prism_central = {
        "nutscope_vms_images",
        "nutscope_vms_images_size_bytes",
        "nutscope_vms_templates",
        "nutscope_vms_image_placement_policy_info",
        "nutscope_vms_vm_anti_affinity_policy_vms",
        "nutscope_vms_host_affinity_policy_vms",
        "nutscope_vms_host_affinity_policy_hosts",
        "nutscope_vms_startup_policy_vms",
        "nutscope_vms_startup_policy_conflicts",
        "nutscope_vms_image_rate_limit_kbps",
    }

    assert "cluster" in [variable["name"] for variable in dashboard["templating"]["list"]]
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            metrics = set(re.findall(r"nutscope_\w+", target["expr"]))
            assert metrics, panel["title"]
            for metric in metrics - whole_prism_central:
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]


def scrape_details() -> str:
    server = FakePrismCentral(VMS | {HOSTS: "capacity_hosts.json"})
    return exposition(vms.collect_vm_details(server.client(), NAMES))


def test_each_vm_says_its_power_state_its_host_and_its_protection():
    output = scrape_details()

    labels = 'host="host-1",power_state="ON",protection_type="RULE_PROTECTED",vm="vm-example-1"'
    assert f"{labels}}} 1.0" in output


def test_a_vm_that_is_not_powered_on_has_no_host():
    output = scrape_details()

    labels = 'host="",power_state="OFF",protection_type="UNPROTECTED",vm="vm-example-3"'
    assert f"{labels}}} 1.0" in output


def test_each_vm_says_what_it_is_given():
    output = scrape_details()

    one = VM % "vm-example-1"
    assert f"nutscope_vms_vm_vcpus{one} 4.0" in output
    assert f"nutscope_vms_vm_memory_bytes{one} 8e+09" in output
    assert f"nutscope_vms_vm_nics{one} 1.0" in output
    assert f"nutscope_vms_vm_created_timestamp_seconds{one} 1.768032e+09" in output


def test_a_volume_group_attached_as_a_disk_counts_as_a_disk_and_adds_no_size():
    output = scrape_details()

    one = VM % "vm-example-1"
    assert f"nutscope_vms_vm_disks{one} 3.0" in output
    assert f"nutscope_vms_vm_disk_size_bytes{one} 1.5e+11" in output


def test_a_host_that_the_hosts_list_does_not_have_is_shown_by_its_identifier():
    listed = [{"extId": "d1", "name": "vm-1", "cluster": {"extId": A}, "host": {"extId": "h9"}}]

    output = exposition(vms.vm_detail_metrics(listed, {}, NAMES))

    assert 'host="h9",power_state="",protection_type="",vm="vm-1"' in output
    assert "nutscope_vms_vm_vcpus{" not in output
    assert "nutscope_vms_vm_memory_bytes{" not in output


def test_guest_tools_installed_and_reachable():
    output = scrape_details()

    one = VM % "vm-example-1"
    assert f"nutscope_vms_vm_guest_tools_info{TOOLS % ('4.5', 'vm-example-1')} 1.0" in output
    assert f"nutscope_vms_vm_guest_tools_installed{one} 1.0" in output
    assert f"nutscope_vms_vm_guest_tools_enabled{one} 1.0" in output
    assert f"nutscope_vms_vm_guest_tools_reachable{one} 1.0" in output


def test_guest_tools_installed_and_not_reachable():
    output = scrape_details()

    two = VM % "vm-example-2"
    assert f"nutscope_vms_vm_guest_tools_installed{two} 1.0" in output
    assert f"nutscope_vms_vm_guest_tools_enabled{two} 1.0" in output
    assert f"nutscope_vms_vm_guest_tools_reachable{two} 0.0" in output


def test_guest_tools_not_installed_have_an_empty_version():
    output = scrape_details()

    three = VM % "vm-example-3"
    assert f"nutscope_vms_vm_guest_tools_info{TOOLS % ('', 'vm-example-3')} 1.0" in output
    assert f"nutscope_vms_vm_guest_tools_installed{three} 0.0" in output
    assert f"nutscope_vms_vm_guest_tools_enabled{three} 1.0" in output
    assert f"nutscope_vms_vm_guest_tools_reachable{three} 0.0" in output


def test_a_vm_without_guest_tools_has_no_guest_tools_series():
    listed = [{"extId": "d1", "name": "vm-1", "cluster": {"extId": A}}]

    output = exposition(vms.vm_detail_metrics(listed, {}, NAMES))

    assert 'vm="vm-1"' in output
    assert "nutscope_vms_vm_guest_tools_info{" not in output
    assert "nutscope_vms_vm_guest_tools_installed{" not in output
    assert "nutscope_vms_vm_guest_tools_enabled{" not in output
    assert "nutscope_vms_vm_guest_tools_reachable{" not in output


def test_a_guest_tools_field_that_is_missing_gives_no_series():
    listed = [
        {"extId": "d1", "name": "vm-1", "cluster": {"extId": A}, "guestTools": {"isEnabled": True}}
    ]

    output = exposition(vms.vm_detail_metrics(listed, {}, NAMES))

    assert 'available_version="",cluster="cluster-a"' in output
    assert f"nutscope_vms_vm_guest_tools_enabled{VM % 'vm-1'} 1.0" in output
    assert "nutscope_vms_vm_guest_tools_installed{" not in output
    assert "nutscope_vms_vm_guest_tools_reachable{" not in output


def test_every_guest_tools_metric_is_on_the_dashboard():
    exposed = set(re.findall(r"^(nutscope_vms_vm_guest_tools_\w+)", scrape_details(), re.M))
    used = set(re.findall(r"nutscope_vms_\w+", (REPO / "dashboards/vms.json").read_text()))

    assert len(exposed) == 4
    assert exposed <= used


def test_the_details_cost_one_request_per_100_vms_and_one_per_100_hosts():
    server = FakePrismCentral(VMS | {HOSTS: "capacity_hosts.json"})

    vms.collect_vm_details(server.client(), NAMES)

    assert len(server.asked) == 2
    assert server.asked[0].startswith(f"{VM_LIST}{PAGE}&$select=name%2Ccluster%2Chost%2C")
    assert server.asked[1] == f"{HOSTS}{PAGE}"


def test_the_collectors_that_need_the_vms_read_the_list_once_between_them():
    server = FakePrismCentral(VMS | {HOSTS: "capacity_hosts.json"})
    client = server.client()

    collect_vms(client, NAMES)
    vms.collect_vm_details(client, NAMES)
    collect_vm_stats(client, NAMES, fixed_time)

    assert sum(asked.startswith(f"{VM_LIST}?") for asked in server.asked) == 1


POLICY_VMS = "nutscope_vms_anti_affinity_policy_vms"
POLICY = f'{{cluster="cluster-a",cluster_ext_id="{A}",policy="%s"}}'
PLACEMENT = "nutscope_vms_image_placement_policy_info"
UNKNOWN_CLUSTER = "00000000-0000-4000-8000-00000000009c"


def scrape_policies() -> str:
    return scrape(collect_anti_affinity_policies) + scrape(collect_image_placement_policies)


def test_an_anti_affinity_policy_says_how_many_vms_it_holds():
    output = scrape(collect_anti_affinity_policies)

    assert f"{POLICY_VMS}{POLICY % 'db-apart'} 2.0" in output
    assert f"{POLICY_VMS}{POLICY % 'web-apart'} 1.0" in output


def test_an_anti_affinity_policy_without_vms_says_zero():
    assert f"{POLICY_VMS}{POLICY % 'empty-group'} 0.0" in scrape(collect_anti_affinity_policies)

    nameless = {"extId": "00000000-0000-4000-8000-0000000000a9", "cluster": {"extId": A}}
    output = exposition(anti_affinity_policy_metrics([nameless], NAMES))

    assert f"{POLICY_VMS}{POLICY % nameless['extId']} 0.0" in output


def test_the_same_policy_name_on_two_clusters_stays_two_series():
    output = scrape(collect_anti_affinity_policies)
    unknown = f'cluster="{UNKNOWN_CLUSTER}",cluster_ext_id="{UNKNOWN_CLUSTER}"'

    assert f'{POLICY_VMS}{{{unknown},policy="db-apart"}} 3.0' in output
    assert output.count('policy="db-apart"') == 2


def test_two_policies_of_one_cluster_with_the_same_name_stay_two_series():
    policies = [
        {"extId": "p1", "name": "apart", "cluster": {"extId": A}, "vms": [{"extId": VM_1}]},
        {"extId": "p2", "name": "apart", "cluster": {"extId": A}, "vms": []},
    ]

    output = exposition(anti_affinity_policy_metrics(policies, NAMES))

    assert f"{POLICY_VMS}{POLICY % 'apart p1'} 1.0" in output
    assert f"{POLICY_VMS}{POLICY % 'apart p2'} 0.0" in output


def test_no_vm_of_a_policy_becomes_a_label():
    output = scrape(collect_anti_affinity_policies)

    assert VM_1 not in output
    assert "00000000-0000-4000-8000-0000000000a1" not in output


def test_an_image_placement_policy_says_its_type_and_its_state():
    output = scrape(collect_image_placement_policies)

    soft = 'enforcement_state="ACTIVE",placement_type="SOFT",policy="images-everywhere"'
    hard = 'enforcement_state="SUSPENDED",placement_type="HARD",policy="images-site-b-only"'
    assert f"{PLACEMENT}{{{soft}}} 1.0" in output
    assert f"{PLACEMENT}{{{hard}}} 1.0" in output
    assert "cluster=" not in output
    assert "owner-example" not in output


def test_an_image_placement_policy_without_type_or_state_has_empty_labels():
    output = exposition(image_placement_policy_metrics([{"name": "bare"}]))

    assert f'{PLACEMENT}{{enforcement_state="",placement_type="",policy="bare"}} 1.0' in output


def test_two_image_placement_policies_with_the_same_name_stay_two_series():
    policies = [{"extId": "p1", "name": "same"}, {"extId": "p2", "name": "same"}]

    output = exposition(image_placement_policy_metrics(policies))

    assert 'policy="same p1"' in output
    assert 'policy="same p2"' in output


def test_no_policy_gives_no_series():
    assert anti_affinity_policy_metrics([], NAMES)[0].samples == []
    assert image_placement_policy_metrics([])[0].samples == []


def test_the_policies_cost_one_request_each():
    server = FakePrismCentral(VMS)

    collect_anti_affinity_policies(server.client(), NAMES)
    collect_image_placement_policies(server.client(), NAMES)

    assert server.asked == [f"{ANTI_AFFINITY}{PAGE}", f"{IMAGE_PLACEMENT}{PAGE}"]


def test_the_policy_fixtures_are_not_changed_by_the_collectors():
    policies = items("vms_anti_affinity_policies.json")
    before = json.dumps(policies)

    anti_affinity_policy_metrics(policies, NAMES)

    assert json.dumps(policies) == before


def test_every_policy_metric_is_on_the_dashboard_and_its_help_names_the_field():
    output = scrape_policies()
    exposed = set(re.findall(r"^(nutscope_vms_\w+)", output, re.M))
    used = set(re.findall(r"nutscope_vms_\w+", (REPO / "dashboards/vms.json").read_text()))

    assert exposed == {POLICY_VMS, PLACEMENT}
    assert exposed <= used
    assert "legacy-vm-anti-affinity-policies, number of items of vms" in output
    assert "placement-policies, name, placementType and enforcementState." in output


def test_the_current_affinity_policies_count_their_vms_per_state():
    client = FakePrismCentral(dict(EVERYTHING)).client()

    output = exposition(
        vms.collect_vm_anti_affinity_policies(client, {})
        + vms.collect_vm_host_affinity_policies(client, {})
    )

    anti = "nutscope_vms_vm_anti_affinity_policy_vms"
    assert f'{anti}{{policy="web-apart",state="non_compliant"}} 1.0' in output
    assert f'{anti}{{policy="web-apart",state="pending"}} 1.0' in output
    host = "nutscope_vms_host_affinity_policy_vms"
    assert f'{host}{{policy="licensed-hosts",state="compliant"}} 3.0' in output
    assert f'{host}{{policy="licensed-hosts",state="pending"}}' not in output
    assert 'nutscope_vms_host_affinity_policy_hosts{policy="licensed-hosts"} 2.0' in output


def test_a_startup_policy_counts_its_vms_and_its_conflicts():
    output = scrape(vms.collect_vm_startup_policies)

    assert 'nutscope_vms_startup_policy_vms{policy="app-after-db",state="pending"} 1.0' in output
    conflicts = "nutscope_vms_startup_policy_conflicts"
    assert f'{conflicts}{{policy="app-after-db",type="dependency"}} 1.0' in output
    assert f'{conflicts}{{policy="app-after-db",type="start_condition"}} 0.0' in output


def test_an_image_rate_limit_policy_gives_its_limit():
    output = scrape(vms.collect_image_rate_limit_policies)

    assert 'nutscope_vms_image_rate_limit_kbps{policy="slow-site"} 60000.0' in output
