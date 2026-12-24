from collections import Counter
from datetime import UTC, date, datetime

from prometheus_client import Metric
from prometheus_client.core import GaugeMetricFamily

from nutscope.clusters import Names, cluster_labels
from nutscope.prism import Client

LICENSES = "/api/licensing/v4.3/config/licenses"
ENTITLEMENTS = "/api/licensing/v4.3/config/entitlements"
COMPLIANCES = "/api/licensing/v4.3/config/compliances"
VIOLATIONS = "/api/licensing/v4.3/config/violations"
SETTINGS = "/api/licensing/v4.3/config/settings"
EULA = "/api/licensing/v4.3/agreements/eula"
ALLOWANCES = "/api/licensing/v4.3/config/allowances"

CONSUMPTION = "$expand=consumptionDetails"

LABELS = ["cluster", "cluster_ext_id"]
LICENSE_FIELDS = ("name", "type", "category", "meter", "scope")
ENTITLEMENT_FIELDS = ("name", "type", "category", "meter")
YES_OR_NO = ("true", "false")
DELETED = "is left out when its isDeleted is true. Not in the published specification."

VIOLATION_LISTS = {
    "nutscope_licensing_capacity_violations": (
        "capacityViolations",
        "capacity violations of the cluster: capacity in use that no licence covers, such "
        "as nodes added after the licences were applied",
    ),
    "nutscope_licensing_expired_licenses": (
        "expiredLicenses",
        "expired licences of the cluster",
    ),
}

FLAGS = {
    "nutscope_licensing_standby": (
        "isStandby",
        "the cluster summary file was downloaded and the licence summary file is not yet uploaded",
    ),
    "nutscope_licensing_license_check_disabled": (
        "isLicenseCheckDisabled",
        "the licence checks of NCC are disabled for the cluster",
    ),
    "nutscope_licensing_ultimate_trial_ended": (
        "hasUltimateTrialEnded",
        "the Ultimate trial of the cluster has ended",
    ),
}


def day_start(day: str) -> float:
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), tzinfo=UTC).timestamp()


def collect_licenses(client: Client, names: Names) -> list[Metric]:
    return license_metrics(client.read_list(LICENSES), names)


def license_metrics(licenses: list[dict], names: Names) -> list[Metric]:
    quantities: dict[tuple, float] = {}
    expiries: dict[tuple, float] = {}
    for license in licenses:
        if license.get("isDeleted"):
            continue
        key = tuple(str(license.get(field, "")) for field in LICENSE_FIELDS)
        if "quantity" in license:
            quantities[key] = quantities.get(key, 0) + license["quantity"]
        if "expiryDate" in license:
            expiry = day_start(license["expiryDate"])
            expiries[key] = min(expiry, expiries.get(key, expiry))

    labels = ["name", "type", "category", "meter", "scope"]
    quantity_metric = GaugeMetricFamily(
        "nutscope_licensing_license_quantity",
        "Quantity of the licences with this name, type, category, meter and scope, added "
        "up. meter is the unit, such as CORES or TIB. Source: licensing licenses, "
        f"quantity. A licence {DELETED}",
        labels=labels,
    )
    for key in sorted(quantities):
        quantity_metric.add_metric(key, quantities[key])
    expiry_metric = GaugeMetricFamily(
        "nutscope_licensing_license_expiry_timestamp_seconds",
        "Unix time at which the licence expires: 00:00 UTC of the date Prism Central "
        "gives. When several licences have this name, type, category, meter and scope, "
        f"the earliest. Source: licensing licenses, expiryDate. A licence {DELETED}",
        labels=labels,
    )
    for key in sorted(expiries):
        expiry_metric.add_metric(key, expiries[key])
    return [quantity_metric, expiry_metric]


def collect_license_consumption(client: Client, names: Names) -> list[Metric]:
    return license_consumption_metrics(client.read_list(LICENSES, query=CONSUMPTION), names)


