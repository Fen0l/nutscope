from collections.abc import Callable

import pytest

from helpers import CLUSTER_A, CLUSTERS, EVERYTHING, NAMES, FakePrismCentral, exposition
from nutscope import clustersettings
from nutscope.prism import RequestFailed

PRISM_CENTRAL = "00000000-0000-4000-8000-00000000000b"
SNMP = clustersettings.snmp_path(CLUSTER_A)
RSYSLOG_SERVERS = clustersettings.rsyslog_servers_path(CLUSTER_A)
RACKABLE_UNITS = clustersettings.rackable_units_path(CLUSTER_A)
CVMS = clustersettings.cvms_path(CLUSTER_A)
CLUSTERSETTINGS = {
    SNMP: "clustersettings_snmp.json",
    RSYSLOG_SERVERS: "clustersettings_rsyslog_servers.json",
    RACKABLE_UNITS: "clustersettings_rackable_units.json",
    CVMS: "clustersettings_cvms.json",
}
ANSWERS = EVERYTHING | CLUSTERSETTINGS
COLLECTORS = {
    clustersettings.collect_snmp: SNMP,
    clustersettings.collect_rsyslog_servers: RSYSLOG_SERVERS,
    clustersettings.collect_rackable_units: RACKABLE_UNITS,
    clustersettings.collect_cvms: CVMS,
}
CLUSTER = f'cluster="cluster-a",cluster_ext_id="{CLUSTER_A}"'


def collected(collect: Callable, server: FakePrismCentral) -> str:
    return exposition(collect(server.client(), NAMES))


def test_snmp_says_whether_it_is_enabled():
    output = collected(clustersettings.collect_snmp, FakePrismCentral(ANSWERS))

    assert f"nutscope_clustersettings_snmp_enabled{{{CLUSTER}}} 1.0" in output


def test_snmp_traps_are_counted_per_version_and_users_are_counted():
    output = collected(clustersettings.collect_snmp, FakePrismCentral(ANSWERS))

    assert f'nutscope_clustersettings_snmp_traps{{{CLUSTER},version="V3"}} 2.0' in output
    assert f'nutscope_clustersettings_snmp_traps{{{CLUSTER},version="V2"}} 1.0' in output
    assert f"nutscope_clustersettings_snmp_users{{{CLUSTER}}} 2.0" in output


def test_an_snmp_answer_without_traps_and_users_gives_no_count():
    answers = ANSWERS | {SNMP: "clustersettings_snmp_enabled_only.json"}

    output = collected(clustersettings.collect_snmp, FakePrismCentral(answers))

    assert f"nutscope_clustersettings_snmp_enabled{{{CLUSTER}}} 1.0" in output
    assert "nutscope_clustersettings_snmp_traps{" not in output
    assert "nutscope_clustersettings_snmp_users{" not in output


def test_snmp_that_is_disabled_is_0():
    output = exposition(clustersettings.snmp_metrics({CLUSTER_A: {"isEnabled": False}}, NAMES))

    assert f"nutscope_clustersettings_snmp_enabled{{{CLUSTER}}} 0.0" in output


def test_an_empty_snmp_answer_gives_no_series():
    output = exposition(clustersettings.snmp_metrics({CLUSTER_A: {}}, NAMES))

    assert "nutscope_clustersettings_snmp_enabled{" not in output


def test_empty_lists_of_traps_and_users_give_0_users_and_no_trap_series():
    answer = {"isEnabled": True, "traps": [], "users": []}

    output = exposition(clustersettings.snmp_metrics({CLUSTER_A: answer}, NAMES))

    assert f"nutscope_clustersettings_snmp_users{{{CLUSTER}}} 0.0" in output
    assert "nutscope_clustersettings_snmp_traps{" not in output


def test_rsyslog_servers_are_counted_in_total_and_per_protocol():
    output = collected(clustersettings.collect_rsyslog_servers, FakePrismCentral(ANSWERS))

    assert f"nutscope_clustersettings_rsyslog_servers{{{CLUSTER}}} 3.0" in output
    per_protocol = "nutscope_clustersettings_rsyslog_servers_per_protocol"
    assert f'{per_protocol}{{{CLUSTER},protocol="UDP"}} 2.0' in output
    assert f'{per_protocol}{{{CLUSTER},protocol="TCP"}} 1.0' in output


def test_a_cluster_without_rsyslog_server_counts_0_and_has_no_protocol():
    answers = ANSWERS | {RSYSLOG_SERVERS: "clustersettings_empty.json"}

    output = collected(clustersettings.collect_rsyslog_servers, FakePrismCentral(answers))

    assert f"nutscope_clustersettings_rsyslog_servers{{{CLUSTER}}} 0.0" in output
    assert "nutscope_clustersettings_rsyslog_servers_per_protocol{" not in output


def test_rackable_units_and_their_nodes_are_counted_per_model_name():
    output = collected(clustersettings.collect_rackable_units, FakePrismCentral(ANSWERS))

    units = "nutscope_clustersettings_rackable_units"
    nodes = "nutscope_clustersettings_rackable_unit_nodes"
    assert f'{units}{{{CLUSTER},model="EXAMPLE-1000"}} 2.0' in output
    assert f'{units}{{{CLUSTER},model="EXAMPLE-3000"}} 1.0' in output
    assert f'{nodes}{{{CLUSTER},model="EXAMPLE-1000"}} 3.0' in output
    assert f'{nodes}{{{CLUSTER},model="EXAMPLE-3000"}} 1.0' in output


