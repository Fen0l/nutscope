import json
import math
import re
import urllib.parse
import urllib.request
import zlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from nutscope.prism import Reply

DATA = Path(__file__).parent / "data"
REFERENCE_DAY = date(2026, 1, 31)
WAVE_HOURS = 6
WAVE_SHARE = 0.25
LOAD_NAMES = ("Usage", "Iops", "Latency", "Bandwidth")
ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})(?=T\d{2}:\d{2})")
TASK_STATUS = re.compile(r"TaskStatus'(\w+)'")


def send(request: urllib.request.Request) -> Reply:
    return answer(request.selector, datetime.now(UTC))


def answer(selector: str, now: datetime) -> Reply:
    path, _, query = selector.partition("?")
    file = DATA / (path.lstrip("/") + ".json")
    if DATA not in file.resolve().parents or not file.is_file():
        return Reply(404, {}, b"{}", 0.0)
    text = move_dates(file.read_text(), now.date())
    body = json.loads(text)
    if "/stats/" in path:
        scale_load(body, wave(path, now))
    status = TASK_STATUS.search(urllib.parse.unquote(query))
    if status:
        keep_status(body, status.group(1))
    return Reply(200, {}, json.dumps(body).encode(), 0.0)


def move_dates(text: str, today: date) -> str:
    days = timedelta(days=(today - REFERENCE_DAY).days)

    def moved(match: re.Match) -> str:
        return (date.fromisoformat(match.group(1)) + days).isoformat()

    return ISO_DATE.sub(moved, text)


def wave(path: str, now: datetime) -> float:
    start = zlib.crc32(path.encode()) / 2**32
    turns = now.timestamp() / (WAVE_HOURS * 3600) + start
    return 1 + WAVE_SHARE * math.sin(2 * math.pi * turns)


def scale_load(node: object, factor: float, name: str = "") -> None:
    if isinstance(node, list):
        for item in node:
            scale_load(item, factor, name)
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        field = name if key == "value" else key
        if isinstance(value, dict | list):
            scale_load(value, factor, field)
        elif is_number(value) and any(part in field for part in LOAD_NAMES):
            scaled = round(value * factor)
            node[key] = min(scaled, 1_000_000) if field.endswith("Ppm") else scaled


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def keep_status(body: dict, status: str) -> None:
    items = [item for item in body.get("data") or [] if item.get("status") == status]
    body["data"] = items
    body["metadata"] = {"totalAvailableResults": len(items)}