def license_consumption_metrics(licenses: list[dict], names: Names) -> list[Metric]:
    used: dict[tuple, float] = {}
    for license in licenses:
        if license.get("isDeleted"):
            continue
        fields = tuple(str(license.get(field, "")) for field in LICENSE_FIELDS)
        for consumption in license.get("consumptionDetails") or []:
            if "quantityUsed" in consumption:
                cluster = cluster_labels(names, str(consumption.get("clusterExtId", "")))
                key = (*cluster, *fields)
                used[key] = used.get(key, 0) + consumption["quantityUsed"]

    metric = GaugeMetricFamily(
        "nutscope_licensing_license_used_quantity",
        "Quantity the cluster consumes of the licences with this name, type, category, "
        "meter and scope, added up. meter is the unit, such as CORES or TIB. Source: "
        "licensing licenses read with $expand=consumptionDetails, "
        f"consumptionDetails.quantityUsed and consumptionDetails.clusterExtId. A licence {DELETED}",
        labels=[*LABELS, *LICENSE_FIELDS],
    )
    for key in sorted(used):
        metric.add_metric(key, used[key])
    return [metric]


def collect_entitlements(client: Client, names: Names) -> list[Metric]:
    return entitlement_metrics(client.read_list(ENTITLEMENTS), names)


def entitlement_metrics(entitlements: list[dict], names: Names) -> list[Metric]:
    quantities: dict[tuple, float] = {}
    expiries: dict[tuple, float] = {}
    for entitlement in entitlements:
        cluster = cluster_labels(names, str(entitlement.get("extId", "")))
        for detail in entitlement.get("details") or []:
            if detail.get("isDeleted"):
                continue
            key = (*cluster, *(str(detail.get(field, "")) for field in ENTITLEMENT_FIELDS))
            if "quantity" in detail:
                quantities[key] = quantities.get(key, 0) + detail["quantity"]
            if "earliestExpiryDate" in detail:
                expiry = day_start(detail["earliestExpiryDate"])
                expiries[key] = min(expiry, expiries.get(key, expiry))

    labels = [*LABELS, "name", "type", "category", "meter"]
    quantity_metric = GaugeMetricFamily(
        "nutscope_licensing_entitlement_quantity",
        "Quantity the cluster is entitled to for the licence with this name, type, "
        "category and meter. meter is the unit, such as CORES or TIB. Source: licensing "
        f"entitlements, details.quantity. A line of details {DELETED}",
        labels=labels,
    )
    for key in sorted(quantities):
        quantity_metric.add_metric(key, quantities[key])
    expiry_metric = GaugeMetricFamily(
        "nutscope_licensing_entitlement_expiry_timestamp_seconds",
        "Unix time at which the first entitlement of the cluster for this licence "
        "expires: 00:00 UTC of the date Prism Central gives. Source: licensing "
        f"entitlements, details.earliestExpiryDate. A line of details {DELETED}",
        labels=labels,
    )
    for key in sorted(expiries):
        expiry_metric.add_metric(key, expiries[key])
    return [quantity_metric, expiry_metric]


def collect_compliances(client: Client, names: Names) -> list[Metric]:
    return compliance_metrics(client.read_list(COMPLIANCES), names)


def compliance_metrics(compliances: list[dict], names: Names) -> list[Metric]:
    compliant: dict[tuple, bool] = {}
    for compliance in compliances:
        cluster = cluster_labels(names, str(compliance.get("extId", "")))
        for service in compliance.get("services") or []:
            if "isCompliant" in service:
                key = (*cluster, str(service.get("name", "")), str(service.get("licenseType", "")))
                compliant[key] = service["isCompliant"] and compliant.get(key, True)

    metric = GaugeMetricFamily(
        "nutscope_licensing_service_compliant",
        "1 when the licences of the cluster cover this service, else 0. license_type is "
        "the type of licence the service needs. Source: licensing compliances, "
        "services.isCompliant, services.name and services.licenseType.",
        labels=[*LABELS, "service", "license_type"],
    )
    for key in sorted(compliant):
        metric.add_metric(key, compliant[key])
    return [metric]


def collect_violations(client: Client, names: Names) -> list[Metric]:
    return violation_metrics(client.read_list(VIOLATIONS), names)


