import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from helpers import EVERYTHING, NAMES, FakePrismCentral, exposition
from nutscope.monitoring import (
    alert_metrics,
    collect_alerts,
    collect_email_config,
    collect_events,
    collect_user_defined_policies,
    email_config_metrics,
    event_metrics,
    user_defined_policy_metrics,
)
from nutscope.prism import RequestFailed

REPO = Path(__file__).resolve().parent.parent
ALERTS = "/api/monitoring/v4.2/serviceability/alerts"
EVENTS = "/api/monitoring/v4.2/serviceability/events"
EMAIL_CONFIG = "/api/monitoring/v4.2/serviceability/alerts/email-config"
MONITORING = {
    ALERTS: "monitoring_alerts.json",
    EVENTS: "monitoring_events.json",
    EMAIL_CONFIG: "monitoring_email_config.json",
}

COUNT = "nutscope_monitoring_unresolved_alerts"
OLDEST = "nutscope_monitoring_oldest_unresolved_alert_timestamp_seconds"
CLUSTER_A = 'cluster="cluster-a",cluster_ext_id="00000000-0000-4000-8000-00000000000a"'
PRISM_CENTRAL = 'cluster="prism-central",cluster_ext_id="00000000-0000-4000-8000-00000000000b"'


def scrape() -> str:
    return exposition(collect_alerts(FakePrismCentral(MONITORING).client(), NAMES))


def test_unresolved_alerts_are_counted_per_cluster_severity_and_acknowledgement():
    output = scrape()

    assert f'{COUNT}{{acknowledged="false",{CLUSTER_A},severity="CRITICAL"}} 2.0' in output
    assert f'{COUNT}{{acknowledged="true",{CLUSTER_A},severity="CRITICAL"}} 1.0' in output
    assert f'{COUNT}{{acknowledged="false",{CLUSTER_A},severity="WARNING"}} 1.0' in output
    assert f'{COUNT}{{acknowledged="false",{PRISM_CENTRAL},severity="WARNING"}} 1.0' in output


def test_only_unresolved_alerts_are_asked_for_in_one_request():
    server = FakePrismCentral(MONITORING)

    collect_alerts(server.client(), NAMES)

    assert server.asked == [f"{ALERTS}?$page=0&$limit=100&$filter=isResolved%20eq%20false"]


def test_the_cluster_is_the_one_the_alert_is_about_not_the_one_that_raised_it():
    assert f'{PRISM_CENTRAL},severity="CRITICAL"' not in scrape()


def test_a_combination_without_alerts_gives_no_series():
    output = scrape()

    assert f'{COUNT}{{acknowledged="true",{CLUSTER_A},severity="WARNING"}}' not in output
    assert all(metric.samples == [] for metric in alert_metrics([], NAMES))


def test_a_cluster_without_a_known_name_is_shown_by_its_identifier():
    unknown = "00000000-0000-4000-8000-0000000000f9"

    assert (
        f'{COUNT}{{acknowledged="false",cluster="{unknown}",cluster_ext_id="{unknown}",'
        'severity="WARNING"} 1.0' in scrape()
    )


def test_an_alert_that_names_no_cluster_is_counted_with_an_empty_cluster():
    assert (
        f'{COUNT}{{acknowledged="false",cluster="",cluster_ext_id="",severity="INFO"}} 1.0'
        in scrape()
    )


def test_the_oldest_alert_of_a_cluster_and_severity_is_kept():
    assert f'{OLDEST}{{{CLUSTER_A},severity="CRITICAL"}} 1.767312e+09' in scrape()


def test_a_creation_time_is_read_with_its_fraction_of_a_second():
    assert f'{OLDEST}{{{CLUSTER_A},severity="WARNING"}} 1.76891040012345e+09' in scrape()


