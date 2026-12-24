from collections import Counter
from datetime import datetime, timedelta

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.capacity import Now, utc_now
from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

ALERTS = "/api/monitoring/v4.2/serviceability/alerts"
UNRESOLVED = "isResolved eq false"

LABELS = ["cluster", "cluster_ext_id", "severity"]
SOURCE = "Source: monitoring alerts with isResolved false"

EVENTS = "/api/monitoring/v4.2/serviceability/events"
EVENT_FIELDS = "eventType,classifications,clusterUUID"
EVENT_WINDOW = timedelta(hours=24)
EVENT_SOURCE = "Source: monitoring events with creationTime in the last 24 hours"

EMAIL_CONFIG = "/api/monitoring/v4.2/serviceability/alerts/email-config"
EMAIL_SOURCE = "Source: monitoring alerts email-config"
STATUSES = "status is SUCCESS, FAILED, RETRYING or DISABLED"

USER_POLICIES = "/api/monitoring/v4.2/serviceability/alerts/user-defined-policies"


def collect_alerts(client: Client, names: Names) -> list[Metric]:
    return alert_metrics(client.read_list(ALERTS, filter=UNRESOLVED), names)


def alert_metrics(alerts: list[dict], names: Names) -> list[Metric]:
    counts: Counter = Counter()
    oldest: dict[tuple, float] = {}
    titles: Counter = Counter()
    last_seen: dict[tuple, float] = {}
    first_raised: dict[tuple, float] = {}
    for alert in alerts:
        group = (
            *cluster_labels(names, str(alert.get("clusterUUID") or "")),
            str(alert.get("severity") or ""),
        )
        acknowledged = "true" if alert.get("isAcknowledged") else "false"
        counts[(*group, acknowledged)] += 1
        created = None
        if "creationTime" in alert:
            created = datetime.fromisoformat(alert["creationTime"]).timestamp()
            oldest[group] = min(created, oldest.get(group, created))
        named = (
            *group,
            str(alert.get("title") or ""),
            acknowledged,
            str(alert.get("primaryImpactType") or ""),
        )
        titles[named] += 1
        if created is not None:
            first_raised[named] = min(created, first_raised.get(named, created))
        if "lastOccurredTime" in alert:
            seen = datetime.fromisoformat(alert["lastOccurredTime"]).timestamp()
            last_seen[named] = max(seen, last_seen.get(named, seen))

    count_metric = GaugeMetricFamily(
        "nutscope_monitoring_unresolved_alerts",
        "Number of unresolved alerts of Prism Central about the cluster, with this "
        "severity (INFO, WARNING or CRITICAL). acknowledged is true when someone has "
        f"acknowledged the alert. {SOURCE}, clusterUUID, severity and isAcknowledged.",
        labels=[*LABELS, "acknowledged"],
    )
    for key in sorted(counts):
        count_metric.add_metric(key, counts[key])
    oldest_metric = GaugeMetricFamily(
        "nutscope_monitoring_oldest_unresolved_alert_timestamp_seconds",
        "Unix time at which the oldest unresolved alert about the cluster with this "
        f"severity was created. {SOURCE}, creationTime.",
        labels=LABELS,
    )
    for group in sorted(oldest):
        oldest_metric.add_metric(group, oldest[group])
    return [
        count_metric,
        oldest_metric,
        by_title(
            "nutscope_monitoring_unresolved_alerts_by_title",
            "Number of unresolved alerts about the cluster with this title",
            "title",
            titles,
        ),
        by_title(
            "nutscope_monitoring_alert_created_timestamp_seconds",
            "Unix time at which the oldest unresolved alert with this title was created",
            "creationTime",
            first_raised,
        ),
        by_title(
            "nutscope_monitoring_alert_last_occurred_timestamp_seconds",
            "Unix time at which an unresolved alert with this title last occurred",
            "lastOccurredTime, which is not in the published specification either",
            last_seen,
        ),
    ]


def by_title(name: str, what: str, field: str, values: dict[tuple, float]) -> Metric:
    metric = GaugeMetricFamily(
        name,
        f"{what}. impact_type is primaryImpactType, such as AVAILABILITY or CAPACITY. "
        f"{SOURCE}, clusterUUID, severity, title, isAcknowledged, primaryImpactType and "
        f"{field}. primaryImpactType: Not in the published specification.",
        labels=[*LABELS, "title", "acknowledged", "impact_type"],
    )
    for key in sorted(values):
        metric.add_metric(key, values[key])
    return metric


def created_since(now: datetime) -> str:
    start = (now - EVENT_WINDOW).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"creationTime ge {start}"


def collect_events(client: Client, names: Names, now: Now = utc_now) -> list[Metric]:
    events = client.read_list(EVENTS, filter=created_since(now()), select=EVENT_FIELDS)
    return event_metrics(events, names)


