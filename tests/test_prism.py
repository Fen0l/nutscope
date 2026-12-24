import base64
import http.server
import inspect
import ssl
import threading
import urllib.request

import pytest

from helpers import page
from nutscope import prism
from nutscope.prism import (
    PAUSE_SECONDS,
    Client,
    CredentialRejected,
    NoRedirect,
    Reply,
    RequestFailed,
    api_key,
    basic,
    https_sender,
)


class FakePrismCentral:
    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request) -> Reply:
        self.requests.append(request)
        return Reply(self.statuses.pop(0), {}, b"{}", 0.0)


def client_for(server: FakePrismCentral, pauses: list[float] | None = None) -> Client:
    sleep = pauses.append if pauses is not None else lambda seconds: None
    return Client("pc.example.com", basic("viewer", "secret"), send=server, sleep=sleep)


def test_every_request_is_a_get_without_a_body():
    server = FakePrismCentral(200)

    client_for(server).get("/api/x")

    request = server.requests[0]
    assert request.get_method() == "GET"
    assert request.data is None
    assert request.full_url == "https://pc.example.com:9440/api/x"


def test_the_module_names_no_other_method():
    source = inspect.getsource(prism)

    assert not any(method in source for method in ("POST", "PUT", "PATCH", "DELETE"))


def test_after_a_401_nothing_is_sent_again():
    server = FakePrismCentral(401, 200)
    client = client_for(server)

    with pytest.raises(CredentialRejected):
        client.get("/api/x")
    with pytest.raises(CredentialRejected):
        client.get("/api/y")

    assert len(server.requests) == 1
    assert client.rejected


def test_a_403_is_one_endpoint_refusing_and_the_next_request_goes_out():
    server = FakePrismCentral(403, 200)
    client = client_for(server)

    assert client.get("/api/x").status == 403
    assert client.get("/api/y").status == 200
    assert not client.rejected


def test_a_redirect_is_never_followed():
    assert NoRedirect().redirect_request("any", "arguments") is None


def test_there_is_a_pause_between_requests_and_none_before_the_first():
    pauses: list[float] = []
    client = client_for(FakePrismCentral(200, 200, 200), pauses)

    client.get("/api/x")
    assert pauses == []

    client.get("/api/y")
    client.get("/api/z")
    assert pauses == [PAUSE_SECONDS, PAUSE_SECONDS]


def test_the_credential_travels_as_http_basic():
    server = FakePrismCentral(200)

    client_for(server).get("/api/x")

    sent = server.requests[0].get_header("Authorization")
    assert base64.b64decode(sent.removeprefix("Basic ")) == b"viewer:secret"


def test_an_api_key_travels_in_its_own_header_and_a_401_on_it_is_final_too():
    server = FakePrismCentral(401, 200)
    client = Client("pc.example.com", api_key("k3y"), send=server, sleep=lambda seconds: None)

    with pytest.raises(CredentialRejected):
        client.get("/api/x")
    with pytest.raises(CredentialRejected):
        client.get("/api/y")

    assert len(server.requests) == 1
    assert server.requests[0].get_header("X-ntnx-api-key") == "k3y"
    assert server.requests[0].get_header("Authorization") is None


def test_a_body_that_is_not_a_json_object_reads_as_empty():
    assert Reply(502, {}, b"<html>Bad Gateway</html>", 0.0).json() == {}
    assert Reply(200, {}, b"[1, 2]", 0.0).json() == {}
    assert Reply(200, {}, b'{"data": []}', 0.0).json() == {"data": []}


def test_the_certificate_is_verified_unless_insecure_is_asked_for(monkeypatch):
    contexts = []
    monkeypatch.setattr(
        prism.urllib.request, "HTTPSHandler", lambda context: contexts.append(context)
    )
    monkeypatch.setattr(prism.urllib.request, "build_opener", lambda *handlers: None)

    https_sender()
    https_sender(insecure=True)

    verified, unverified = contexts
    assert verified.verify_mode == ssl.CERT_REQUIRED and verified.check_hostname
    assert unverified.verify_mode == ssl.CERT_NONE and not unverified.check_hostname


