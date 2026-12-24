import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from helpers import EVERYTHING, NAMES, FakePrismCentral, exposition, page
from nutscope import capacity, hardware, pcie
from nutscope.hardware import (
    collect_disk_stats,
    collect_disks,
    collect_hosts,
    collect_nics,
    disk_metrics,
    disk_stat_metrics,
    host_metrics,
    nic_metrics,
)
from nutscope.prism import Client, CredentialRejected, RequestFailed, api_key
from site_catalog import flow

REPO = Path(__file__).resolve().parent.parent
A = "00000000-0000-4000-8000-00000000000a"
HOST_1 = "00000000-0000-4000-8000-0000000000c1"
DISKS = "/api/clustermgmt/v4.2/config/disks"
HOST_NICS = "/api/clustermgmt/v4.2/config/host-nics"
HOSTS = "/api/clustermgmt/v4.2/config/hosts"
HARDWARE = {
    DISKS: "hardware_disks.json",
    HOST_NICS: "hardware_host_nics.json",
    HOSTS: "capacity_hosts.json",
    "/api/clustermgmt/v4.2/ahv/config/pcie-devices": "hardware_pcie_devices.json",
}
DISK_STATS = "/api/clustermgmt/v4.2/stats/disks/00000000-0000-4000-8000-0000000000d"
DISK_STATS_PATHS = {
    f"{DISK_STATS}1": "hardware_disk_stats_1.json",
    f"{DISK_STATS}2": "hardware_disk_stats_2.json",
    f"{DISK_STATS}3": "hardware_disk_stats_3.json",
}
NOON = datetime(2026, 1, 31, 12, 0, tzinfo=UTC)


def series(metric: str, **labels: str) -> str:
    labels |= {"cluster": "cluster-a", "cluster_ext_id": A}
    return metric + "{" + ",".join(f'{name}="{labels[name]}"' for name in sorted(labels)) + "}"


LINK_UP = "nutscope_hardware_nic_link_up"


def scrape(collect) -> str:
    return exposition(collect(FakePrismCentral(HARDWARE).client(), NAMES))


def test_each_disk_is_one_series_with_its_state_as_labels():
    output = scrape(collect_disks)
    status = "nutscope_hardware_disk_status"

    healthy = series(
        status,
        host="host-1",
        disk="1",
        serial_number="EXAMPLE0001",
        storage_tier="SSD_SATA",
        status="NORMAL",
        online="true",
        unhealthy="false",
    )
    failed = series(
        status,
        host="host-1",
        disk="2",
        serial_number="EXAMPLE0002",
        storage_tier="SSD_SATA",
        status="NORMAL",
        online="false",
        unhealthy="true",
    )
    removed = series(
        status,
        host="host-2",
        disk="1",
        serial_number="EXAMPLE0003",
        storage_tier="DAS_SATA",
        status="DATA_MIGRATION_INITIATED",
        online="true",
        unhealthy="false",
    )
    assert healthy + " 1.0" in output
    assert failed + " 1.0" in output
    assert removed + " 1.0" in output


def test_a_disk_without_a_slot_is_named_by_its_serial_number_and_slot_0_is_a_slot():
    output = scrape(collect_disks)

    without_slot = series(
        "nutscope_hardware_disk_status",
        host="host-2",
        disk="EXAMPLE0004",
        serial_number="EXAMPLE0004",
        storage_tier="SSD_PCIE",
        status="NORMAL",
        online="",
        unhealthy="",
    )
    assert without_slot + " 1.0" in output

    first_slot = {"clusterExtId": A, "hostName": "host-1", "location": 0, "serialNumber": "S"}
    assert 'disk="0",host="host-1"' in exposition(disk_metrics([first_slot], NAMES))


def test_a_disk_without_a_host_name_is_shown_by_the_identifier_of_its_host():
    disk = {"clusterExtId": A, "nodeExtId": HOST_1, "location": 3, "serialNumber": "S"}

    assert f'disk="3",host="{HOST_1}"' in exposition(disk_metrics([disk], NAMES))