def test_an_alert_without_a_creation_time_is_counted_but_gives_no_oldest_time():
    output = scrape()

    assert f'{COUNT}{{acknowledged="false",{CLUSTER_A},severity="INFO"}} 1.0' in output
    assert f'{OLDEST}{{{CLUSTER_A},severity="INFO"}}' not in output


def test_the_title_is_the_only_text_of_an_alert_that_becomes_a_label():
    output = scrape()

    assert 'title="Example notice"' in output
    assert "vm-example-1" not in output
    assert "alert_type" not in output


def test_the_help_text_names_the_fields():
    output = scrape()

    assert "clusterUUID, severity and isAcknowledged." in output
    assert "Source: monitoring alerts with isResolved false, creationTime." in output


def test_every_query_on_a_metric_with_a_cluster_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/monitoring.json").read_text())
    security = json.loads((REPO / "dashboards/security.json").read_text())
    per_cluster = set(re.findall(r"^(nutscope_\w+)\{[^}]*\bcluster=", scrape_all(), re.M))

    assert dashboard["templating"] == security["templating"]
    assert "nutscope_monitoring_events_last_24h" in per_cluster
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            for metric in set(re.findall(r"nutscope_\w+", target["expr"])) & per_cluster:
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]


def test_the_dashboard_and_the_rules_use_only_metrics_of_the_collectors():
    exposed = set(re.findall(r"^(nutscope_\w+)", scrape_all(), re.M))
    dashboard = set(
        re.findall(r"nutscope_monitoring_\w+", (REPO / "dashboards/monitoring.json").read_text())
    )
    rules = set(
        re.findall(r"nutscope_monitoring_\w+", (REPO / "alerts/monitoring.yaml").read_text())
    )

    assert dashboard == exposed
    assert rules <= exposed


def test_the_alert_rules_are_one_group_named_after_the_area():
    rules = (REPO / "alerts/monitoring.yaml").read_text()

    assert re.findall(r"- name: (\S+)", rules) == ["nutscope-monitoring"]


def test_the_open_alerts_are_listed_by_title_and_not_one_by_one():
    output = scrape()

    def labels(acknowledged: str) -> str:
        return (
            f'{{acknowledged="{acknowledged}",cluster="cluster-a",'
            'cluster_ext_id="00000000-0000-4000-8000-00000000000a",'
            'impact_type="AVAILABILITY",severity="CRITICAL",title="Example check failed"}'
        )

    open_one, acknowledged_one = labels("false"), labels("true")
    assert f"nutscope_monitoring_unresolved_alerts_by_title{open_one} 1.0" in output
    assert f"nutscope_monitoring_unresolved_alerts_by_title{acknowledged_one} 1.0" in output
    assert (
        f"nutscope_monitoring_alert_created_timestamp_seconds{acknowledged_one} 1.767312e+09"
        in output
    )
    last = "nutscope_monitoring_alert_last_occurred_timestamp_seconds"
    assert f"{last}{acknowledged_one} 1.767744e+09" in output


NOW = datetime(2026, 1, 10, 10, 30, 15, tzinfo=UTC)
EVENT_COUNT = "nutscope_monitoring_events_last_24h"
BY_CLASSIFICATION = "nutscope_monitoring_events_by_classification_last_24h"
EMAIL = "nutscope_monitoring_alert_email"


def scrape_events() -> str:
    client = FakePrismCentral(MONITORING).client()
    return exposition(collect_events(client, NAMES, now=lambda: NOW))


def scrape_email_config() -> str:
    return exposition(collect_email_config(FakePrismCentral(MONITORING).client(), NAMES))


def scrape_all() -> str:
    return scrape() + scrape_events() + scrape_email_config() + scrape_policies()


def test_events_are_counted_per_cluster_and_event_type():
    output = scrape_events()

    recovery_points = f'{EVENT_COUNT}{{{CLUSTER_A},event_type="VmRecoveryPointSuccessAudit"}}'
    assert f"{recovery_points} 3.0" in output
    assert f'{EVENT_COUNT}{{{CLUSTER_A},event_type="VMAnomalyAudit"}} 1.0' in output
    assert f'{EVENT_COUNT}{{{PRISM_CENTRAL},event_type="LicenseAudit"}} 2.0' in output


