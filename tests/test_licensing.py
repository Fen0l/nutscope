import json
import re
from pathlib import Path

import pytest

from helpers import EVERYTHING, NAMES, FakePrismCentral, exposition, fixture
from nutscope.licensing import (
    allowance_metrics,
    collect_allowances,
    collect_compliances,
    collect_entitlements,
    collect_eula,
    collect_license_consumption,
    collect_licenses,
    collect_settings,
    collect_violations,
    compliance_metrics,
    entitlement_metrics,
    eula_metrics,
    license_consumption_metrics,
    license_metrics,
    setting_metrics,
    violation_metrics,
)
from nutscope.prism import RequestFailed

LICENSING = {
    "/api/licensing/v4.3/config/licenses": "licensing_licenses.json",
    "/api/licensing/v4.3/config/entitlements": "licensing_entitlements.json",
    "/api/licensing/v4.3/config/compliances": "licensing_compliances.json",
    "/api/licensing/v4.3/config/violations": "licensing_violations.json",
    "/api/licensing/v4.3/config/settings": "licensing_settings.json",
    "/api/licensing/v4.3/agreements/eula": "licensing_eula.json",
    "/api/licensing/v4.3/config/allowances": "licensing_allowances.json",
}
CONSUMPTION = LICENSING | {
    "/api/licensing/v4.3/config/licenses": "licensing_licenses_consumption.json"
}
ALLOWANCES_PATH = "/api/licensing/v4.3/config/allowances"
REPO = Path(__file__).parent.parent
COLLECTORS = (
    collect_licenses,
    collect_license_consumption,
    collect_entitlements,
    collect_compliances,
    collect_violations,
    collect_settings,
    collect_eula,
)
WITHOUT_CLUSTER = {
    "nutscope_licensing_license_quantity",
    "nutscope_licensing_license_expiry_timestamp_seconds",
    "nutscope_licensing_eula_accepted",
}
CLUSTER_A = '{cluster="cluster-a",cluster_ext_id="00000000-0000-4000-8000-00000000000a"}'
PRISM_CENTRAL = '{cluster="prism-central",cluster_ext_id="00000000-0000-4000-8000-00000000000b"}'
NCI_PRO = '{category="PRO",meter="CORES",name="NCI Pro",scope="PE",type="NCI"}'
NUS_PRO = '{category="PRO",meter="TIB",name="NUS Pro",scope="PC_PE",type="NUS"}'


def scrape(collect) -> str:
    metrics = collect(FakePrismCentral(CONSUMPTION).client(), NAMES)
    return exposition(metrics)


def used(cluster: str, licence: str) -> str:
    category, rest = licence[1:-1].split(",", 1)
    return f"{{{category},{cluster[1:-1]},{rest}}}"


def entitled(cluster: str, category: str, rest: str) -> str:
    return f'{{category="{category}",{cluster[1:-1]},{rest}}}'


def test_the_expiry_of_a_licence_is_the_start_of_its_last_day_in_utc():
    output = scrape(collect_licenses)

    assert f"nutscope_licensing_license_expiry_timestamp_seconds{NCI_PRO} 1.7987616e+09" in output


def test_licences_that_differ_only_by_identifier_are_one_series():
    output = scrape(collect_licenses)

    assert f"nutscope_licensing_license_quantity{NUS_PRO} 10.0" in output
    assert f"nutscope_licensing_license_expiry_timestamp_seconds{NUS_PRO} 1.7723232e+09" in output
    assert f"nutscope_licensing_license_quantity{NCI_PRO} 64.0" in output


def test_a_licence_carries_no_cluster_and_no_identifier():
    output = scrape(collect_licenses)

    assert "cluster" not in output
    assert "LIC-" not in output
    assert "00000000-0000-4000-8000" not in output


def test_a_deleted_licence_is_left_out():
    assert "NCM Starter" not in scrape(collect_licenses)
    assert "NCM Starter" not in scrape(collect_entitlements)


def test_what_a_cluster_consumes_of_a_licence_is_reported():
    output = scrape(collect_license_consumption)
    name = "nutscope_licensing_license_used_quantity"

    assert f"{name}{used(CLUSTER_A, NCI_PRO)} 48.0" in output
    assert f"{name}{used(PRISM_CENTRAL, NUS_PRO)} 1.0" in output


def test_what_a_cluster_consumes_of_licences_that_differ_only_by_identifier_is_added_up():
    output = scrape(collect_license_consumption)

    assert f"nutscope_licensing_license_used_quantity{used(CLUSTER_A, NUS_PRO)} 4.0" in output


def test_the_consumption_of_a_deleted_licence_is_left_out():
    output = scrape(collect_license_consumption)

    assert "NCM Starter" not in output
    assert "LIC-" not in output