def test_the_sizes_of_a_disk_are_in_bytes_and_a_missing_size_gives_no_series():
    output = scrape(collect_disks)
    size = "nutscope_hardware_disk_size_bytes"
    physical = "nutscope_hardware_disk_physical_capacity_bytes"
    first = {
        "host": "host-1",
        "disk": "1",
        "serial_number": "EXAMPLE0001",
        "storage_tier": "SSD_SATA",
    }
    fourth = {
        "host": "host-2",
        "disk": "EXAMPLE0004",
        "serial_number": "EXAMPLE0004",
        "storage_tier": "SSD_PCIE",
    }

    assert series(size, **first) + " 1.75e+12" in output
    assert series(physical, **first) + " 1.92e+12" in output
    assert series(size, **fourth) + " 3.5e+12" in output
    assert series(physical, **fourth) not in output


def test_disks_are_counted_per_cluster_storage_tier_and_status():
    output = scrape(collect_disks)
    count = "nutscope_hardware_disks"

    assert series(count, storage_tier="SSD_SATA", status="NORMAL") + " 2.0" in output
    assert series(count, storage_tier="SSD_PCIE", status="NORMAL") + " 1.0" in output
    assert (
        series(count, storage_tier="DAS_SATA", status="DATA_MIGRATION_INITIATED") + " 1.0" in output
    )


def test_the_disks_cost_one_request():
    prism_central = FakePrismCentral(HARDWARE)
    collect_disks(prism_central.client(), NAMES)

    assert [path.split("?")[0] for path in prism_central.asked] == [DISKS]


def test_the_link_of_a_port_is_up_or_down_and_the_port_carries_the_name_of_its_host():
    output = scrape(collect_nics)

    assert series(LINK_UP, host="host-1", nic="eth0") + " 1.0" in output
    assert series(LINK_UP, host="host-1", nic="eth1") + " 0.0" in output
    assert series(LINK_UP, host="host-2", nic="eth0") + " 1.0" in output


def test_an_interface_status_that_is_not_1_or_0_gives_no_series():
    nic = {"clusterExtId": A, "nodeUuid": HOST_1, "name": "eth0", "interfaceStatus": "up"}
    output = exposition(nic_metrics([nic], {HOST_1: "host-1"}, NAMES))

    assert "nutscope_hardware_nic_link_up{" not in output


def test_the_speeds_of_a_link_are_in_bits_per_second_and_the_mtu_in_bytes():
    output = scrape(collect_nics)
    speed = "nutscope_hardware_nic_link_speed_bits_per_second"
    capacity = "nutscope_hardware_nic_link_capacity_bits_per_second"
    mtu = "nutscope_hardware_nic_mtu_bytes"

    assert series(speed, host="host-1", nic="eth0") + " 1e+10" in output
    assert series(capacity, host="host-1", nic="eth0") + " 1e+10" in output
    assert series(mtu, host="host-1", nic="eth0") + " 9000.0" in output
    assert series(speed, host="host-1", nic="eth1") + " 0.0" in output
    assert series(speed, host="host-2", nic="eth0") + " 1e+09" in output
    assert series(capacity, host="host-2", nic="eth0") not in output
    assert series(mtu, host="host-2", nic="eth0") not in output


def test_a_port_of_a_host_without_a_known_name_is_shown_by_the_identifier_of_the_host():
    nic = {"clusterExtId": A, "nodeUuid": HOST_1, "name": "eth0", "interfaceStatus": "1"}
    output = exposition(nic_metrics([nic], {}, NAMES))

    assert series(LINK_UP, host=HOST_1, nic="eth0") + " 1.0" in output


def test_the_ports_cost_two_requests_the_ports_and_the_hosts():
    prism_central = FakePrismCentral(HARDWARE)
    collect_nics(prism_central.client(), NAMES)

    assert [path.split("?")[0] for path in prism_central.asked] == [HOST_NICS, HOSTS]


def test_no_address_and_no_identifier_of_a_disk_a_port_or_a_host_is_exposed():
    output = scrape(collect_disks) + scrape(collect_nics)

    assert "192.0.2." not in output
    assert "00:00:5e" not in output
    assert "switch-1" not in output
    assert re.findall(r"0000000000[cdf]\d", output) == []


HOST = "nutscope_hardware_host_"


def test_a_host_is_described_by_its_model_serial_number_cpu_and_hypervisor():
    output = scrape(collect_hosts)
    info = series(
        HOST + "info",
        host="host-1",
        hypervisor_type="AHV",
        hypervisor_version="AHV 10.0",
        model="EXAMPLE-1000",
        serial_number="EXAMPLENODE1",
        cpu_model="Example CPU 0000 @ 2.00GHz",
    )

    assert info + " 1.0" in output