def test_a_rackable_unit_without_nodes_is_counted_and_adds_no_node():
    units = [
        {"modelName": "EXAMPLE-1000", "nodes": [{"position": 1}, {"position": 2}]},
        {"modelName": "EXAMPLE-1000"},
    ]

    output = exposition(clustersettings.rackable_unit_metrics({CLUSTER_A: units}, NAMES))

    model = f'{{{CLUSTER},model="EXAMPLE-1000"}}'
    assert f"nutscope_clustersettings_rackable_units{model} 2.0" in output
    assert f"nutscope_clustersettings_rackable_unit_nodes{model} 2.0" in output


def test_a_cluster_without_rackable_unit_gives_no_series():
    answers = ANSWERS | {RACKABLE_UNITS: "clustersettings_empty.json"}

    output = collected(clustersettings.collect_rackable_units, FakePrismCentral(answers))

    assert "nutscope_clustersettings_rackable_units{" not in output
    assert "nutscope_clustersettings_rackable_unit_nodes{" not in output


def test_controller_vms_are_counted():
    output = collected(clustersettings.collect_cvms, FakePrismCentral(ANSWERS))

    assert f"nutscope_clustersettings_cvms{{{CLUSTER}}} 3.0" in output


def test_the_memory_of_the_controller_vms_is_added_and_not_converted():
    output = collected(clustersettings.collect_cvms, FakePrismCentral(ANSWERS))

    # 48 + 48 + 32 GiB, written in bytes in the fixture
    assert f"nutscope_clustersettings_cvm_memory_bytes{{{CLUSTER}}} 1.37438953472e+11" in output
    assert f"nutscope_clustersettings_cvm_vcpus{{{CLUSTER}}} 32.0" in output


def test_the_smallest_and_largest_controller_vm_show_unequal_sizes():
    output = collected(clustersettings.collect_cvms, FakePrismCentral(ANSWERS))

    memory = "nutscope_clustersettings_cvm_memory"
    assert f"{memory}_smallest_bytes{{{CLUSTER}}} 3.4359738368e+10" in output
    assert f"{memory}_largest_bytes{{{CLUSTER}}} 5.1539607552e+10" in output
    assert f"nutscope_clustersettings_cvm_vcpus_smallest{{{CLUSTER}}} 8.0" in output
    assert f"nutscope_clustersettings_cvm_vcpus_largest{{{CLUSTER}}} 12.0" in output


def test_a_cluster_without_controller_vm_counts_0_and_has_no_size():
    answers = ANSWERS | {CVMS: "clustersettings_empty.json"}

    output = collected(clustersettings.collect_cvms, FakePrismCentral(answers))

    assert f"nutscope_clustersettings_cvms{{{CLUSTER}}} 0.0" in output
    assert not [
        line for line in output.splitlines() if line.startswith("nutscope_clustersettings_cvm_")
    ]


def test_a_controller_vm_without_memory_or_vcpus_is_counted_and_left_out_of_the_sizes():
    cvms = [{"memorySizeBytes": 34359738368, "numVcpus": 8}, {"name": "cvm-02"}]

    output = exposition(clustersettings.cvm_metrics({CLUSTER_A: cvms}, NAMES))

    assert f"nutscope_clustersettings_cvms{{{CLUSTER}}} 2.0" in output
    memory = "nutscope_clustersettings_cvm_memory"
    assert f"{memory}_bytes{{{CLUSTER}}} 3.4359738368e+10" in output
    assert f"{memory}_smallest_bytes{{{CLUSTER}}} 3.4359738368e+10" in output
    assert f"{memory}_largest_bytes{{{CLUSTER}}} 3.4359738368e+10" in output
    assert f"nutscope_clustersettings_cvm_vcpus{{{CLUSTER}}} 8.0" in output
    assert f"nutscope_clustersettings_cvm_vcpus_smallest{{{CLUSTER}}} 8.0" in output
    assert f"nutscope_clustersettings_cvm_vcpus_largest{{{CLUSTER}}} 8.0" in output


def test_no_serial_number_address_or_name_of_a_person_becomes_a_label():
    output = "".join(collected(collect, FakePrismCentral(ANSWERS)) for collect in COLLECTORS)

    for private in ("EXBA", "192.0.2.", "snmp-user", "trap-0", "syslog-0", "cvm-0"):
        assert private not in output


@pytest.mark.parametrize("collect", COLLECTORS)
def test_one_request_for_the_clusters_and_one_per_aos_cluster(collect: Callable):
    server = FakePrismCentral(ANSWERS)

    collected(collect, server)

    assert len(server.asked) == 2


@pytest.mark.parametrize("collect", COLLECTORS)
def test_prism_central_itself_is_never_asked(collect: Callable):
    server = FakePrismCentral(ANSWERS)

    collected(collect, server)

    assert not [path for path in server.asked if PRISM_CENTRAL in path]


@pytest.mark.parametrize("collect", COLLECTORS)
def test_without_aos_cluster_nothing_more_is_asked(collect: Callable):
    server = FakePrismCentral(ANSWERS | {CLUSTERS: "clustersettings_empty.json"})

    output = collected(collect, server)

    assert len(server.asked) == 1
    assert "{cluster=" not in output


@pytest.mark.parametrize(("collect", "path"), COLLECTORS.items())
def test_a_refusal_fails_the_collector(collect: Callable, path: str):
    with pytest.raises(RequestFailed):
        collected(collect, FakePrismCentral(ANSWERS | {path: 403}))