def test_a_consumption_without_quantity_gives_no_series():
    cluster = "00000000-0000-4000-8000-00000000000a"
    licence = {"name": "NCI Pro", "consumptionDetails": [{"clusterExtId": cluster}]}

    assert license_consumption_metrics([licence], NAMES)[0].samples == []


def test_the_consumption_is_asked_for_in_a_request_of_its_own():
    server = FakePrismCentral(CONSUMPTION)
    client = server.client()

    collect_licenses(client, NAMES)
    collect_license_consumption(client, NAMES)

    assert server.asked == [
        "/api/licensing/v4.3/config/licenses?$page=0&$limit=100",
        "/api/licensing/v4.3/config/licenses?$page=0&$limit=100&$expand=consumptionDetails",
    ]


def test_the_licences_read_the_same_with_and_without_their_consumption():
    plain = json.loads(fixture("licensing_licenses.json"))["data"]
    expanded = json.loads(fixture("licensing_licenses_consumption.json"))["data"]

    assert exposition(license_metrics(expanded, NAMES)) == exposition(license_metrics(plain, NAMES))


def test_the_entitlements_of_each_cluster_are_reported_with_their_quantity():
    output = scrape(collect_entitlements)
    nci = entitled(CLUSTER_A, "PRO", 'meter="CORES",name="NCI Pro",type="NCI"')
    nus = entitled(PRISM_CENTRAL, "PRO", 'meter="TIB",name="NUS Pro",type="NUS"')

    assert f"nutscope_licensing_entitlement_quantity{nci} 64.0" in output
    assert f"nutscope_licensing_entitlement_quantity{nus} 10.0" in output
    assert f"nutscope_licensing_entitlement_expiry_timestamp_seconds{nci} 1.7987616e+09" in output
    assert f"nutscope_licensing_entitlement_expiry_timestamp_seconds{nus} 1.7723232e+09" in output


def test_an_entitlement_without_expiry_date_has_a_quantity_and_no_expiry():
    output = scrape(collect_entitlements)
    none = entitled(CLUSTER_A, "NO_LICENSE", 'meter="$UNKNOWN",name="UNKNOWN",type="PRISM"')

    assert f"nutscope_licensing_entitlement_quantity{none} 0.0" in output
    assert f"nutscope_licensing_entitlement_expiry_timestamp_seconds{none}" not in output


def test_each_service_of_a_cluster_is_compliant_or_not():
    output = scrape(collect_compliances)
    name = "nutscope_licensing_service_compliant"

    assert f'{name}{CLUSTER_A[:-1]},license_type="NCI",service="AOS"}} 1.0' in output
    assert f'{name}{CLUSTER_A[:-1]},license_type="NUS",service="FILE"}} 0.0' in output
    assert f'{name}{PRISM_CENTRAL[:-1]},license_type="NUS",service="OBJECT"}} 1.0' in output


def test_feature_violations_are_counted_per_cluster_and_feature():
    output = scrape(collect_violations)
    name = "nutscope_licensing_feature_violations"
    replication = 'feature="Max replication factor",feature_id="max_replication_factor"'
    compression = 'feature="Inline_compression",feature_id="inline_compression_enabled"'

    assert f"{name}{CLUSTER_A[:-1]},{replication}}} 2.0" in output
    assert f"{name}{CLUSTER_A[:-1]},{compression}}} 1.0" in output


def test_the_object_a_violation_is_about_is_not_a_label():
    assert "example-container" not in scrape(collect_violations)


def test_capacity_violations_and_expired_licences_are_counted_per_cluster():
    output = scrape(collect_violations)

    assert f"nutscope_licensing_capacity_violations{CLUSTER_A} 1.0" in output
    assert f"nutscope_licensing_expired_licenses{CLUSTER_A} 2.0" in output


def test_a_cluster_without_a_list_of_violations_gives_no_series():
    output = scrape(collect_violations)

    assert 'nutscope_licensing_feature_violations{cluster="prism-central"' not in output
    assert f"nutscope_licensing_capacity_violations{PRISM_CENTRAL}" not in output
    assert f"nutscope_licensing_expired_licenses{PRISM_CENTRAL}" not in output


def test_the_licence_class_and_enforcement_policy_of_each_cluster_are_labels():
    output = scrape(collect_settings)
    name = "nutscope_licensing_cluster_info"

    assert (
        f'{name}{CLUSTER_A[:-1]},enforcement_policy="ALL",license_class="APPLIANCE"}} 1.0' in output
    )
    assert (
        f'{name}{PRISM_CENTRAL[:-1]},enforcement_policy="ALL",license_class="PRISM_CENTRAL"}} 1.0'
        in output
    )