def test_a_host_with_a_name_only_gives_no_series_and_a_missing_field_is_an_empty_label():
    bare = {"extId": HOST_1, "hostName": "host-1", "cluster": {"uuid": A}}
    model_only = bare | {"blockModel": "EXAMPLE-1000"}
    info = series(
        HOST + "info",
        host="host-1",
        hypervisor_type="",
        hypervisor_version="",
        model="EXAMPLE-1000",
        serial_number="",
        cpu_model="",
    )

    assert re.findall(r"^nutscope_\w+", exposition(host_metrics([bare], NAMES)), re.M) == []
    assert info + " 1.0" in exposition(host_metrics([model_only], NAMES))


def test_the_state_of_the_hypervisor_is_a_label():
    output = scrape(collect_hosts)
    state = HOST + "hypervisor_state"

    assert series(state, host="host-1", state="ACROPOLIS_NORMAL") + " 1.0" in output
    assert series(state, host="host-2", state="ENTERED_MAINTENANCE_MODE") + " 1.0" in output


def test_a_hypervisor_is_connected_or_it_is_not():
    output = scrape(collect_hosts)
    connected = HOST + "hypervisor_connected"
    unknown = {"hostName": "host-1", "cluster": {"uuid": A}}
    unknown["hypervisor"] = {"acropolisConnectionState": "$UNKNOWN"}

    assert series(connected, host="host-1") + " 1.0" in output
    assert series(connected, host="host-2") + " 0.0" in output
    assert series(connected, host="host-1") + " 0.0" in exposition(host_metrics([unknown], NAMES))


def test_maintenance_of_the_controller_vm_and_secure_boot_are_1_or_0():
    output = scrape(collect_hosts)
    maintenance = HOST + "controller_vm_in_maintenance_mode"
    secure_boot = HOST + "secure_boot_enabled"

    assert series(maintenance, host="host-1") + " 0.0" in output
    assert series(maintenance, host="host-2") + " 1.0" in output
    assert series(secure_boot, host="host-1") + " 0.0" in output
    assert series(secure_boot, host="host-2") + " 1.0" in output


def test_the_boot_time_is_in_seconds_since_the_epoch():
    output = scrape(collect_hosts)

    assert series(HOST + "boot_timestamp_seconds", host="host-1") + " 1.7672256e+09" in output


def test_a_host_carries_the_labels_of_the_capacity_metrics_of_a_host():
    client = FakePrismCentral(HARDWARE).client()
    own = exposition(collect_hosts(client, NAMES))
    shared = exposition(capacity.collect_hosts(client, NAMES))

    for host in ("host-1", "host-2"):
        assert series(HOST + "hypervisor_connected", host=host) in own
        assert series("nutscope_capacity_host_vms", host=host) in shared


def test_a_host_without_a_name_is_shown_by_its_identifier():
    host = {"extId": HOST_1, "cluster": {"uuid": A}, "isSecureBooted": False}

    assert series(HOST + "secure_boot_enabled", host=HOST_1) + " 0.0" in exposition(
        host_metrics([host], NAMES)
    )


def test_the_hosts_cost_no_request_after_another_collector_read_the_hosts_list():
    prism_central = FakePrismCentral(HARDWARE)
    client = prism_central.client()
    collect_nics(client, NAMES)
    collect_hosts(client, NAMES)

    assert [path.split("?")[0] for path in prism_central.asked] == [HOST_NICS, HOSTS]


def test_the_hosts_list_is_not_changed():
    hosts = json.loads((REPO / "tests/fixtures/capacity_hosts.json").read_text())["data"]
    before = json.dumps(hosts)

    host_metrics(hosts, NAMES)

    assert json.dumps(hosts) == before


def test_no_address_and_nothing_of_the_ipmi_of_a_host_is_exposed():
    output = scrape(collect_hosts)

    assert "192.0.2." not in output
    assert "user-example" not in output
    assert "EXAMPLEBLOCK" not in output
    assert re.findall(r"0000000000[cdf]\d", output) == []