def test_an_event_with_two_classifications_is_counted_in_both():
    output = scrape_events()

    assert f'{BY_CLASSIFICATION}{{classification="DR",{CLUSTER_A}}} 3.0' in output
    assert f'{BY_CLASSIFICATION}{{classification="SystemAction",{CLUSTER_A}}} 3.0' in output
    assert f'{BY_CLASSIFICATION}{{classification="Anomaly",{CLUSTER_A}}} 1.0' in output
    assert f'{BY_CLASSIFICATION}{{classification="UserAction",{PRISM_CENTRAL}}} 2.0' in output


def test_only_the_events_of_the_last_24_hours_and_three_fields_are_asked_for():
    server = FakePrismCentral(MONITORING)

    collect_events(server.client(), NAMES, now=lambda: NOW)

    assert server.asked == [
        f"{EVENTS}?$page=0&$limit=100"
        "&$filter=creationTime%20ge%202026-01-09T10%3A30%3A15Z"
        "&$select=eventType%2Cclassifications%2CclusterUUID"
    ]


def test_an_event_that_names_no_cluster_is_counted_with_an_empty_cluster():
    output = scrape_events()

    count = f'{EVENT_COUNT}{{cluster="",cluster_ext_id="",event_type="ClusterAnomalyAudit"}}'
    assert f"{count} 1.0" in output
    assert f'{BY_CLASSIFICATION}{{classification="Anomaly",cluster=""' not in output


def test_an_event_of_a_cluster_without_a_known_name_is_shown_by_its_identifier():
    unknown = "00000000-0000-4000-8000-0000000000f9"

    assert (
        f'{EVENT_COUNT}{{cluster="{unknown}",cluster_ext_id="{unknown}",'
        'event_type="NodeAnomalyAudit"} 1.0' in scrape_events()
    )


def test_no_event_gives_no_series():
    assert all(metric.samples == [] for metric in event_metrics([], NAMES))


def test_no_text_of_an_event_becomes_a_label():
    output = scrape_events()

    assert "vm-example-1" not in output
    assert "example message" not in output
    assert "Example" not in output


def test_the_alert_email_settings_are_read_in_one_request():
    server = FakePrismCentral(MONITORING)

    collect_email_config(server.client(), NAMES)

    assert server.asked == [EMAIL_CONFIG]


def test_the_alert_email_settings_are_published_without_a_cluster():
    output = scrape_email_config()

    assert f"{EMAIL}_enabled 1.0" in output
    assert f"{EMAIL}_digest_enabled 1.0" in output
    assert f'{EMAIL}_transport_status{{status="SUCCESS"}} 1.0' in output
    assert f'{EMAIL}_tunnel_status{{status="DISABLED"}} 1.0' in output
    assert f"{EMAIL}_last_successful_transmission_timestamp_seconds 1.7680248e+09" in output
    assert "cluster" not in output


def test_no_address_and_no_message_of_the_email_settings_is_published():
    output = scrape_email_config()

    assert "example.com" not in output
    assert "@" not in output
    assert "10:00" not in output


def test_disabled_alert_emails_are_a_zero_and_a_failed_transport_is_its_own_series():
    config = {
        "isEnabled": False,
        "isEmailDigestEnabled": False,
        "tunnelDetails": {"transportStatus": {"status": "FAILED"}},
    }

    output = exposition(email_config_metrics(config))

    assert f"{EMAIL}_enabled 0.0" in output
    assert f"{EMAIL}_digest_enabled 0.0" in output
    assert f'{EMAIL}_transport_status{{status="FAILED"}} 1.0' in output


