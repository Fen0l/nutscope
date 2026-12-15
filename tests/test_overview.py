import json
import re
from pathlib import Path

from prometheus_client import generate_latest

from helpers import EVERYTHING, FakePrismCentral
from nutscope.app import Snapshot, build_registry, refresh

REPO = Path(__file__).resolve().parent.parent
DASHBOARD = REPO / "dashboards/overview.json"


def scrape() -> str:
    snapshot = Snapshot()
    snapshot.metrics["pc"] = refresh(FakePrismCentral(EVERYTHING).client())
    return generate_latest(build_registry(snapshot)).decode()


def queries() -> list[tuple[str, str]]:
    panels = json.loads(DASHBOARD.read_text())["panels"]
    return [(panel["title"], target["expr"]) for panel in panels for target in panel["targets"]]


def test_the_dashboard_uses_only_metrics_that_the_exporter_exposes():
    exposed = set(re.findall(r"^(?:# TYPE )?(nutscope_\w+)", scrape(), re.M))
    used = set(re.findall(r"nutscope_\w+", DASHBOARD.read_text()))

    assert used, "the dashboard uses no metric"
    assert used <= exposed


def test_every_query_on_a_metric_with_a_cluster_filters_by_cluster():
    per_cluster = set(re.findall(r"^(nutscope_\w+)\{[^}]*\bcluster=", scrape(), re.M))
    assert "nutscope_capacity_cluster_nodes" in per_cluster

    for title, expr in queries():
        for found in re.finditer(r"nutscope_\w+", expr):
            if found.group() in per_cluster:
                after = expr[found.end() :]
                assert after.startswith('{pc=~"$pc",cluster=~"$cluster"'), (
                    f"{title}: {found.group()}"
                )
