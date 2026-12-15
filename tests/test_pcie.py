import json
import re
from pathlib import Path

from helpers import NAMES, FakePrismCentral, exposition
from nutscope.pcie import collect_devices, device_metrics

REPO = Path(__file__).resolve().parent.parent
A = "00000000-0000-4000-8000-00000000000a"
UNKNOWN_HOST = "00000000-0000-4000-8000-0000000000c9"
PCIE_DEVICES = "/api/clustermgmt/v4.2/ahv/config/pcie-devices"
HOSTS = "/api/clustermgmt/v4.2/config/hosts"
PCIE = {PCIE_DEVICES: "hardware_pcie_devices.json", HOSTS: "capacity_hosts.json"}
PAGE = "?$page=0&$limit=100"

DEVICES = "nutscope_hardware_pcie_devices"
OF = f'{{cluster="cluster-a",cluster_ext_id="{A}",host="%s",state="%s",type="%s"}}'


def scrape() -> str:
    return exposition(collect_devices(FakePrismCentral(PCIE).client(), NAMES))


def test_devices_are_counted_per_host_type_and_state():
    output = scrape()

    assert f"{DEVICES}{OF % ('host-1', 'HOST_USED', 'NETWORK_CONTROLLER')} 2.0" in output
    assert f"{DEVICES}{OF % ('host-2', 'HOST_USED', 'NETWORK_CONTROLLER')} 1.0" in output
    assert f"{DEVICES}{OF % ('host-2', 'UVM_AVAILABLE', 'DISPLAY_CONTROLLER')} 1.0" in output
    assert f"{DEVICES}{OF % ('host-2', 'UVM_ASSIGNED', 'DISPLAY_CONTROLLER')} 1.0" in output
    assert f"{DEVICES}{OF % ('host-2', 'HOST_BROKEN', 'MASS_STORAGE_CONTROLLER')} 1.0" in output


def test_a_host_that_the_hosts_list_does_not_have_is_shown_by_its_identifier():
    assert f"{DEVICES}{OF % (UNKNOWN_HOST, 'HOST_USED', 'NETWORK_CONTROLLER')} 1.0" in scrape()


def test_there_is_no_series_per_device():
    output = scrape()

    assert "00000000-0000-4000-8000-000000000601" not in output
    assert "00000000-0000-4000-8000-0000000000d2" not in output
    assert "Example" not in output
    assert len(re.findall(rf"^{DEVICES}{{", output, re.M)) == 6


def test_a_device_without_type_or_state_is_counted_with_empty_labels():
    output = exposition(device_metrics([{"clusterExtId": A}], {}, NAMES))

    assert f"{DEVICES}{OF % ('', '', '')} 1.0" in output


def test_no_device_gives_no_series():
    assert device_metrics([], {}, NAMES)[0].samples == []


def test_the_devices_cost_one_request_and_the_hosts_list_is_shared():
    server = FakePrismCentral(PCIE)
    client = server.client()

    client.read_list(HOSTS)
    collect_devices(client, NAMES)

    assert server.asked == [f"{HOSTS}{PAGE}", f"{PCIE_DEVICES}{PAGE}"]


def test_the_lists_are_not_changed_by_the_collector():
    devices = json.loads((REPO / "tests/fixtures/hardware_pcie_devices.json").read_text())["data"]
    before = json.dumps(devices)

    device_metrics(devices, {}, NAMES)

    assert json.dumps(devices) == before


def test_the_help_text_names_the_fields():
    assert "clusterExtId, hostExtId, type and state." in scrape()


def test_the_metric_is_on_a_panel_of_the_hardware_dashboard_filtered_by_cluster():
    dashboard = json.loads((REPO / "dashboards/hardware.json").read_text())
    queries = [target["expr"] for panel in dashboard["panels"] for target in panel["targets"]]

    assert any(DEVICES + '{pc=~"$pc",cluster=~"$cluster"}' in query for query in queries)