def test_the_hosts_table_borrows_only_metrics_that_the_capacity_collector_exposes():
    client = FakePrismCentral(HARDWARE).client()
    exposed = set(
        re.findall(r"^(nutscope_\w+)", exposition(capacity.collect_hosts(client, NAMES)), re.M)
    )
    dashboard = (REPO / "dashboards/hardware.json").read_text()
    borrowed = set(re.findall(r"nutscope_capacity_\w+", dashboard))

    assert borrowed == {"nutscope_capacity_host_status", "nutscope_capacity_host_vms"}
    assert borrowed <= exposed


def test_only_a_disconnected_hypervisor_has_an_alert_rule_among_the_states_of_a_host():
    rules = (REPO / "alerts/hardware.yaml").read_text()

    assert "expr: nutscope_hardware_host_hypervisor_connected == 0" in rules
    assert "maintenance_mode" not in rules
    assert "hypervisor_state" not in rules


def used_metrics() -> set[str]:
    used = set()
    for path in ("dashboards/hardware.json", "alerts/hardware.yaml"):
        used |= set(re.findall(r"nutscope_hardware_\w+", (REPO / path).read_text()))
    return used


def test_the_dashboard_and_the_alerts_use_every_metric_and_only_these():
    exposed = set(re.findall(r"^(nutscope_\w+)", scrape(collect_disks), re.M))
    exposed |= set(re.findall(r"^(nutscope_\w+)", scrape(collect_nics), re.M))
    exposed |= set(re.findall(r"^(nutscope_\w+)", scrape(collect_hosts), re.M))
    exposed |= set(re.findall(r"^(nutscope_\w+)", scrape(pcie.collect_devices), re.M))
    exposed |= set(re.findall(r"^(nutscope_\w+)", scrape_disk_stats(), re.M))

    assert used_metrics() == exposed


def test_every_query_of_the_dashboard_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/hardware.json").read_text())

    assert "cluster" in [variable["name"] for variable in dashboard["templating"]["list"]]
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            metrics = re.findall(r"nutscope_(?:hardware|capacity)_\w+", target["expr"])
            assert metrics, panel["title"]
            assert target["expr"].count('{pc=~"$pc",cluster=~"$cluster"') == len(metrics), panel[
                "title"
            ]


def test_the_dashboard_has_the_shape_of_the_other_dashboards():
    dashboard = json.loads((REPO / "dashboards/hardware.json").read_text())
    model = json.loads((REPO / "dashboards/lifecycle.json").read_text())

    assert dashboard["uid"] == "nutscope-hardware"
    assert dashboard["title"] == "Nutanix / Hardware"
    assert dashboard["templating"] == model["templating"]
    for setting in ("refresh", "tags", "schemaVersion"):
        assert dashboard[setting] == model[setting], setting
    grid = [panel["gridPos"] for panel in dashboard["panels"]]
    shipped = [(place["x"], place["y"]) for place in grid]
    assert flow([(place["w"], place["h"]) for place in grid]) == shipped
    assert all(panel["type"] != "row" for panel in dashboard["panels"])


def test_the_alert_rules_are_one_group_named_after_the_area():
    text = (REPO / "alerts/hardware.yaml").read_text()

    assert len(re.findall(r"^groups:[ \t]*$", text, re.M)) == 1
    assert text.count("  - name: ") == 1
    assert "  - name: nutscope-hardware\n" in text
    assert "/d/" not in text


DISK = "nutscope_hardware_disk_"
FIRST_DISK = {"host": "host-1", "disk": "1"}
SECOND_DISK = {"host": "host-1", "disk": "2"}


def disk_stats_fake(changed: dict[str, str | int] | None = None) -> FakePrismCentral:
    return FakePrismCentral(EVERYTHING | DISK_STATS_PATHS | (changed or {}))


def scrape_disk_stats() -> str:
    return exposition(collect_disk_stats(disk_stats_fake().client(), NAMES))


def test_the_statistics_of_a_disk_are_its_space_and_its_operations_per_second():
    output = scrape_disk_stats()

    assert series(DISK + "capacity_bytes", **FIRST_DISK) + " 1.75e+12" in output
    assert series(DISK + "usage_bytes", **FIRST_DISK) + " 7e+11" in output
    assert series(DISK + "free_bytes", **FIRST_DISK) + " 1.05e+12" in output
    assert series(DISK + "usage_ratio", **FIRST_DISK) + " 0.4" in output
    assert series(DISK + "read_iops", **FIRST_DISK) + " 300.0" in output
    assert series(DISK + "write_iops", **FIRST_DISK) + " 200.0" in output


