import pytest

from helpers import EVERYTHING, FakePrismCentral, exposition
from nutscope import files
from nutscope.prism import RequestFailed

SERVER = 'file_server="files-01"'


def collected(server: FakePrismCentral) -> str:
    return exposition(files.collect_file_servers(server.client(), {}))


def test_shares_are_counted_per_protocol_and_state():
    output = collected(FakePrismCentral(dict(EVERYTHING)))

    assert "nutscope_files_available 1.0" in output
    assert f"nutscope_files_server_info{{{SERVER}}} 1.0" in output
    assert f'nutscope_files_shares{{{SERVER},protocol="SMB",state="ONLINE"}} 2.0' in output
    assert f'nutscope_files_shares{{{SERVER},protocol="NFS",state="OFFLINE"}} 1.0' in output


def test_the_maximum_sizes_are_added_in_bytes_and_a_share_without_one_is_left_out():
    output = collected(FakePrismCentral(dict(EVERYTHING)))

    # 500 + 200 + 50 GiB
    assert f"nutscope_files_shares_max_size_bytes{{{SERVER}}} 8.05306368e+11" in output


def test_the_statistics_give_the_newest_value_and_the_latency_in_seconds():
    output = collected(FakePrismCentral(dict(EVERYTHING)))

    assert f"nutscope_files_server_latency_seconds{{{SERVER}}} 0.0015" in output
    assert f"nutscope_files_server_connections{{{SERVER}}} 42.0" in output
    assert f"nutscope_files_server_files{{{SERVER}}} 120350.0" in output


def test_the_statistics_are_asked_without_a_stat_type():
    server = FakePrismCentral(dict(EVERYTHING))

    collected(server)

    asked = [path for path in server.asked if "/stats/" in path]
    assert len(asked) == 1
    assert "$samplingInterval=300" in asked[0]
    assert "$statType" not in asked[0]


def test_one_request_for_the_list_and_two_per_file_server():
    server = FakePrismCentral(dict(EVERYTHING))

    collected(server)

    assert len(server.asked) == 3


def test_a_prism_central_without_files_is_a_figure_and_not_a_failing_collector():
    output = collected(FakePrismCentral(EVERYTHING | {files.FILE_SERVERS: 503}))

    assert "nutscope_files_available 0.0" in output
    assert "nutscope_files_server_info{" not in output


def test_another_refusal_still_fails_the_collector():
    with pytest.raises(RequestFailed):
        collected(FakePrismCentral(EVERYTHING | {files.FILE_SERVERS: 403}))


SERVER_PATH = f"{files.FILE_SERVERS}/00000000-0000-4000-8000-00000000f001"
SCHEDULES = f"{SERVER_PATH}/snapshot-schedules"
PARTNERS = f"{SERVER_PATH}/partner-servers"
DNS_RECORDS = f"{SERVER_PATH}/dns-records"
SETTINGS_PATHS = {
    SCHEDULES: "files_snapshot_schedules.json",
    PARTNERS: "files_partner_servers.json",
    DNS_RECORDS: "files_dns_records.json",
}


def settings(server: FakePrismCentral) -> str:
    return exposition(files.collect_file_server_settings(server.client(), {}))


def test_snapshot_schedules_are_counted_per_type():
    output = settings(FakePrismCentral(EVERYTHING | SETTINGS_PATHS))

    assert f'nutscope_files_snapshot_schedules{{{SERVER},type="DAILY"}} 2.0' in output
    assert f'nutscope_files_snapshot_schedules{{{SERVER},type="WEEKLY"}} 1.0' in output
    assert f'nutscope_files_snapshot_schedules{{{SERVER},type="MONTHLY"}} 1.0' in output


def test_the_snapshots_kept_at_most_are_added_per_type():
    output = settings(FakePrismCentral(EVERYTHING | SETTINGS_PATHS))

    # 7 + 14
    assert (
        f'nutscope_files_snapshot_schedules_max_retention{{{SERVER},type="DAILY"}} 21.0' in output
    )
    assert (
        f'nutscope_files_snapshot_schedules_max_retention{{{SERVER},type="WEEKLY"}} 4.0' in output
    )
    assert (
        f'nutscope_files_snapshot_schedules_max_retention{{{SERVER},type="MONTHLY"}} 3.0' in output
    )


