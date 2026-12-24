import http.client
import json
import re
from pathlib import Path

import pytest
from prometheus_client import generate_latest
from prometheus_client.core import GaugeMetricFamily

from helpers import CLUSTERS, ENTITIES, EVERYTHING, SUMMARIES, FakePrismCentral, exposition
from nutscope import __version__
from nutscope.__main__ import DEFAULT_PORT, collectors_for, parse_args
from nutscope.app import COLLECTORS, Snapshot, build_registry, labelled, refresh
from nutscope.config import ConfigError, PrismCentral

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


def test_an_answer_that_is_cut_short_is_a_network_failure():
    def cut_short(client, names):
        raise http.client.IncompleteRead(b"")

    metrics = refresh(FakePrismCentral({CLUSTERS: "clusters.json"}).client(), {"cut": cut_short})

    failure = next(m for m in metrics if m.name == "nutscope_collector_failure")
    assert [sample.labels["reason"] for sample in failure.samples] == ["network"]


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


def test_a_collector_is_left_out_for_one_prism_central_only():
    with_skip = collectors_for(PrismCentral("a.example.com", "k", skip=("vms_stats",)), [])
    without = collectors_for(PrismCentral("b.example.com", "k"), ["vms_images"])

    assert "vms_stats" not in with_skip and "vms_images" in with_skip
    assert "vms_images" not in without and "vms_stats" in without


def test_an_unknown_collector_in_skip_is_an_error():
    with pytest.raises(ConfigError, match="unknown collector in skip of site-a: no_such"):
        collectors_for(PrismCentral("a.example.com", "k", name="site-a", skip=("no_such",)), [])


def test_a_collector_left_out_says_nothing_about_itself():
    server = FakePrismCentral(dict(EVERYTHING))
    table = {name: run for name, run in COLLECTORS.items() if name != "vms_stats"}

    output = exposition(refresh(server.client(), table))

    assert 'collector="vms_stats"' not in output
    assert 'nutscope_collector_success{collector="vms_images"} 1.0' in output


def test_each_collector_says_how_long_it_took_and_how_many_requests_it_sent():
    output = scrape(FakePrismCentral(dict(EVERYTHING)))

    assert 'nutscope_collector_requests{collector="files_file_servers"} 3.0' in output
    assert 'nutscope_collector_duration_seconds{collector="files_file_servers"}' in output


def test_slow_collectors_are_served_again_without_a_request_between_two_full_readings():
    server = FakePrismCentral(dict(EVERYTHING))
    client = server.client()
    kept: dict = {}

    full = exposition(refresh(client, kept=kept, read_slow=True))
    asked_by_full = len(server.asked)
    light = exposition(refresh(client, kept=kept, read_slow=False))
    asked_by_light = len(server.asked) - asked_by_full

    assert asked_by_light < asked_by_full
    assert 'nutscope_collector_requests{collector="licensing_licenses"} 0.0' in light
    assert 'nutscope_collector_success{collector="licensing_licenses"} 1.0' in light
    licences = [line for line in full.splitlines() if line.startswith("nutscope_licensing_")]
    assert licences
    assert set(licences) <= set(light.splitlines())


def test_a_slow_collector_that_failed_is_read_again_at_the_next_refresh():
    kept: dict = {}
    failing = FakePrismCentral(EVERYTHING | {"/api/licensing/v4.3/config/licenses": 500})
    refresh(failing.client(), kept=kept, read_slow=True)
    working = FakePrismCentral(dict(EVERYTHING))

    output = exposition(refresh(working.client(), kept=kept, read_slow=False))

    assert any("/licensing/v4.3/config/licenses" in path for path in working.asked)
    assert 'nutscope_collector_success{collector="licensing_licenses"} 1.0' in output


def test_health_and_usage_are_read_at_every_refresh():
    from nutscope.app import SLOW

    for name in ("monitoring_alerts", "vms_stats", "capacity_clusters", "hardware_disks"):
        assert name not in SLOW
    assert "licensing_licenses" in SLOW