def test_the_latency_of_a_disk_is_in_seconds_and_its_throughput_is_in_bytes_per_second():
    output = scrape_disk_stats()

    assert series(DISK + "io_latency_seconds", **FIRST_DISK) + " 0.00025" in output
    assert "diskAvgIoLatencyMicrosec, in microseconds, divided by 1000000." in output
    assert "The unit comes from the name of the field, the specification states none." in output
    assert series(DISK + "io_throughput_bytes_per_second", **FIRST_DISK) + " 1.2e+07" in output


def test_the_newest_sample_of_a_disk_is_exposed_whatever_the_order_of_the_samples():
    assert series(DISK + "iops", **FIRST_DISK) + " 500.0" in scrape_disk_stats()


def test_a_statistic_the_answer_lacks_or_gives_empty_is_no_series_and_a_zero_is_a_series():
    output = scrape_disk_stats()

    assert series(DISK + "usage_ratio", **SECOND_DISK) + " 0.0" in output
    assert series(DISK + "iops", **SECOND_DISK) + " 0.0" in output
    assert series(DISK + "io_latency_seconds", **SECOND_DISK) not in output
    assert series(DISK + "free_bytes", **SECOND_DISK) not in output
    assert series(DISK + "io_throughput_bytes_per_second", **SECOND_DISK) not in output


def test_the_statistics_of_a_disk_carry_the_cluster_host_and_disk_of_its_status():
    client = disk_stats_fake().client()
    status = exposition(collect_disks(client, NAMES))
    output = exposition(collect_disk_stats(client, NAMES))

    assert series(DISK + "iops", host="host-2", disk="1") + " 120.0" in output
    assert 'disk="1",host="host-2"' in status
    assert "serial_number" not in output


def test_a_disk_without_a_slot_is_not_asked_and_has_no_statistics():
    prism_central = disk_stats_fake()
    client = prism_central.client()
    status = exposition(collect_disks(client, NAMES))
    output = exposition(collect_disk_stats(client, NAMES))

    assert 'disk="EXAMPLE0004",host="host-2"' in status
    assert "EXAMPLE" not in output
    assert not any(path.startswith(f"{DISK_STATS}4") for path in prism_central.asked)


def test_a_disk_without_a_host_name_is_not_asked_and_has_no_statistics():
    asked = []
    disk = {"extId": "00000000-0000-4000-8000-0000000000d1", "clusterExtId": A, "location": 1}

    def send(request):
        asked.append(request.selector)
        return page([disk | {"nodeExtId": HOST_1}], 1)

    client = Client("pc.example.com", api_key("k3y"), send=send, sleep=lambda seconds: None)
    output = exposition(collect_disk_stats(client, NAMES))

    assert len(asked) == 1
    assert "nutscope_hardware_disk_iops{" not in output


def test_the_read_and_write_shares_and_throughputs_of_a_disk_are_not_exposed():
    output = scrape_disk_stats()
    answer = (REPO / "tests/fixtures/hardware_disk_stats_1.json").read_text()

    assert "diskReadIoPpm" in answer
    assert "diskReadIoBandwidthkbps" in answer
    assert sorted(set(re.findall(r"^nutscope_hardware_disk_(\w+)", output, re.M))) == [
        "capacity_bytes",
        "free_bytes",
        "io_latency_seconds",
        "io_throughput_bytes_per_second",
        "iops",
        "read_iops",
        "usage_bytes",
        "usage_ratio",
        "write_iops",
    ]


def test_the_disk_statistics_cost_the_disks_list_and_one_request_per_disk_with_a_slot():
    prism_central = disk_stats_fake()
    collect_disk_stats(prism_central.client(), NAMES)

    assert [path.split("?")[0] for path in prism_central.asked] == [
        DISKS,
        *(f"{DISK_STATS}{number}" for number in "123"),
    ]


def test_more_disks_than_the_limit_cost_one_request_and_give_no_series(monkeypatch):
    monkeypatch.setattr(hardware, "MAX_DISKS_WITH_STATISTICS", 2)
    prism_central = disk_stats_fake()
    output = exposition(collect_disk_stats(prism_central.client(), NAMES))

    assert [path.split("?")[0] for path in prism_central.asked] == [DISKS]
    assert "nutscope_hardware_disk_iops{" not in output
    assert "# TYPE nutscope_hardware_disk_iops gauge" in output