def test_the_licensing_settings_are_reported_as_1_or_0():
    output = scrape(collect_settings)

    assert f"nutscope_licensing_ultimate_trial_ended{PRISM_CENTRAL} 1.0" in output
    assert f"nutscope_licensing_ultimate_trial_ended{CLUSTER_A} 0.0" in output
    assert f"nutscope_licensing_standby{CLUSTER_A} 0.0" in output
    assert f"nutscope_licensing_license_check_disabled{CLUSTER_A} 0.0" in output


def test_a_field_that_prism_central_does_not_return_gives_no_series():
    for build in (
        license_metrics,
        license_consumption_metrics,
        entitlement_metrics,
        compliance_metrics,
        violation_metrics,
    ):
        assert all(metric.samples == [] for metric in build([{}], NAMES))
    flags = [metric for metric in setting_metrics([{}], NAMES) if "_info" not in metric.name]
    assert len(flags) == 3
    assert all(metric.samples == [] for metric in flags)


def test_a_cluster_whose_name_is_not_known_is_shown_by_its_identifier():
    unknown = "00000000-0000-4000-8000-0000000000ff"
    services = [{"name": "AOS", "licenseType": "NCI", "isCompliant": True}]

    output = exposition(compliance_metrics([{"extId": unknown, "services": services}], NAMES))

    assert f'cluster="{unknown}",cluster_ext_id="{unknown}"' in output


def test_an_agreement_with_an_acceptance_is_accepted():
    assert "nutscope_licensing_eula_accepted 1.0" in scrape(collect_eula)


def test_an_agreement_with_an_empty_list_of_acceptances_is_not_accepted():
    (accepted,) = eula_metrics({"version": "1.0", "acceptances": []})

    assert [sample.value for sample in accepted.samples] == [0]


def test_an_agreement_without_a_list_of_acceptances_gives_no_series():
    for eula in ({}, {"version": "1.0"}, {"acceptances": None}):
        (accepted,) = eula_metrics(eula)

        assert accepted.samples == []


def test_an_acceptance_without_its_time_counts():
    (accepted,) = eula_metrics({"acceptances": [{}]})

    assert [sample.value for sample in accepted.samples] == [1]


def test_who_accepted_the_agreement_when_and_its_text_are_not_published():
    person = {"userName": "someone", "loginId": "login", "jobTitle": "title", "companyName": "co"}
    eula = {
        "content": "the text",
        "version": "1.0",
        "acceptances": [{"acceptanceTime": "2026-01-10T08:00:00Z", "acceptedBy": person}],
    }

    output = exposition(eula_metrics(eula))

    assert "nutscope_licensing_eula_accepted 1.0" in output
    assert re.findall(r"^nutscope_\w+", output, re.M) == ["nutscope_licensing_eula_accepted"]
    assert "1.768032e+09" not in output
    for word in ("someone", "login", "title", "the text", "{"):
        assert word not in output
    for file in (
        "tests/fixtures/licensing_eula.json",
        "demo/data/api/licensing/v4.3/agreements/eula.json",
    ):
        assert "acceptedBy" not in (REPO / file).read_text()


def test_the_help_text_names_the_field():
    assert "Source: licensing licenses, expiryDate." in scrape(collect_licenses)
    assert "Source: licensing violations, expiredLicenses." in scrape(collect_violations)
    assert "Not in the published specification." in scrape(collect_entitlements)
    assert "Source: licensing eula, acceptances." in scrape(collect_eula)


def test_each_collector_sends_one_request():
    for collect in COLLECTORS:
        server = FakePrismCentral(CONSUMPTION)

        collect(server.client(), NAMES)

        assert len(server.asked) == 1


def everything() -> str:
    return "".join(scrape(collect) for collect in COLLECTORS) + allowances()


def test_the_dashboard_uses_only_metrics_that_are_exposed():
    exposed = set(re.findall(r"^(nutscope_\w+)", everything(), re.M))
    used_there = set(
        re.findall(r"nutscope_licensing_\w+", (REPO / "dashboards/licensing.json").read_text())
    )

    assert used_there
    assert used_there <= exposed


def test_every_metric_is_on_a_panel_of_the_dashboard():
    exposed = set(re.findall(r"^(nutscope_\w+)", everything(), re.M))
    dashboard = (REPO / "dashboards/licensing.json").read_text()

    assert exposed <= set(re.findall(r"nutscope_licensing_\w+", dashboard))


def test_every_query_on_a_metric_of_a_cluster_filters_by_cluster():
    dashboard = json.loads((REPO / "dashboards/licensing.json").read_text())

    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            metrics = re.findall(r"nutscope_licensing_\w+", target["expr"])
            assert metrics, panel["title"]
            for metric in set(metrics) - WITHOUT_CLUSTER:
                assert metric + '{pc=~"$pc",cluster=~"$cluster"' in target["expr"], panel["title"]


def allowances() -> str:
    return scrape(collect_allowances)