class CountingHandler(http.server.BaseHTTPRequestHandler):
    paths_seen: list[str] = []

    def do_GET(self) -> None:
        self.paths_seen.append(self.path)
        self.send_response(int(self.path.strip("/")))
        self.send_header("Location", "/200")
        self.send_header("X-Api-RateLimit-Limit", "3")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def local_server(monkeypatch):
    monkeypatch.setenv("no_proxy", "*")
    CountingHandler.paths_seen = []
    server = http.server.HTTPServer(("127.0.0.1", 0), CountingHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("status", [200, 302, 401, 403, 500])
def test_the_real_sender_returns_any_status_after_exactly_one_request(local_server, status):
    send = https_sender()

    reply = send(urllib.request.Request(f"{local_server}/{status}", method="GET"))

    assert reply.status == status
    assert reply.headers["x-api-ratelimit-limit"] == "3"
    assert reply.body == b"{}"
    assert CountingHandler.paths_seen == [f"/{status}"]


class Pages:
    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.asked: list[str] = []

    def __call__(self, request: urllib.request.Request) -> Reply:
        self.asked.append(request.selector)
        return self.replies.pop(0)


def list_with(pages: Pages) -> list[dict]:
    client = Client("pc.example.com", api_key("k3y"), send=pages, sleep=lambda seconds: None)
    return client.read_list("/api/x")


def test_a_list_is_read_page_after_page_until_the_total_is_there():
    pages = Pages(page([{"n": 1}, {"n": 2}], total=3), page([{"n": 3}], total=3))

    assert list_with(pages) == [{"n": 1}, {"n": 2}, {"n": 3}]
    assert pages.asked == ["/api/x?$page=0&$limit=100", "/api/x?$page=1&$limit=100"]


def test_an_empty_list_comes_without_data_and_costs_one_request():
    pages = Pages(Reply(200, {}, b'{"metadata": {"totalAvailableResults": 0}}', 0.0))

    assert list_with(pages) == []
    assert len(pages.asked) == 1


def test_a_page_that_fails_fails_the_whole_list_without_a_retry():
    pages = Pages(page([{"n": 1}], total=2), Reply(500, {}, b"{}", 0.0))

    with pytest.raises(RequestFailed, match="answered 500"):
        list_with(pages)
    assert len(pages.asked) == 2


def test_a_list_that_never_ends_is_refused(monkeypatch):
    monkeypatch.setattr(prism, "MAX_PAGES", 3)
    pages = Pages(*[page([{"n": 1}], total=1000)] * 3)

    with pytest.raises(RequestFailed, match="more than 3 pages"):
        list_with(pages)
    assert len(pages.asked) == 3


def test_a_list_can_be_read_with_a_filter():
    asked = []

    def send(request):
        asked.append(request.selector)
        return page([{"extId": "1"}], total=1)

    client = Client("pc.example.com", api_key("k3y"), send=send, sleep=lambda seconds: None)

    assert client.read_list("/api/x/v4.0/things", filter="isResolved eq false") == [{"extId": "1"}]
    assert asked == ["/api/x/v4.0/things?$page=0&$limit=100&$filter=isResolved%20eq%20false"]


def test_a_list_can_be_read_with_only_some_fields():
    asked = []

    def send(request):
        asked.append(request.selector)
        return page([{"extId": "1", "name": "a"}], total=1)

    client = Client("pc.example.com", api_key("k3y"), send=send, sleep=lambda seconds: None)

    client.read_list("/api/x/v4.0/things", select="name,cluster")
    assert asked == ["/api/x/v4.0/things?$page=0&$limit=100&$select=name%2Ccluster"]

    client.read_list("/api/x/v4.0/stats", query="$startTime=a&$endTime=b")
    assert asked[-1] == "/api/x/v4.0/stats?$page=0&$limit=100&$startTime=a&$endTime=b"


def test_a_list_is_read_once_until_it_is_forgotten():
    asked = []

    def send(request):
        asked.append(request.selector)
        return Reply(
            200, {}, b'{"data": [{"extId": "1"}], "metadata": {"totalAvailableResults": 1}}', 0
        )

    client = Client("pc.example.com", {}, send=send, sleep=lambda seconds: None)

    assert client.read_list("/api/x/v4.0/things") == client.read_list("/api/x/v4.0/things")
    assert len(asked) == 1
    client.read_list("/api/x/v4.0/things", filter="a eq 1")
    assert len(asked) == 2

    client.forget()
    client.read_list("/api/x/v4.0/things")
    assert len(asked) == 3


def test_a_list_that_failed_is_asked_again():
    asked = []

    def send(request):
        asked.append(request.selector)
        return Reply(403, {}, b"{}", 0)

    client = Client("pc.example.com", {}, send=send, sleep=lambda seconds: None)

    for _ in range(2):
        with pytest.raises(RequestFailed):
            client.read_list("/api/x/v4.0/things")
    assert len(asked) == 2


def test_a_list_that_failed_on_its_second_page_is_not_kept_by_half():
    asked = []

    def send(request):
        asked.append(request.selector)
        if "$page=0" in request.selector:
            return page([{"extId": str(n)} for n in range(100)], total=200)
        return Reply(500, {}, b"{}", 0)

    client = Client("pc.example.com", {}, send=send, sleep=lambda seconds: None)

    for _ in range(2):
        with pytest.raises(RequestFailed):
            client.read_list("/api/x/v4.0/things")
    assert len(asked) == 4


def test_after_a_401_a_list_that_was_kept_is_not_handed_out():
    answers = iter([page([{"extId": "1"}], total=1), Reply(401, {}, b"{}", 0)])
    client = Client(
        "pc.example.com", {}, send=lambda request: next(answers), sleep=lambda seconds: None
    )
    client.read_list("/api/x/v4.0/things")
    with pytest.raises(CredentialRejected):
        client.get("/api/x/v4.0/other")

    with pytest.raises(CredentialRejected):
        client.read_list("/api/x/v4.0/things")


class WithSession:
    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request) -> Reply:
        self.requests.append(request)
        headers = {"set-cookie": "NTNX_SESSION_ID=s3ss10n; Path=/; Secure; HttpOnly"}
        return Reply(self.statuses.pop(0), headers, b"{}", 0.0)