def test_a_schedule_without_a_retention_is_counted_and_gives_no_retention_series():
    servers = [{"extId": "f1", "name": "files-01"}]

    output = exposition(
        files.file_server_settings_metrics(servers, {"f1": [{"type": "DAILY"}]}, {}, {})
    )

    assert f'nutscope_files_snapshot_schedules{{{SERVER},type="DAILY"}} 1.0' in output
    assert "nutscope_files_snapshot_schedules_max_retention{" not in output


def test_a_partner_server_shows_its_name_type_and_connection_status():
    output = settings(FakePrismCentral(EVERYTHING | SETTINGS_PATHS))

    assert (
        f'nutscope_files_partner_servers{{connection_status="OK",{SERVER},'
        'partner_server="audit-01",partner_type="NOTIFICATION"} 1.0'
    ) in output
    assert (
        f'nutscope_files_partner_servers{{connection_status="NOT_REACHABLE",{SERVER},'
        'partner_server="audit-02",partner_type="NOTIFICATION"} 1.0'
    ) in output


def test_dns_records_are_counted_as_verified_or_not_and_one_without_the_field_is_left_out():
    output = settings(FakePrismCentral(EVERYTHING | SETTINGS_PATHS))

    assert f'nutscope_files_dns_records{{{SERVER},verified="true"}} 2.0' in output
    assert f'nutscope_files_dns_records{{{SERVER},verified="false"}} 1.0' in output


def test_no_address_and_no_host_name_reaches_a_label():
    output = settings(FakePrismCentral(EVERYTHING | SETTINGS_PATHS))

    assert "192.0.2." not in output
    assert "example.com" not in output


def test_the_settings_cost_one_request_for_the_list_and_three_per_file_server():
    server = FakePrismCentral(EVERYTHING | SETTINGS_PATHS)

    settings(server)

    assert len(server.asked) == 4


def test_the_list_of_file_servers_is_read_once_for_both_collectors():
    server = FakePrismCentral(EVERYTHING | SETTINGS_PATHS)
    client = server.client()

    files.collect_file_servers(client, {})
    files.collect_file_server_settings(client, {})

    assert len(server.asked) == 6


def test_empty_lists_give_no_series():
    empty = dict.fromkeys(SETTINGS_PATHS, "files_empty.json")

    output = settings(FakePrismCentral(EVERYTHING | empty))

    assert "nutscope_files_snapshot_schedules{" not in output
    assert "nutscope_files_snapshot_schedules_max_retention{" not in output
    assert "nutscope_files_partner_servers{" not in output
    assert "nutscope_files_dns_records{" not in output


def test_the_settings_of_a_prism_central_without_files_are_nothing_and_ask_once():
    server = FakePrismCentral(EVERYTHING | SETTINGS_PATHS | {files.FILE_SERVERS: 503})

    assert files.collect_file_server_settings(server.client(), {}) == []
    assert len(server.asked) == 1


def test_a_refused_list_of_file_servers_fails_the_settings_collector():
    with pytest.raises(RequestFailed):
        settings(FakePrismCentral(EVERYTHING | SETTINGS_PATHS | {files.FILE_SERVERS: 403}))


def test_a_refused_list_of_one_file_server_fails_the_settings_collector():
    with pytest.raises(RequestFailed):
        settings(FakePrismCentral(EVERYTHING | SETTINGS_PATHS | {DNS_RECORDS: 403}))


def test_two_partner_servers_with_one_name_are_counted_and_not_a_duplicate_series():
    partner = {"name": "audit-01", "partnerType": "NOTIFICATION"}
    servers = [{"extId": "f1", "name": "files-01"}]

    output = exposition(
        files.file_server_settings_metrics(servers, {}, {"f1": [partner, dict(partner)]}, {})
    )

    assert (
        f'nutscope_files_partner_servers{{connection_status="",{SERVER},'
        'partner_server="audit-01",partner_type="NOTIFICATION"} 2.0'
    ) in output


def test_a_null_name_type_or_status_gives_an_empty_label():
    partner = {"name": None, "partnerType": None, "vendorProperties": {"connectionStatus": None}}
    servers = [{"extId": "f1", "name": "files-01"}]

    output = exposition(
        files.file_server_settings_metrics(servers, {"f1": [{"type": None}]}, {"f1": [partner]}, {})
    )

    assert f'nutscope_files_snapshot_schedules{{{SERVER},type=""}} 1.0' in output
    assert (
        f'nutscope_files_partner_servers{{connection_status="",{SERVER},'
        'partner_server="",partner_type=""} 1.0'
    ) in output
    assert "None" not in output
