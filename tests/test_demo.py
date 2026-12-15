import json
import sys
import urllib.request
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "demo"))

import prism_central

from nutscope.app import refresh
from nutscope.prism import Client

NOON = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
HOSTS = "/api/clustermgmt/v4.2/config/hosts"
CLUSTER_STATS = "/api/clustermgmt/v4.2/stats/clusters/00000000-0000-4000-8000-00000000000a"
TASKS = "/api/prism/v4.2/config/tasks"


def body(selector: str, now: datetime = NOON) -> dict:
    reply = prism_central.answer(selector, now)
    assert reply.status == 200
    return reply.json()


def test_every_collector_reads_the_demo_data() -> None:
    asked: list[str] = []

    def send(request: urllib.request.Request):
        asked.append(request.get_method())
        return prism_central.send(request)

    client = Client("demo.example.com", {}, send=send, sleep=lambda seconds: None)
    metrics = refresh(client)
    success = next(m for m in metrics if m.name == "nutscope_collector_success")
    failing = [s.labels["collector"] for s in success.samples if s.value != 1]
    assert failing == [], (
        "copy the answers these collectors read into demo/data, see demo/README.md"
    )
    assert set(asked) == {"GET"}


def test_a_path_without_a_file_gets_a_404() -> None:
    assert prism_central.answer("/api/nothing/v4.0/here", NOON).status == 404


def test_nothing_outside_the_data_folder_is_read() -> None:
    assert prism_central.answer("/../prism_central.py", NOON).status == 404
    assert prism_central.answer("/api/../../run", NOON).status == 404


def test_dates_move_by_the_days_since_the_reference_day() -> None:
    text = '{"a": "2026-01-31T10:53:00Z", "b": "2026-01-01T00:00:00+02:00", "c": "2026-01-31"}'
    moved = json.loads(prism_central.move_dates(text, date(2026, 2, 2)))
    assert moved == {
        "a": "2026-02-02T10:53:00Z",
        "b": "2026-01-03T00:00:00+02:00",
        "c": "2026-01-31",
    }


def test_the_same_time_gives_the_same_answer() -> None:
    assert body(CLUSTER_STATS) == body(CLUSTER_STATS)


def test_load_figures_move_with_the_clock_and_capacities_do_not() -> None:
    first = body(CLUSTER_STATS)["data"]
    later = body(CLUSTER_STATS, NOON.replace(hour=13))["data"]
    assert first["hypervisorCpuUsagePpm"] != later["hypervisorCpuUsagePpm"]
    assert first["storageCapacityBytes"] == later["storageCapacityBytes"]


def test_a_load_figure_stays_within_the_wave_and_a_share_below_one_million() -> None:
    stats = {
        "controllerNumIops": [{"value": 400}],
        "hypervisorCpuUsagePpm": [{"value": 900_000}],
        "storageCapacityBytes": [{"value": 1000}],
        "stats": [{"memoryUsagePpm": 500_000, "isOn": True}],
    }
    prism_central.scale_load(stats, 1.25)
    assert stats == {
        "controllerNumIops": [{"value": 500}],
        "hypervisorCpuUsagePpm": [{"value": 1_000_000}],
        "storageCapacityBytes": [{"value": 1000}],
        "stats": [{"memoryUsagePpm": 625_000, "isOn": True}],
    }
    for hour in range(24):
        factor = prism_central.wave(HOSTS, NOON.replace(hour=hour))
        assert 0.75 <= factor <= 1.25


def test_a_list_of_tasks_holds_only_the_status_asked_for() -> None:
    query = "?$page=0&$limit=100&$filter=status%20eq%20Prism.Config.TaskStatus%27RUNNING%27"
    running = body(TASKS + query)
    assert {task["status"] for task in running["data"]} == {"RUNNING"}
    assert running["metadata"]["totalAvailableResults"] == len(running["data"])
    queued = body(TASKS + query.replace("RUNNING", "QUEUED"))
    assert queued["data"] == []