def client_with_session(server: WithSession) -> Client:
    return Client("pc.example.com", api_key("k3y"), send=server, sleep=lambda seconds: None)


def test_the_session_is_sent_in_place_of_the_credential_after_the_first_request():
    server = WithSession(200, 200)
    client = client_with_session(server)

    client.get("/a")
    client.get("/b")

    first, second = server.requests
    assert first.get_header("X-ntnx-api-key") == "k3y"
    assert first.get_header("Cookie") is None
    assert second.get_header("Cookie") == "NTNX_SESSION_ID=s3ss10n"
    assert second.get_header("X-ntnx-api-key") is None


def test_a_session_that_ended_is_not_a_rejected_credential():
    server = WithSession(200, 401, 200)
    client = client_with_session(server)

    client.get("/a")
    reply = client.get("/b")

    assert reply.status == 200
    assert client.rejected is False
    assert server.requests[2].get_header("X-ntnx-api-key") == "k3y"
    assert server.requests[2].get_header("Cookie") is None
    assert client.sent == 3


def test_a_401_on_the_credential_after_a_session_ended_is_final():
    server = WithSession(200, 401, 401)
    client = client_with_session(server)
    client.get("/a")

    with pytest.raises(CredentialRejected):
        client.get("/b")
    with pytest.raises(CredentialRejected):
        client.get("/c")

    assert len(server.requests) == 3


def test_a_401_on_the_credential_is_final_even_when_it_comes_with_a_session():
    server = WithSession(401)
    client = client_with_session(server)

    with pytest.raises(CredentialRejected):
        client.get("/a")

    assert len(server.requests) == 1
    assert client.rejected is True


def test_a_session_is_taken_only_from_an_answer_200():
    server = WithSession(500, 200)
    client = client_with_session(server)

    client.get("/a")
    client.get("/b")

    assert server.requests[1].get_header("X-ntnx-api-key") == "k3y"
    assert server.requests[1].get_header("Cookie") is None


def test_without_a_session_cookie_the_credential_is_sent_every_time():
    server = FakePrismCentral(200, 200)
    client = Client("pc.example.com", api_key("k3y"), send=server, sleep=lambda seconds: None)

    client.get("/a")
    client.get("/b")

    assert server.requests[1].get_header("X-ntnx-api-key") == "k3y"