def test_as_many_disks_as_the_limit_are_all_asked(monkeypatch):
    monkeypatch.setattr(hardware, "MAX_DISKS_WITH_STATISTICS", 3)
    prism_central = disk_stats_fake()
    collect_disk_stats(prism_central.client(), NAMES)

    assert len(prism_central.asked) == 4


def test_the_help_text_of_the_disk_statistics_gives_the_limit_and_the_window():
    output = scrape_disk_stats()

    assert "average of the newest 5 minute sample of the last 30 minutes" in output
    assert "with more than 50 such disks no statistics are asked" in output


def test_the_disk_statistics_do_not_ask_the_disks_list_a_second_time():
    prism_central = disk_stats_fake()
    client = prism_central.client()
    collect_disks(client, NAMES)
    collect_disk_stats(client, NAMES)

    assert [path.split("?")[0] for path in prism_central.asked].count(DISKS) == 1
    assert len(prism_central.asked) == 4


def test_the_disk_statistics_are_asked_as_averages_of_300_seconds_over_thirty_minutes():
    prism_central = disk_stats_fake()
    collect_disk_stats(prism_central.client(), NAMES, now=lambda: NOON)

    assert prism_central.asked[1] == (
        f"{DISK_STATS}1?$startTime=2026-01-31T11%3A30%3A00%2B00%3A00"
        "&$endTime=2026-01-31T12%3A00%3A00%2B00%3A00&$samplingInterval=300&$statType=AVG"
    )


def test_no_disks_cost_one_request_and_give_no_series():
    asked = []

    def send(request):
        asked.append(request.selector)
        return page([], 0)

    client = Client("pc.example.com", api_key("k3y"), send=send, sleep=lambda seconds: None)
    output = exposition(collect_disk_stats(client, NAMES))

    assert len(asked) == 1
    assert "nutscope_hardware_disk_iops{" not in output
    assert "# TYPE nutscope_hardware_disk_iops gauge" in output


def test_a_disk_without_an_identifier_is_not_asked():
    asked = []

    def send(request):
        asked.append(request.selector)
        return page([{"clusterExtId": A, "hostName": "host-1", "location": 1}], 1)

    client = Client("pc.example.com", api_key("k3y"), send=send, sleep=lambda seconds: None)
    collect_disk_stats(client, NAMES)

    assert len(asked) == 1


def test_refused_disk_statistics_fail_the_collector_at_the_first_disk():
    prism_central = disk_stats_fake({f"{DISK_STATS}1": 403})

    with pytest.raises(RequestFailed) as refused:
        collect_disk_stats(prism_central.client(), NAMES)

    assert refused.value.status == 403
    assert [path.split("?")[0] for path in prism_central.asked] == [DISKS, f"{DISK_STATS}1"]


def test_disk_statistics_refused_in_the_middle_of_the_list_fail_the_collector():
    prism_central = disk_stats_fake({f"{DISK_STATS}2": 503})

    with pytest.raises(RequestFailed) as failed:
        collect_disk_stats(prism_central.client(), NAMES)

    assert failed.value.status == 503
    assert len(prism_central.asked) == 3


def test_a_rejected_credential_on_the_disk_statistics_stops_the_requests():
    prism_central = disk_stats_fake({f"{DISK_STATS}1": 401})

    with pytest.raises(CredentialRejected):
        collect_disk_stats(prism_central.client(), NAMES)

    assert [path.split("?")[0] for path in prism_central.asked] == [DISKS, f"{DISK_STATS}1"]


def test_no_identifier_and_no_address_is_exposed_with_the_disk_statistics():
    output = scrape_disk_stats()

    assert "192.0.2." not in output
    assert re.findall(r"0000000000[cdf]\d", output) == []


def test_a_sample_without_a_value_and_a_statistic_that_is_null_give_no_series():
    answers = [
        (["cluster-a", A, "host-1", "1"], {"diskNumIops": [{"timestamp": "2026-01-31T10:53:00Z"}]}),
        (["cluster-a", A, "host-1", "2"], {"diskNumIops": None}),
    ]

    assert "nutscope_hardware_disk_iops{" not in exposition(disk_stat_metrics(answers))
