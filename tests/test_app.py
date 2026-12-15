import http.client
import json
import re
from pathlib import Path

from prometheus_client import generate_latest
from prometheus_client.core import GaugeMetricFamily

from helpers import CLUSTERS, ENTITIES, EVERYTHING, SUMMARIES, FakePrismCentral, exposition
from nutscope import __version__
from nutscope.__main__ import DEFAULT_PORT, parse_args
from nutscope.app import Snapshot, build_registry, labelled, refresh

REPO = Path(__file__).resolve().parent.parent


def scrape(server: FakePrismCentral, refreshes: int = 1) -> str:
    client = server.client()
    snapshot = Snapshot()
    for _ in range(refreshes):
        snapshot.metrics["pc"] = refresh(client)
    return generate_latest(build_registry(snapshot)).decode()


def test_registry_exposes_the_build_version():
    output = generate_latest(build_registry(Snapshot())).decode()

    assert f'nutscope_build_info{{version="{__version__}"}} 1.0' in output


def test_defaults_listen_on_localhost_only():
    args = parse_args([])

    assert args.address == "127.0.0.1"
    assert args.port == DEFAULT_PORT


def test_a_refresh_publishes_the_collectors_and_their_state():
    output = scrape(FakePrismCentral(EVERYTHING))

    assert "nutscope_lcm_entities_with_update{" in output
    assert 'nutscope_collector_success{collector="lcm_entities"} 1.0' in output
    assert 'nutscope_collector_success{collector="lcm_summaries"} 1.0' in output
    assert "nutscope_credential_rejected 0.0" in output


def test_after_a_401_the_exporter_keeps_serving_and_sends_nothing_more():
    server = FakePrismCentral({CLUSTERS: 401})

    output = scrape(server, refreshes=3)

    assert len(server.asked) == 1
    assert "nutscope_credential_rejected 1.0" in output
    assert 'nutscope_collector_success{collector="cluster_names"} 0.0' in output
    assert 'nutscope_collector_success{collector="lcm_entities"} 0.0' in output
    assert 'nutscope_collector_success{collector="lcm_summaries"} 0.0' in output


def test_a_403_fails_that_endpoint_only_and_is_asked_again_at_the_next_refresh():
    server = FakePrismCentral(EVERYTHING | {SUMMARIES: 403})

    output = scrape(server, refreshes=2)

    assert 'nutscope_collector_success{collector="lcm_summaries"} 0.0' in output
    assert 'nutscope_collector_success{collector="lcm_entities"} 1.0' in output
    assert "nutscope_lcm_entities_with_update{" in output
    assert "nutscope_lcm_url_accessible" not in output
    assert "nutscope_credential_rejected 0.0" in output
    assert len(server.asked) == 2 * (len(EVERYTHING) + 3)


def test_without_the_cluster_names_the_metrics_show_the_identifier():
    output = scrape(FakePrismCentral(EVERYTHING | {CLUSTERS: 403}))

    assert 'nutscope_collector_success{collector="cluster_names"} 0.0' in output
    assert 'nutscope_collector_success{collector="lcm_summaries"} 1.0' in output
    identifier = "00000000-0000-4000-8000-00000000000a"
    assert f'cluster="{identifier}",cluster_ext_id="{identifier}"' in output
    assert 'cluster="cluster-a"' not in output


def test_a_failed_collector_shows_no_old_value():
    server = FakePrismCentral(dict(EVERYTHING))
    client = server.client()
    snapshot = Snapshot()
    snapshot.metrics["pc"] = refresh(client)
    server.answers[ENTITIES] = 500

    snapshot.metrics["pc"] = refresh(client)

    assert "nutscope_lcm_entities" not in generate_latest(build_registry(snapshot)).decode()


def test_a_collector_that_breaks_in_any_way_does_not_stop_the_others():
    def unreachable(client, names):
        raise TimeoutError

    def cut_short(client, names):
        raise http.client.IncompleteRead(b"")

    def healthy(client, names):
        return [GaugeMetricFamily("nutscope_example", "An example.", value=7)]

    collectors = {"unreachable": unreachable, "cut_short": cut_short, "healthy": healthy}
    metrics = refresh(FakePrismCentral({CLUSTERS: "clusters.json"}).client(), collectors)

    success = next(m for m in metrics if m.name == "nutscope_collector_success")
    assert [sample.value for sample in success.samples] == [1, 0, 0, 1]
    assert any(m.name == "nutscope_example" for m in metrics)


def test_every_metric_named_in_dashboards_and_alerts_is_exposed():
    output = scrape(FakePrismCentral(EVERYTHING))
    exposed = set(re.findall(r"^(?:# TYPE )?(nutscope_\w+)", output, re.M))
    used = set()
    for path in [*REPO.glob("dashboards/*.json"), *REPO.glob("alerts/*.yaml")]:
        used |= set(re.findall(r"nutscope_\w+", path.read_text()))

    assert used, "no dashboard or alert uses a metric"
    assert used <= exposed