def event_metrics(events: list[dict], names: Names) -> list[Metric]:
    types: Counter = Counter()
    classifications: Counter = Counter()
    for event in events:
        cluster = cluster_labels(names, str(event.get("clusterUUID") or ""))
        types[(*cluster, str(event.get("eventType") or ""))] += 1
        for classification in event.get("classifications") or []:
            classifications[(*cluster, str(classification))] += 1

    type_metric = GaugeMetricFamily(
        "nutscope_monitoring_events_last_24h",
        "Number of events of this type that Prism Central created in the last 24 hours "
        "for the cluster where the event was first raised. event_type is a name such as "
        f"LicenseAudit. {EVENT_SOURCE}, clusterUUID and eventType.",
        labels=["cluster", "cluster_ext_id", "event_type"],
    )
    for key in sorted(types):
        type_metric.add_metric(key, types[key])
    classification_metric = GaugeMetricFamily(
        "nutscope_monitoring_events_by_classification_last_24h",
        "Number of events with this classification that Prism Central created in the "
        "last 24 hours for the cluster where the event was first raised. classification "
        "is a category such as UserAction. An event with two classifications is counted "
        f"in both. {EVENT_SOURCE}, clusterUUID and classifications.",
        labels=["cluster", "cluster_ext_id", "classification"],
    )
    for key in sorted(classifications):
        classification_metric.add_metric(key, classifications[key])
    return [type_metric, classification_metric]


def collect_email_config(client: Client, names: Names) -> list[Metric]:
    return email_config_metrics(client.read_one(EMAIL_CONFIG))


def email_config_metrics(config: dict) -> list[Metric]:
    enabled = GaugeMetricFamily(
        "nutscope_monitoring_alert_email_enabled",
        "1 when alert e-mails are enabled in Prism Central, 0 when they are not. "
        f"{EMAIL_SOURCE}, isEnabled.",
    )
    digest = GaugeMetricFamily(
        "nutscope_monitoring_alert_email_digest_enabled",
        "1 when the daily digest of alerts by e-mail is enabled in Prism Central, 0 when "
        f"it is not. {EMAIL_SOURCE}, isEmailDigestEnabled.",
    )
    transport = GaugeMetricFamily(
        "nutscope_monitoring_alert_email_transport_status",
        "Always 1. Status of the alert e-mail service, which the specification describes "
        f"as a service that runs on top of the remote tunnel. {STATUSES}. "
        f"{EMAIL_SOURCE}, tunnelDetails.transportStatus.status.",
        labels=["status"],
    )
    tunnel = GaugeMetricFamily(
        "nutscope_monitoring_alert_email_tunnel_status",
        "Always 1. Status of the connection to the remote tunnel of the alert e-mail "
        f"settings. {STATUSES}. DISABLED means the connection to the remote tunnel is "
        f"disabled. {EMAIL_SOURCE}, tunnelDetails.connectionStatus.status.",
        labels=["status"],
    )
    transmitted = GaugeMetricFamily(
        "nutscope_monitoring_alert_email_last_successful_transmission_timestamp_seconds",
        "Unix time of the last successful transmission of the alert e-mail service. "
        f"{EMAIL_SOURCE}, tunnelDetails.transportStatus.lastSuccessfulTransmissionTime.",
    )
    if config.get("isEnabled") is not None:
        enabled.add_metric([], int(config["isEnabled"]))
    if config.get("isEmailDigestEnabled") is not None:
        digest.add_metric([], int(config["isEmailDigestEnabled"]))
    details = config.get("tunnelDetails") or {}
    transport_status = details.get("transportStatus") or {}
    if transport_status.get("status") is not None:
        transport.add_metric([str(transport_status["status"])], 1)
    if transport_status.get("lastSuccessfulTransmissionTime") is not None:
        last = datetime.fromisoformat(transport_status["lastSuccessfulTransmissionTime"])
        transmitted.add_metric([], last.timestamp())
    connection_status = details.get("connectionStatus") or {}
    if connection_status.get("status") is not None:
        tunnel.add_metric([str(connection_status["status"])], 1)
    return [enabled, digest, transport, tunnel, transmitted]


def collect_user_defined_policies(client: Client, names: Names) -> list[Metric]:
    return user_defined_policy_metrics(client.read_list(USER_POLICIES))


def user_defined_policy_metrics(policies: list[dict]) -> list[Metric]:
    counts: Counter = Counter()
    for policy in policies:
        if policy.get("entityType") is None or policy.get("isEnabled") is None:
            continue
        enabled = "true" if policy["isEnabled"] else "false"
        counts[(str(policy["entityType"]), enabled)] += 1

    metric = GaugeMetricFamily(
        "nutscope_monitoring_user_defined_alert_policies",
        "Number of alert policies that a user created in Prism Central for this kind of "
        "entity. entity_type is written as Prism Central returns it. The specification "
        "names VM, node and cluster. enabled is true when the policy is enabled. A policy "
        "whose answer lacks one of the two fields is not counted. Source: monitoring "
        "alerts user-defined-policies, entityType and isEnabled.",
        labels=["entity_type", "enabled"],
    )
    for key in sorted(counts):
        metric.add_metric(key, counts[key])
    return [metric]