def violation_metrics(violations: list[dict], names: Names) -> list[Metric]:
    features: Counter = Counter()
    for violation in violations:
        cluster = cluster_labels(names, str(violation.get("extId", "")))
        for feature in violation.get("featureViolations") or []:
            features[
                (*cluster, str(feature.get("featureId", "")), str(feature.get("name", "")))
            ] += 1

    feature_metric = GaugeMetricFamily(
        "nutscope_licensing_feature_violations",
        "Number of objects of the cluster that use this feature without a licence that "
        "allows it. Source: licensing violations, featureViolations, with its featureId "
        "and name.",
        labels=[*LABELS, "feature_id", "feature"],
    )
    for key in sorted(features):
        feature_metric.add_metric(key, features[key])

    metrics: list[Metric] = [feature_metric]
    for name, (field, what) in VIOLATION_LISTS.items():
        metric = GaugeMetricFamily(
            name, f"Number of {what}. Source: licensing violations, {field}.", labels=LABELS
        )
        for violation in violations:
            if field in violation:
                cluster = cluster_labels(names, str(violation.get("extId", "")))
                metric.add_metric(cluster, len(violation[field] or []))
        metrics.append(metric)
    return metrics


def collect_settings(client: Client, names: Names) -> list[Metric]:
    return setting_metrics(client.read_list(SETTINGS), names)


def setting_metrics(settings: list[dict], names: Names) -> list[Metric]:
    info = GaugeMetricFamily(
        "nutscope_licensing_cluster_info",
        "Always 1. One series per cluster. license_class is PRISM_CENTRAL, APPLIANCE or "
        "SOFTWARE_ONLY. enforcement_policy is ALL or NONE. Source: licensing settings, "
        "licenseClass and enforcementPolicy.",
        labels=[*LABELS, "license_class", "enforcement_policy"],
    )
    for setting in settings:
        cluster = cluster_labels(names, str(setting.get("extId", "")))
        kind = [str(setting.get(field, "")) for field in ("licenseClass", "enforcementPolicy")]
        info.add_metric(cluster + kind, 1)

    metrics: list[Metric] = [info]
    for name, (field, meaning) in FLAGS.items():
        metric = GaugeMetricFamily(
            name, f"1 when {meaning}, else 0. Source: licensing settings, {field}.", labels=LABELS
        )
        for setting in settings:
            if field in setting:
                cluster = cluster_labels(names, str(setting.get("extId", "")))
                metric.add_metric(cluster, setting[field])
        metrics.append(metric)
    return metrics


def collect_eula(client: Client, names: Names) -> list[Metric]:
    return eula_metrics(client.read_one(EULA))


def eula_metrics(eula: dict) -> list[Metric]:
    accepted = GaugeMetricFamily(
        "nutscope_licensing_eula_accepted",
        "1 when the end user licence agreement of Prism Central has at least one "
        "acceptance, 0 when its list of acceptances is empty. Source: licensing eula, "
        "acceptances.",
    )
    acceptances = eula.get("acceptances")
    if isinstance(acceptances, list):
        accepted.add_metric([], int(len(acceptances) > 0))
    return [accepted]


# One request per 100 clusters.
def collect_allowances(client: Client, names: Names) -> list[Metric]:
    return allowance_metrics(client.read_list(ALLOWANCES), names)


def allowance_metrics(allowances: list[dict], names: Names) -> list[Metric]:
    features: Counter = Counter()
    for allowance in allowances:
        if allowance.get("isDeleted"):
            continue
        cluster = cluster_labels(names, str(allowance.get("extId", "")))
        for detail in allowance.get("details") or []:
            value = str(detail.get("value", "")).strip().lower()
            if detail.get("valueType") == "BOOLEAN" and value in YES_OR_NO:
                features[(*cluster, str(detail.get("scope", "")), value)] += 1

    metric = GaugeMetricFamily(
        "nutscope_licensing_allowance_features",
        "Number of features the licences of the cluster allow, allowed true, or do not "
        "allow, allowed false. scope is PC for a feature of Prism Central and PE for a "
        "feature of the cluster. Source: licensing allowances, details with valueType "
        f"BOOLEAN, their value and scope. A cluster {DELETED}",
        labels=[*LABELS, "scope", "allowed"],
    )
    for key in sorted(features):
        metric.add_metric(key, features[key])
    return [metric]