def test_a_field_the_email_settings_lack_gives_no_series():
    assert all(metric.samples == [] for metric in email_config_metrics({}))

    without_status = email_config_metrics({"tunnelDetails": {"transportStatus": {}}})
    assert all(metric.samples == [] for metric in without_status)


def test_the_rule_on_alert_emails_fires_only_on_a_failed_transport():
    rules = (REPO / "alerts/monitoring.yaml").read_text()

    assert 'nutscope_monitoring_alert_email_transport_status{status="FAILED"} == 1' in rules
    assert "nutscope_monitoring_alert_email_tunnel_status" not in rules


def test_the_help_texts_of_the_new_metrics_name_the_fields():
    output = scrape_all()

    assert "creationTime in the last 24 hours, clusterUUID and eventType." in output
    assert "counted in both" in output
    assert "tunnelDetails.transportStatus.lastSuccessfulTransmissionTime." in output
    assert "tunnelDetails.connectionStatus.status." in output


USER_POLICIES = "/api/monitoring/v4.2/serviceability/alerts/user-defined-policies"
POLICY_PATHS = {USER_POLICIES: "monitoring_user_defined_policies.json"}
POLICY_COUNT = "nutscope_monitoring_user_defined_alert_policies"


def scrape_policies(answer: str | int = "monitoring_user_defined_policies.json") -> str:
    server = FakePrismCentral(EVERYTHING | POLICY_PATHS | {USER_POLICIES: answer})
    return exposition(collect_user_defined_policies(server.client(), NAMES))


def test_user_defined_alert_policies_are_counted_per_entity_type_and_enabled_or_not():
    output = scrape_policies()

    assert f'{POLICY_COUNT}{{enabled="true",entity_type="vm"}} 2.0' in output
    assert f'{POLICY_COUNT}{{enabled="false",entity_type="vm"}} 1.0' in output
    assert f'{POLICY_COUNT}{{enabled="true",entity_type="node"}} 1.0' in output


def test_the_user_defined_alert_policies_are_read_in_one_request():
    server = FakePrismCentral(EVERYTHING | POLICY_PATHS)

    collect_user_defined_policies(server.client(), NAMES)

    assert server.asked == [f"{USER_POLICIES}?$page=0&$limit=100"]


def test_an_answer_without_user_defined_alert_policies_gives_no_series():
    output = scrape_policies("monitoring_user_defined_policies_empty.json")

    assert f"{POLICY_COUNT}{{" not in output
    assert all(metric.samples == [] for metric in user_defined_policy_metrics([]))


def test_a_refused_list_of_user_defined_alert_policies_fails_with_its_status():
    with pytest.raises(RequestFailed) as refused:
        scrape_policies(403)

    assert refused.value.status == 403


def test_a_policy_that_does_not_say_whether_it_is_enabled_is_not_counted():
    output = exposition(user_defined_policy_metrics([{"entityType": "vm"}]))

    assert f"{POLICY_COUNT}{{" not in output


def test_a_policy_that_says_it_is_not_enabled_is_counted_as_not_enabled():
    policies = [{"entityType": "vm", "isEnabled": False}]

    output = exposition(user_defined_policy_metrics(policies))

    assert f'{POLICY_COUNT}{{enabled="false",entity_type="vm"}} 1.0' in output


def test_a_policy_without_an_entity_type_is_not_counted():
    output = exposition(user_defined_policy_metrics([{"isEnabled": True}]))

    assert f"{POLICY_COUNT}{{" not in output


def test_no_title_user_name_or_identifier_of_a_policy_is_published():
    output = scrape_policies()

    assert "Example" not in output
    assert "example-user" not in output
    assert "00000000-0000-4000-8000" not in output
    assert "hypervisor_cpu_usage_ppm" not in output
    assert "cluster" not in output.replace("node and cluster", "")


def test_the_help_text_of_the_policy_count_names_the_fields():
    assert (
        "Source: monitoring alerts user-defined-policies, entityType and isEnabled."
        in scrape_policies()
    )
