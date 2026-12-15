from collections import Counter

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names, cluster_labels
from nutscope.hardware import HOSTS
from nutscope.prism import Client

PCIE_DEVICES = "/api/clustermgmt/v4.2/ahv/config/pcie-devices"


def collect_devices(client: Client, names: Names) -> list[Metric]:
    devices = client.read_list(PCIE_DEVICES)
    host_names = {
        host["extId"]: host["hostName"]
        for host in client.read_list(HOSTS)
        if "extId" in host and host.get("hostName")
    }
    return device_metrics(devices, host_names, names)


def device_metrics(devices: list[dict], host_names: dict[str, str], names: Names) -> list[Metric]:
    metric = GaugeMetricFamily(
        "nutscope_hardware_pcie_devices",
        "Number of PCIe devices of the host with this type and this state. type follows "
        "the PCI device classes, such as NETWORK_CONTROLLER, MASS_STORAGE_CONTROLLER, "
        "DISPLAY_CONTROLLER or PROCESSING_ACCELERATOR. state is HOST_USED for a device "
        "the host uses, HOST_UNUSED for one it does not use, HOST_PARTITIONED for one "
        "split into virtual functions, UVM_AVAILABLE for one that can be passed to a "
        "VM, UVM_RESERVED for one being given to a VM, UVM_ASSIGNED for one given to a "
        "VM and HOST_BROKEN for one that is broken or does not work. Source: "
        "clustermgmt ahv/config/pcie-devices, clusterExtId, hostExtId, type and state.",
        labels=["cluster", "cluster_ext_id", "host", "type", "state"],
    )
    counts: Counter[tuple[str, str, str, str]] = Counter()
    for device in devices:
        cluster_ext_id = str(device.get("clusterExtId", ""))
        host_ext_id = str(device.get("hostExtId", ""))
        host = host_names.get(host_ext_id, host_ext_id)
        counts[
            (cluster_ext_id, host, str(device.get("type", "")), str(device.get("state", "")))
        ] += 1
    for (cluster_ext_id, host, device_type, state), number in sorted(counts.items()):
        metric.add_metric(
            [*cluster_labels(names, cluster_ext_id), host, device_type, state], number
        )
    return [metric]
