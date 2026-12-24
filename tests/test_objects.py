import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from helpers import EVERYTHING, NAMES, FakePrismCentral, exposition
from nutscope import objects
from nutscope.prism import CredentialRejected, RequestFailed
from site_catalog import flow

REPO = Path(__file__).parent.parent
NOON = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
STORE_1 = "00000000-0000-4000-8000-0000000b5001"
STORE_2 = "00000000-0000-4000-8000-0000000b5002"
STATISTICS = {
    "nutscope_objects_store_requests_per_second",
    "nutscope_objects_store_object_operations_per_second",
    "nutscope_objects_store_inbound_bytes_per_second",
    "nutscope_objects_store_outbound_bytes_per_second",
    "nutscope_objects_store_get_time_to_first_byte_seconds",
}
OBJECTS = {objects.OBJECT_STORES: "objects_object_stores.json"}
CLUSTER = 'cluster="cluster-a",cluster_ext_id="00000000-0000-4000-8000-00000000000a"'
FIRST = f'{CLUSTER},object_store="store-01"'
SECOND = f'{CLUSTER},object_store="store-02"'


def prism_central(changes: dict[str, str | int] | None = None) -> FakePrismCentral:
    return FakePrismCentral(EVERYTHING | OBJECTS | (changes or {}))


def collected(server: FakePrismCentral) -> str:
    return exposition(objects.collect_object_stores(server.client(), NAMES))


def test_every_object_store_is_counted_and_shown_with_its_state_and_version():
    output = collected(prism_central())

    assert "nutscope_objects_stores 2.0" in output
    available = f'{FIRST},state="OBJECT_STORE_AVAILABLE",version="5.2"'
    failed = f'{SECOND},state="OBJECT_STORE_OPERATION_FAILED",version="5.2"'
    assert f"nutscope_objects_store_info{{{available}}} 1.0" in output
    assert f"nutscope_objects_store_info{{{failed}}} 1.0" in output


def test_the_capacity_is_given_in_bytes():
    output = collected(prism_central())

    # 500 GiB and 200 GiB
    assert f"nutscope_objects_store_capacity_bytes{{{FIRST}}} 5.36870912e+11" in output
    assert f"nutscope_objects_store_capacity_bytes{{{SECOND}}} 2.147483648e+11" in output
    assert f"nutscope_objects_store_worker_nodes{{{FIRST}}} 3.0" in output


def test_usage_buckets_and_objects_come_from_the_list_as_they_are():
    output = collected(prism_central())

    # 120 GiB
    assert f"nutscope_objects_store_usage_bytes{{{FIRST}}} 1.2884901888e+11" in output
    assert f"nutscope_objects_store_buckets{{{FIRST}}} 12.0" in output
    assert f"nutscope_objects_store_objects{{{FIRST}}} 250000.0" in output


def test_a_store_without_usage_figures_gives_no_usage_series():
    output = collected(prism_central())

    assert f"nutscope_objects_store_usage_bytes{{{SECOND}}}" not in output
    assert f"nutscope_objects_store_buckets{{{SECOND}}}" not in output
    assert f"nutscope_objects_store_objects{{{SECOND}}}" not in output


def test_the_list_is_asked_with_a_page_because_a_limit_alone_is_refused():
    server = prism_central()

    collected(server)

    assert server.asked[0] == f"{objects.OBJECT_STORES}?$page=0&$limit=100"


def test_one_request_whatever_the_number_of_stores():
    server = prism_central()

    collected(server)

    assert len(server.asked) == 1
    assert not any("/stats/" in path for path in server.asked)


def test_an_empty_list_gives_zero_stores_and_one_request():
    server = prism_central({objects.OBJECT_STORES: "objects_empty.json"})

    output = collected(server)

    assert "nutscope_objects_stores 0.0" in output
    assert "nutscope_objects_store_info{" not in output
    assert len(server.asked) == 1


def test_no_address_domain_or_error_text_becomes_a_label():
    output = collected(prism_central())

    assert "192.0.2." not in output
    assert "example.com" not in output
    assert "operation failed" not in output
    assert STORE_1 not in output


def test_a_cluster_without_a_known_name_keeps_its_identifier():
    output = exposition(objects.collect_object_stores(prism_central().client(), {}))

    cluster = "00000000-0000-4000-8000-00000000000a"
    assert f'cluster="{cluster}",cluster_ext_id="{cluster}",object_store="store-01"' in output


def test_a_refused_list_fails_the_collector():
    with pytest.raises(RequestFailed) as refused:
        collected(prism_central({objects.OBJECT_STORES: 500}))

    assert refused.value.status == 500


def test_a_rejected_credential_is_not_hidden():
    server = prism_central({objects.OBJECT_STORES: 401})

    with pytest.raises(CredentialRejected):
        collected(server)

    assert len(server.asked) == 1


def statistics(server: FakePrismCentral) -> str:
    return exposition(objects.collect_store_statistics(server.client(), NAMES, lambda: NOON))


def requests(store: str, method: str) -> str:
    labels = f'{CLUSTER},method="{method}",object_store="{store}"'
    return f"nutscope_objects_store_requests_per_second{{{labels}}}"


