from collections import Counter
from datetime import datetime

from cryptography import x509
from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

SUMMARIES = "/api/security/v4.1/report/security-summaries"
STIGS = "/api/security/v4.1/report/stigs"
PASSWORDS = "/api/clustermgmt/v4.2/config/system-user-passwords"


def certificate_path(cluster_ext_id: str) -> str:
    return f"/api/clustermgmt/v4.2/config/clusters/{cluster_ext_id}/ssl-certificate"


COUNTS = {
    "nutscope_security_stig_resources_passed": (
        "stigSummary",
        "passedCount",
        "resources of the cluster that pass their STIG checks",
    ),
    "nutscope_security_stig_resources_failed": (
        "stigSummary",
        "failedCount",
        "resources of the cluster that fail a STIG check",
    ),
    "nutscope_security_stig_resources_not_applicable": (
        "stigSummary",
        "notApplicableCount",
        "resources of the cluster to which the STIG checks do not apply",
    ),
    "nutscope_security_vulnerability_issues": (
        "vulnerabilitiesSummary",
        "currentIssueCount",
        "current vulnerability issues of the cluster",
    ),
    "nutscope_security_password_issues": (
        "passwordSummary",
        "currentIssueCount",
        "current password issues of the cluster, such as a default password still in use",
    ),
    "nutscope_security_config_issues": (
        "securityConfigSummary",
        "currentIssueCount",
        "current security configuration issues of the cluster",
    ),
}

SETTINGS = {
    "nutscope_security_secure_boot_enabled": (
        "isSecureBootEnabled",
        "secure boot of the hosts is enabled",
    ),
    "nutscope_security_cluster_lockdown_enabled": (
        "isClusterLockdownEnabled",
        "cluster lockdown is enabled",
    ),
    "nutscope_security_log_forwarding_enabled": (
        "isLogForwardingEnabled",
        "log forwarding is enabled",
    ),
    "nutscope_security_consent_banner_enabled": (
        "isConsentBannerEnabled",
        "the consent banner is enabled",
    ),
}

LABELS = ["cluster", "cluster_ext_id"]
SOURCE = "Source: security security-summaries"


def collect_summaries(client: Client, names: Names) -> list[Metric]:
    return summary_metrics(client.read_list(SUMMARIES), names)


def summary_metrics(summaries: list[dict], names: Names) -> list[Metric]:
    fields = {
        name: (part, field, f"Number of {what}.") for name, (part, field, what) in COUNTS.items()
    } | {
        name: ("securityConfigSummary", field, f"1 when {meaning}, else 0.")
        for name, (field, meaning) in SETTINGS.items()
    }
    metrics: list[Metric] = []
    for name, (part, field, text) in fields.items():
        metric = GaugeMetricFamily(name, f"{text} {SOURCE}, {part}.{field}.", labels=LABELS)
        for summary in summaries:
            value = (summary.get(part) or {}).get(field)
            if value is not None:
                metric.add_metric(labels_of(summary, names), value)
        metrics.append(metric)

    refreshed = GaugeMetricFamily(
        "nutscope_security_last_refresh_timestamp_seconds",
        "Unix time at which Prism Central last refreshed the security figures of the "
        f"cluster. {SOURCE}, lastRefreshTime.",
        labels=LABELS,
    )
    for summary in summaries:
        if "lastRefreshTime" in summary:
            when = datetime.fromisoformat(summary["lastRefreshTime"])
            refreshed.add_metric(labels_of(summary, names), when.timestamp())
    return [*metrics, refreshed]


def labels_of(summary: dict, names: Names) -> list[str]:
    return cluster_labels(names, str(summary.get("clusterExtId", "")))


def collect_stigs(client: Client, names: Names) -> list[Metric]:
    return stig_metrics(client.read_list(STIGS), names)


def stig_metrics(stigs: list[dict], names: Names) -> list[Metric]:
    failed = GaugeMetricFamily(
        "nutscope_security_stig_control_failed",
        "Always 1. One series per STIG control (rule) that a cluster fails. status is "
        "APPLICABLE for a plain failure and NEEDS_REVIEW when someone has to check by "
        "hand. Source: security stigs, ruleId, title, severity, status and "
        "affectedClusters.",
        labels=[*LABELS, "rule_id", "severity", "status", "title"],
    )
    for stig in stigs:
        rule = [str(stig.get(field, "")) for field in ("ruleId", "severity", "status", "title")]
        for ext_id in stig.get("affectedClusters") or []:
            failed.add_metric(cluster_labels(names, ext_id) + rule, 1)
    return [failed]


def collect_passwords(client: Client, names: Names) -> list[Metric]:
    return password_metrics(client.read_list(PASSWORDS), names)


def password_metrics(passwords: list[dict], names: Names) -> list[Metric]:
    counts: Counter = Counter()
    expiries: dict[tuple, float] = {}
    for password in passwords:
        account = (
            *cluster_labels(names, str(password.get("clusterExtId", ""))),
            str(password.get("systemType", "")),
            str(password.get("username", "")),
        )
        counts[(*account, str(password.get("status", "")))] += 1
        if "expiryTime" in password:
            expiry = datetime.fromisoformat(password["expiryTime"]).timestamp()
            expiries[account] = min(expiry, expiries.get(account, expiry))

    account_labels = [*LABELS, "system_type", "username"]
    count_metric = GaugeMetricFamily(
        "nutscope_security_system_passwords",
        "Number of system accounts of the cluster with this name, on this kind of system "
        "(AOS, AHV or PC), whose password has this status: DEFAULT, SECURE, NOPASSWD or "
        "MULTIPLE_ISSUES. Source: clustermgmt system-user-passwords, username, "
        "systemType and status.",
        labels=[*account_labels, "status"],
    )
    for key in sorted(counts):
        count_metric.add_metric(key, counts[key])
    expiry_metric = GaugeMetricFamily(
        "nutscope_security_system_password_expiry_timestamp_seconds",
        "Unix time at which the password of this system account expires. When several "
        "machines of the cluster have the account, the earliest. Source: clustermgmt "
        "system-user-passwords, expiryTime.",
        labels=account_labels,
    )
    for account in sorted(expiries):
        expiry_metric.add_metric(account, expiries[account])
    return [count_metric, expiry_metric]


def collect_certificates(client: Client, names: Names) -> list[Metric]:
    certificates = {ext_id: client.read_one(certificate_path(ext_id)) for ext_id in sorted(names)}
    return certificate_metrics(certificates, names)


def certificate_metrics(certificates: dict[str, dict], names: Names) -> list[Metric]:
    expiry_metric = GaugeMetricFamily(
        "nutscope_security_certificate_expiry_timestamp_seconds",
        "Unix time at which the SSL certificate of the cluster expires: the one its web "
        "console and API present. Prism Central returns the certificate, not the date: "
        "the date is the notAfter field inside it. Source: clustermgmt cluster "
        "ssl-certificate, publicCertificate.",
        labels=LABELS,
    )
    for ext_id, answer in certificates.items():
        pem = answer.get("publicCertificate")
        if pem:
            certificate = x509.load_pem_x509_certificate(pem.encode())
            expiry = certificate.not_valid_after_utc.timestamp()
            expiry_metric.add_metric(cluster_labels(names, ext_id), expiry)
    return [expiry_metric]