def allowance(details: list[dict]) -> list[dict]:
    return [{"extId": "00000000-0000-4000-8000-00000000000a", "details": details}]


def test_features_are_counted_per_cluster_scope_and_allowed_or_not():
    output = allowances()
    name = "nutscope_licensing_allowance_features"

    assert f'{name}{{allowed="true",{CLUSTER_A[1:-1]},scope="PE"}} 2.0' in output
    assert f'{name}{{allowed="false",{CLUSTER_A[1:-1]},scope="PE"}} 1.0' in output
    assert f'{name}{{allowed="false",{CLUSTER_A[1:-1]},scope="PC"}} 1.0' in output
    assert f'{name}{{allowed="true",{PRISM_CENTRAL[1:-1]},scope="PC"}} 2.0' in output


def test_a_feature_is_not_a_label():
    output = allowances()

    assert "feature_id" not in output
    assert "inline_compression_enabled" not in output
    assert "app_monitoring" not in output
    assert "max_nodes" not in output


def test_a_value_that_is_neither_true_nor_false_is_not_counted():
    details = [{"featureId": "x", "valueType": "BOOLEAN", "value": "maybe", "scope": "PC"}]

    assert allowance_metrics(allowance(details), NAMES)[0].samples == []
    assert 'allowed="maybe"' not in allowances()


def test_a_feature_that_carries_a_number_is_not_counted():
    details = [
        {"featureId": "x", "valueType": "INTEGER", "value": "4", "scope": "PE"},
        {"featureId": "y", "valueType": "INTEGER", "value": "true", "scope": "PE"},
    ]

    assert allowance_metrics(allowance(details), NAMES)[0].samples == []


def test_a_detail_of_another_value_type_is_not_counted():
    details = [
        {"featureId": "x", "valueType": "$UNKNOWN", "value": "true", "scope": "PE"},
        {"featureId": "y", "value": "true", "scope": "PE"},
    ]

    assert allowance_metrics(allowance(details), NAMES)[0].samples == []


def test_the_allowances_of_a_deleted_cluster_are_left_out():
    assert "00000000-0000-4000-8000-0000000000fe" not in allowances()


def test_the_name_and_type_of_an_allowance_are_not_published():
    output = allowances()

    assert "example-allowance" not in output
    assert "NUTANIX" not in output


def test_the_allowances_of_a_cluster_whose_name_is_not_known_show_its_identifier():
    unknown = "00000000-0000-4000-8000-0000000000ff"
    details = [{"featureId": "x", "valueType": "BOOLEAN", "value": "true", "scope": "PE"}]

    output = exposition(allowance_metrics([{"extId": unknown, "details": details}], NAMES))

    assert f'cluster="{unknown}",cluster_ext_id="{unknown}"' in output


def test_no_allowance_gives_no_series():
    for answer in ([], [{}], [{"extId": "00000000-0000-4000-8000-00000000000a"}], allowance([])):
        metrics = allowance_metrics(answer, NAMES)

        assert len(metrics) == 1
        assert metrics[0].samples == []


def test_an_answer_without_data_gives_no_series_and_costs_one_request():
    server = FakePrismCentral(EVERYTHING | {ALLOWANCES_PATH: "licensing_allowances_empty.json"})

    metrics = collect_allowances(server.client(), NAMES)

    assert len(metrics) == 1
    assert metrics[0].samples == []
    assert len(server.asked) == 1


def test_the_allowances_cost_one_request():
    server = FakePrismCentral(EVERYTHING | LICENSING)

    collect_allowances(server.client(), NAMES)

    assert server.asked == [f"{ALLOWANCES_PATH}?$page=0&$limit=100"]


def test_allowances_that_prism_central_refuses_fail_the_collector_with_the_status():
    for status in (403, 500):
        server = FakePrismCentral(EVERYTHING | {ALLOWANCES_PATH: status})

        with pytest.raises(RequestFailed) as refused:
            collect_allowances(server.client(), NAMES)

        assert refused.value.status == status
        assert len(server.asked) == 1


def test_the_help_text_of_the_allowances_names_the_field():
    output = allowances()

    assert "Source: licensing allowances, details with valueType BOOLEAN" in output
    assert "Not in the published specification." in output


def test_the_demonstration_has_allowances_for_clusters_it_knows():
    clusters = json.loads(
        (REPO / "demo/data/api/clustermgmt/v4.2/config/clusters.json").read_text()
    )
    answer = json.loads((REPO / f"demo/data{ALLOWANCES_PATH}.json").read_text())
    known = {cluster["extId"]: cluster["name"] for cluster in clusters["data"]}

    assert answer["metadata"]["totalAvailableResults"] == len(answer["data"])
    assert {allowance["extId"] for allowance in answer["data"]} <= set(known)
    assert allowance_metrics(answer["data"], known)[0].samples
