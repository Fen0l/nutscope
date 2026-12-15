import json
import urllib.error
import urllib.request

from nutscope.prism import Client, Reply, api_key
from nutscope.probe import ENDPOINTS, describe, run


def reply(status: int, body: dict | None = None, headers: dict | None = None) -> Reply:
    return Reply(status, headers or {}, json.dumps(body or {}).encode(), 0.25)


def client_answering(*answers: Reply | Exception) -> tuple[Client, list[str]]:
    remaining = list(answers)
    asked: list[str] = []

    def send(request: urllib.request.Request) -> Reply:
        asked.append(request.selector)
        answer = remaining.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return Client("pc.example.com", api_key("k3y"), send=send, sleep=lambda s: None), asked


def test_a_list_is_described_by_its_count_and_field_names_only():
    body = {
        "data": [{"extId": "0005a1b2", "name": "prod-cluster", "expiryDate": "2027-01-01"}],
        "metadata": {"totalAvailableResults": 12},
    }

    described = describe("/api/x", reply(200, body, {"x-api-ratelimit-limit": "3"}))

    assert described == {
        "path": "/api/x",
        "status": 200,
        "seconds": 0.25,
        "total": 12,
        "data": "list",
        "fields": ["expiryDate", "extId", "name"],
        "rate_limit": {"x-api-ratelimit-limit": "3"},
    }
    assert "prod-cluster" not in json.dumps(described)


def test_a_single_object_is_described_by_its_field_names():
    described = describe("/api/x", reply(200, {"data": {"version": "3.1", "isAutoInventory": 1}}))

    assert described["data"] == "dict"
    assert described["fields"] == ["isAutoInventory", "version"]


def test_an_answer_without_data_is_described_as_empty():
    described = describe("/api/x", reply(200, {"metadata": {"totalAvailableResults": 0}}))

    assert described["total"] == 0
    assert described["data"] == "NoneType"
    assert described["fields"] == []


def test_paths_are_asked_once_each_and_in_order():
    client, asked = client_answering(reply(200), reply(200), reply(200))

    results = run(client, ("/api/a", "/api/b", "/api/c"))

    assert asked == ["/api/a", "/api/b", "/api/c"]
    assert [result["status"] for result in results] == [200, 200, 200]


def test_a_401_ends_the_run_at_once():
    client, asked = client_answering(reply(401), reply(200))

    results = run(client, ("/api/a", "/api/b"))

    assert asked == ["/api/a"]
    assert results == [{"path": "/api/a", "status": 401}]


def test_a_403_is_recorded_and_the_run_carries_on():
    client, asked = client_answering(reply(403), reply(200))

    results = run(client, ("/api/a", "/api/b"))

    assert asked == ["/api/a", "/api/b"]
    assert [result["status"] for result in results] == [403, 200]


def test_a_429_ends_the_run():
    client, asked = client_answering(reply(429), reply(200))

    results = run(client, ("/api/a", "/api/b"))

    assert asked == ["/api/a"]
    assert results[-1]["status"] == 429


def test_a_network_error_ends_the_run():
    client, asked = client_answering(TimeoutError(), reply(200))

    results = run(client, ("/api/a", "/api/b"))

    assert asked == ["/api/a"]
    assert results == [{"path": "/api/a", "error": "TimeoutError"}]


def test_the_endpoint_list_is_static_and_needs_no_identifier():
    assert len(set(ENDPOINTS)) == len(ENDPOINTS) == 29
    assert all(path.startswith("/api/") and "{" not in path for path in ENDPOINTS)
    assert not any("credentials" in path for path in ENDPOINTS)


def test_a_wrapped_network_error_is_named_by_its_cause():
    refused = urllib.error.URLError(ConnectionRefusedError())
    client, _asked = client_answering(refused)

    assert run(client, ("/api/a",)) == [{"path": "/api/a", "error": "ConnectionRefusedError"}]


def test_progress_is_printed_as_each_answer_arrives(capsys):
    client, _asked = client_answering(reply(200), reply(403))

    run(client, ("/api/a", "/api/b"))

    assert capsys.readouterr().err == "[1/2] 200 /api/a\n[2/2] 403 /api/b\n"
