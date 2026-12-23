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