def test_every_cluster_is_listed_for_the_cluster_selector_of_the_dashboards():
    output = scrape(FakePrismCentral(EVERYTHING))

    assert (
        'nutscope_cluster_info{cluster="cluster-a",'
        'cluster_ext_id="00000000-0000-4000-8000-00000000000a"} 1.0' in output
    )


def test_every_dashboard_can_be_filtered_by_cluster():
    output = scrape(FakePrismCentral(EVERYTHING))
    per_cluster = set(re.findall(r"^(nutscope_\w+)\{[^}]*\bcluster=", output, re.M))
    assert "nutscope_lcm_entities" in per_cluster

    for path in REPO.glob("dashboards/*.json"):
        dashboard = json.loads(path.read_text())
        variables = [variable["name"] for variable in dashboard["templating"]["list"]]
        for panel in dashboard["panels"]:
            for target in panel["targets"]:
                for metric in set(re.findall(r"nutscope_\w+", target["expr"])) & per_cluster:
                    assert "cluster" in variables, path.name
                    assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel[
                        "title"
                    ]


def scrape_two(first: FakePrismCentral, second: FakePrismCentral) -> str:
    snapshot = Snapshot()
    snapshot.metrics["site-a"] = labelled(refresh(first.client()), "site-a")
    snapshot.metrics["site-b"] = labelled(refresh(second.client()), "site-b")
    return generate_latest(build_registry(snapshot)).decode()


def test_two_prism_centrals_share_one_metrics_page():
    output = scrape_two(FakePrismCentral(dict(EVERYTHING)), FakePrismCentral(dict(EVERYTHING)))

    types = re.findall(r"^# TYPE (\S+)", output, re.M)
    assert len(types) == len(set(types))
    samples = [line for line in output.splitlines() if line.startswith("nutscope_")]
    ours = [line for line in samples if not line.startswith("nutscope_build_info")]
    assert all('pc="site-' in line for line in ours)
    assert 'nutscope_credential_rejected{pc="site-a"} 0.0' in output
    assert 'nutscope_credential_rejected{pc="site-b"} 0.0' in output


def test_a_rejected_credential_stops_one_prism_central_only():
    rejecting = FakePrismCentral({CLUSTERS: 401})
    working = FakePrismCentral(dict(EVERYTHING))

    output = scrape_two(rejecting, working)

    assert 'nutscope_credential_rejected{pc="site-a"} 1.0' in output
    assert 'nutscope_credential_rejected{pc="site-b"} 0.0' in output
    assert len(rejecting.asked) == 1
    assert 'nutscope_collector_success{collector="cluster_names",pc="site-b"} 1.0' in output


def test_a_failing_collector_says_why():
    output = scrape(FakePrismCentral(EVERYTHING | {SUMMARIES: 403}))

    failures = re.findall(
        r'^nutscope_collector_failure\{collector="(\w+)",reason="(\w+)"\} 1.0', output, re.M
    )
    assert failures == [("lcm_summaries", "403")]


def test_after_a_rejected_credential_every_collector_gives_that_reason():
    output = scrape(FakePrismCentral({CLUSTERS: 401}))

    reasons = set(re.findall(r'^nutscope_collector_failure\{.*reason="(\w+)"\} 1.0', output, re.M))
    assert reasons == {"credential_rejected"}


def test_a_refresh_reports_its_requests_and_its_time():
    server = FakePrismCentral(dict(EVERYTHING))

    output = scrape(server, refreshes=2)

    assert f"nutscope_refresh_requests {len(server.asked) / 2}" in output
    assert re.search(r"^nutscope_refresh_duration_seconds \d", output, re.M)


def test_the_exporter_dashboard_uses_only_metrics_of_the_exporter():
    dashboard = (REPO / "dashboards/nutscope.json").read_text()
    used = set(re.findall(r"nutscope_\w+", dashboard)) - {"nutscope_build_info"}
    output = scrape(FakePrismCentral(EVERYTHING | {SUMMARIES: 403}))

    assert used
    assert used <= set(re.findall(r"^# TYPE (nutscope_\w+)", output, re.M))


def test_cluster_names_of_the_last_good_refresh_are_kept_when_they_cannot_be_read():
    known: dict[str, str] = {}
    refresh(FakePrismCentral(dict(EVERYTHING)).client(), known_names=known)

    metrics = refresh(FakePrismCentral(EVERYTHING | {CLUSTERS: 500}).client(), known_names=known)

    output = exposition(metrics)
    assert 'nutscope_collector_success{collector="cluster_names"} 0.0' in output
    assert 'nutscope_cluster_info{cluster="cluster-a"' in output
