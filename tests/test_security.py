from helpers import EVERYTHING, NAMES, FakePrismCentral, exposition
from nutscope.security import (
    collect_certificates,
    collect_passwords,
    collect_stigs,
    collect_summaries,
    summary_metrics,
)

CLUSTER_A = '{cluster="cluster-a",cluster_ext_id="00000000-0000-4000-8000-00000000000a"}'
PRISM_CENTRAL = '{cluster="prism-central",cluster_ext_id="00000000-0000-4000-8000-00000000000b"}'


def scrape(collect=collect_summaries) -> str:
    metrics = collect(FakePrismCentral(EVERYTHING).client(), NAMES)
    return exposition(metrics)


def test_the_counts_of_the_security_dashboard_are_reported_per_cluster():
    output = scrape()

    assert f"nutscope_security_stig_resources_passed{CLUSTER_A} 30.0" in output
    assert f"nutscope_security_stig_resources_failed{CLUSTER_A} 12.0" in output
    assert f"nutscope_security_stig_resources_not_applicable{CLUSTER_A} 5.0" in output
    assert f"nutscope_security_vulnerability_issues{CLUSTER_A} 3.0" in output
    assert f"nutscope_security_password_issues{CLUSTER_A} 1.0" in output
    assert f"nutscope_security_config_issues{CLUSTER_A} 2.0" in output
    assert f"nutscope_security_password_issues{PRISM_CENTRAL} 0.0" in output


def test_the_hardening_settings_are_reported_as_1_or_0():
    output = scrape()

    assert f"nutscope_security_secure_boot_enabled{CLUSTER_A} 0.0" in output
    assert f"nutscope_security_cluster_lockdown_enabled{CLUSTER_A} 0.0" in output
    assert f"nutscope_security_log_forwarding_enabled{CLUSTER_A} 1.0" in output
    assert f"nutscope_security_consent_banner_enabled{CLUSTER_A} 1.0" in output


def test_a_part_that_prism_central_does_not_return_gives_no_series():
    output = scrape()

    assert f"nutscope_security_stig_resources_failed{PRISM_CENTRAL}" not in output
    assert f"nutscope_security_secure_boot_enabled{PRISM_CENTRAL}" not in output
    assert all(metric.samples == [] for metric in summary_metrics([{}], NAMES))


def test_the_time_of_the_last_refresh_is_read_with_its_nanoseconds():
    assert (
        f"nutscope_security_last_refresh_timestamp_seconds{CLUSTER_A} 1.7698265796004" in scrape()
    )


def test_the_help_text_names_the_field():
    assert "Source: security security-summaries, stigSummary.failedCount." in scrape()


def test_every_failed_stig_control_is_a_series_per_cluster_it_affects():
    output = scrape(collect_stigs)

    for cluster in ("cluster-a", "prism-central"):
        assert (
            f'nutscope_security_stig_control_failed{{cluster="{cluster}",cluster_ext_id="' in output
        )
    assert output.count('rule_id="SV-000001r000001_rule",severity="HIGH",status="APPLICABLE"') == 2
    assert (
        output.count('rule_id="SV-000002r000002_rule",severity="MEDIUM",status="NEEDS_REVIEW"') == 1
    )
    assert 'title="An example control to review."' in output


def test_system_accounts_are_counted_per_cluster_and_password_status():
    output = scrape(collect_passwords)
    root = f'{CLUSTER_A[:-1]},status="%s",system_type="AHV",username="root"}}'

    assert f"nutscope_security_system_passwords{root % 'DEFAULT'} 2.0" in output
    assert f"nutscope_security_system_passwords{root % 'SECURE'} 1.0" in output


def test_the_earliest_password_expiry_of_an_account_is_kept():
    output = scrape(collect_passwords)
    root = f'{CLUSTER_A[:-1]},system_type="AHV",username="root"}}'

    assert (
        f"nutscope_security_system_password_expiry_timestamp_seconds{root} 1.7723232e+09" in output
    )


def test_the_expiry_of_the_certificate_of_each_cluster_is_read_from_the_certificate():
    output = scrape(collect_certificates)
    name = "nutscope_security_certificate_expiry_timestamp_seconds"

    assert f"{name}{CLUSTER_A} 1.7987616e+09" in output
    assert f"{name}{PRISM_CENTRAL} 1.7723232e+09" in output


def test_one_certificate_request_is_sent_per_cluster():
    server = FakePrismCentral(EVERYTHING)

    collect_certificates(server.client(), NAMES)

    assert len(server.asked) == 2
    assert all(path.endswith("/ssl-certificate") for path in server.asked)
