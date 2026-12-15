"""Builds the website into `_site/`.
    python tools/site_catalog.py
"""

import json
import os
import re
import shutil
from collections.abc import Mapping
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TITLE_PREFIX = "Nutanix / "
GRID_COLUMNS = 24
BUILT_TIME_RANGE = {"from": "now-7d", "to": "now"}
OWNER = "Fen0l"


def flow(sizes: list[tuple[int, int]]) -> list[tuple[int, int]]:
    places = []
    x = y = line_height = 0
    for width, height in sizes:
        if x + width > GRID_COLUMNS:
            x = 0
            y += line_height
            line_height = 0
        places.append((x, y))
        x += width
        line_height = max(line_height, height)

    return places


def alert_group_text(text: str) -> str:
    parts = re.split(r"^groups:[ \t]*\n", text, maxsplit=1, flags=re.MULTILINE)

    if len(parts) != 2:
        raise ValueError("an alert file needs a `groups:` line")

    return parts[1].rstrip("\n") + "\n"


def alert_names(text: str) -> list[str]:
    return re.findall(r"^\s*- alert: (\w+)\s*$", text, flags=re.MULTILINE)


def registry(environ: Mapping[str, str] = os.environ) -> str:
    owner = environ.get("GITHUB_REPOSITORY_OWNER") or OWNER

    return "ghcr.io/" + owner.lower()


def source(environ: Mapping[str, str] = os.environ) -> str:
    return "https://github.com/" + (environ.get("GITHUB_REPOSITORY") or f"{OWNER}/nutscope")


def area(key: str, dashboard: dict, repo: Path) -> dict:
    alert_file = repo / "alerts" / f"{key}.yaml"
    alert_text = alert_file.read_text() if alert_file.exists() else ""
    variables = [variable["name"] for variable in dashboard["templating"]["list"]]

    return {
        "key": key,
        "title": dashboard["title"].removeprefix(TITLE_PREFIX),
        "panels": dashboard["panels"],
        "uses_cluster": "cluster" in variables,
        "uses_vm": "vm" in variables,
        "alert_names": alert_names(alert_text),
        "alert_text": alert_group_text(alert_text) if alert_text else "",
        "screenshot": (repo / "site" / "screenshots" / f"{key}.png").is_file(),
    }


def catalog(repo: Path) -> dict:
    dashboards = {
        path.stem: json.loads(path.read_text())
        for path in sorted((repo / "dashboards").glob("*.json"))
    }
    variables: dict[str, dict] = {}
    for dashboard in dashboards.values():
        for variable in dashboard["templating"]["list"]:
            variables.setdefault(variable["name"], variable)

    first = next(iter(dashboards.values()))

    # dump
    # print(dashboards.items())
    return {
        "areas": [area(key, dashboard, repo) for key, dashboard in dashboards.items()],
        "variables": variables,
        "settings": {
            "time": BUILT_TIME_RANGE,
            "refresh": first["refresh"],
            "tags": first["tags"],
            "schemaVersion": first["schemaVersion"],
        },
        "exporter_alert_text": alert_group_text((repo / "alerts" / "exporter.yaml").read_text()),
        "registry": registry(),
        "source": source(),
    }


def build(repo: Path, out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(repo / "site", out)
    shutil.copytree(repo / "dashboards", out / "dashboards")
    shutil.copytree(repo / "alerts", out / "alerts")
    (out / "catalog.json").write_text(json.dumps(catalog(repo)))


if __name__ == "__main__":
    build(REPO, REPO / "_site")
    print(f"website written to {REPO / '_site'}")