def test_requests_per_second_are_the_newest_sample_of_each_method():
    output = statistics(prism_central())

    assert f"{requests('store-01', 'GET')} 2.5" in output
    assert f"{requests('store-01', 'PUT')} 0.5" in output
    assert f"{requests('store-01', 'HEAD')} 12.5" in output
    assert f"{requests('store-01', 'DELETE')} 0.125" in output
    assert f"{requests('store-01', 'POST')} 0.0" in output


def test_operations_and_traffic_are_the_newest_sample():
    output = statistics(prism_central())

    assert f"nutscope_objects_store_object_operations_per_second{{{FIRST}}} 15.5" in output
    assert f"nutscope_objects_store_inbound_bytes_per_second{{{FIRST}}} 50000.5" in output
    assert f"nutscope_objects_store_outbound_bytes_per_second{{{FIRST}}} 80000.25" in output


def test_the_time_to_first_byte_is_given_in_seconds():
    output = statistics(prism_central())

    # 2.5 milliseconds
    assert f"nutscope_objects_store_get_time_to_first_byte_seconds{{{FIRST}}} 0.0025" in output


def test_the_statistics_are_asked_once_per_store_and_without_a_stat_type():
    server = prism_central()

    statistics(server)

    asked = [path for path in server.asked if "/stats/" in path]
    assert [path.split("?")[0] for path in asked] == [
        objects.stats_path(STORE_1),
        objects.stats_path(STORE_2),
    ]
    assert len(server.asked) == 3
    for path in asked:
        assert "$startTime=2026-01-01T11%3A30%3A00%2B00%3A00" in path
        assert "$endTime=2026-01-01T12%3A00%3A00%2B00%3A00" in path
        assert "$samplingInterval=300" in path
        assert "$statType" not in path


def test_objects_buckets_and_usage_of_the_statistics_are_not_exposed():
    output = statistics(prism_central())

    assert set(re.findall(r"^# TYPE (nutscope_\w+)", output, re.M)) == STATISTICS
    assert "count" not in output
    assert "usage" not in output


def test_a_store_without_statistics_fields_gives_no_series():
    output = statistics(prism_central())

    assert 'object_store="store-01"' in output
    assert 'object_store="store-02"' not in output


def test_a_field_without_a_sample_gives_no_series():
    answer = {"getRequestsPerSecond": [], "putRequestsPerSecond": [{"value": 3}]}

    output = exposition(objects.store_statistic_metrics([(["c", "c-id", "store"], answer)]))

    assert "nutscope_objects_store_requests_per_second{" not in output


def test_a_store_without_identifier_or_name_is_not_asked_for_statistics():
    stores = [
        {"name": "store-03", "clusterExtId": "00000000-0000-4000-8000-00000000000a"},
        {"extId": "00000000-0000-4000-8000-0000000b5004"},
    ]
    asked = []

    class Listed:
        def read_list(self, path: str) -> list[dict]:
            return stores

        def read_one(self, path: str) -> dict:
            asked.append(path)
            return {}

    output = exposition(objects.collect_store_statistics(Listed(), NAMES))

    assert asked == []
    assert "{" not in output


def test_a_store_without_identifier_is_counted_but_not_shown():
    stores = [{"name": "store-03", "state": "OBJECT_STORE_AVAILABLE", "numWorkerNodes": 3}]

    output = exposition(
        [objects.stores_metric(len(stores)), *objects.object_store_metrics(stores, NAMES)]
    )

    assert "nutscope_objects_stores 1.0" in output
    assert "store-03" not in output


def test_no_store_gives_no_statistics_request():
    server = prism_central({objects.OBJECT_STORES: "objects_empty.json"})

    output = statistics(server)

    assert len(server.asked) == 1
    assert "nutscope_objects_store_requests_per_second{" not in output


def test_refused_statistics_fail_the_collector():
    with pytest.raises(RequestFailed) as refused:
        statistics(prism_central({objects.stats_path(STORE_1): 500}))

    assert refused.value.status == 500


def test_no_identifier_of_a_store_becomes_a_label_of_the_statistics():
    output = statistics(prism_central())

    assert STORE_1 not in output
    assert STORE_2 not in output


def test_the_dashboard_uses_every_metric_and_only_these():
    exposed = set(re.findall(r"^# TYPE (nutscope_\w+)", collected(prism_central()), re.M))
    dashboard = (REPO / "dashboards/objects.json").read_text()

    assert set(re.findall(r"nutscope_objects_\w+", dashboard)) == exposed | STATISTICS


def test_every_query_of_the_dashboard_about_a_store_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/objects.json").read_text())

    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            assert 'pc=~"$pc"' in target["expr"], panel["title"]
            metrics = re.findall(r"nutscope_objects_store_\w+", target["expr"])
            assert target["expr"].count('{pc=~"$pc",cluster=~"$cluster"') == len(metrics), panel[
                "title"
            ]


def test_the_dashboard_keeps_the_layout_of_the_other_dashboards():
    dashboard = json.loads((REPO / "dashboards/objects.json").read_text())

    grid = [panel["gridPos"] for panel in dashboard["panels"]]
    assert flow([(place["w"], place["h"]) for place in grid]) == [
        (place["x"], place["y"]) for place in grid
    ]
    assert all(panel["type"] != "row" for panel in dashboard["panels"])
