import base64
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 30
PAGE_SIZE = 100
MAX_PAGES = 200
SESSION_COOKIE = re.compile(r"NTNX_SESSION_ID=[^;,\s]+")


class CredentialRejected(Exception):
    pass


class RequestFailed(Exception):
    def __init__(self, message: str, status: int | None = None, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes
    seconds: float

    def json(self) -> dict:
        try:
            parsed = json.loads(self.body)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def error_code(self) -> str:
        data = self.json().get("data")
        errors = data.get("error") if isinstance(data, dict) else None
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            return str(errors[0].get("code") or "")
        return ""


Send = Callable[[urllib.request.Request], Reply]


class Client:
    def __init__(
        self,
        host: str,
        credential: dict[str, str],
        port: int = 9440,
        send: Send | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = f"https://{host}:{port}"
        self.lists: dict[tuple[str, str, str, str], list[dict]] = {}
        self.rejected = False
        self._credential = credential
        self._send = send or https_sender()
        self._sleep = sleep
        self._has_sent = False
        self._session = ""
        self.sent = 0

    def get(self, path: str) -> Reply:
        if self.rejected:
            raise CredentialRejected("the credential was rejected earlier, nothing was sent")
        if self._has_sent:
            self._sleep(PAUSE_SECONDS)
        self._has_sent = True

        with_session = bool(self._session)
        reply = self.send(path)
        if reply.status == 401 and with_session:
            # The session ended, the credential was not refused: present it once.
            self._session = ""
            self._sleep(PAUSE_SECONDS)
            reply = self.send(path)
        if reply.status == 401:
            self.rejected = True
            raise CredentialRejected("Prism Central answered 401")
        return reply

    # Prism Central writes an audit entry each time a credential signs in. The session it
    # hands out is sent in place of the credential, so one entry is written, not one per
    # request.
    def send(self, path: str) -> Reply:
        self.sent += 1
        reply = self._send(self.request(path))
        session = SESSION_COOKIE.search(reply.headers.get("set-cookie", ""))
        if session and reply.status == 200:
            self._session = session.group()
        return reply

    def read_one(self, path: str) -> dict:
        reply = self.get(path)
        if reply.status != 200:
            raise RequestFailed(f"{path} answered {reply.status}", reply.status, reply.error_code())
        return reply.json().get("data") or {}

    def read_list(
        self, path: str, filter: str = "", select: str = "", query: str = ""
    ) -> list[dict]:
        if self.rejected:
            raise CredentialRejected("the credential was rejected earlier, nothing was sent")
        asked = (path, filter, select, query)
        if asked not in self.lists:
            self.lists[asked] = self.read_pages(path, filter, select, query)
        return self.lists[asked]

    def forget(self) -> None:
        self.lists = {}

    def read_pages(self, path: str, filter: str, select: str, query: str) -> list[dict]:
        chosen = f"&$filter={urllib.parse.quote(filter)}" if filter else ""
        chosen += f"&$select={urllib.parse.quote(select)}" if select else ""
        chosen += f"&{query}" if query else ""
        items: list[dict] = []
        for page in range(MAX_PAGES):
            reply = self.get(f"{path}?$page={page}&$limit={PAGE_SIZE}{chosen}")
            if reply.status != 200:
                raise RequestFailed(
                    f"{path} answered {reply.status}", reply.status, reply.error_code()
                )
            answer = reply.json()
            page_items = answer.get("data") or []
            total = (answer.get("metadata") or {}).get("totalAvailableResults", 0)
            items += page_items
            if len(items) >= total or not page_items:
                return items
        raise RequestFailed(f"{path} has more than {MAX_PAGES} pages")

    def request(self, path: str) -> urllib.request.Request:
        signed = {"Cookie": self._session} if self._session else self._credential
        headers = {"Accept": "application/json"} | signed
        return urllib.request.Request(self.base_url + path, headers=headers, method="GET")


def api_key(key: str) -> dict[str, str]:
    return {"X-ntnx-api-key": key}


def basic(username: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs) -> None:
        return None


def https_sender(ca_file: str | None = None, insecure: bool = False) -> Send:
    context = ssl.create_default_context(cafile=ca_file)
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context))

    def send(request: urllib.request.Request) -> Reply:
        started = time.monotonic()
        try:
            with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                status, headers, body = response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            status, headers, body = error.code, error.headers, error.read()
        lower_case = {name.lower(): value for name, value in headers.items()}
        cookies = headers.get_all("Set-Cookie")
        if cookies:
            lower_case["set-cookie"] = ", ".join(cookies)
        return Reply(status, lower_case, body, time.monotonic() - started)

    return send
