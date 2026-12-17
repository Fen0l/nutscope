import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from nutscope import __version__
from site_catalog import alert_names

REPO = Path(__file__).resolve().parent.parent
CHART = REPO / "charts" / "nutscope"
DASHBOARDS = sorted(REPO.glob("dashboards/*.json"))
ALERTS = sorted(REPO.glob("alerts/*.yaml"))

IMAGE = ["image.registry=registry.example.com"]
ONE_PRISM_CENTRAL = [
    *IMAGE,
    "prismCentral.host=pc.example.com",
    "prismCentral.credentialSecret=nutscope-credential",
]
SEVERAL_PRISM_CENTRALS = [*IMAGE, "configSecret=nutscope-config"]

needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


def helm_template(settings: list[str]) -> subprocess.CompletedProcess:
    command = ["helm", "template", "test", str(CHART)]
    for setting in settings:
        command += ["--set", setting]
    return subprocess.run(command, capture_output=True, text=True)


def render(settings: list[str]) -> str:
    result = helm_template(settings)
    assert result.returncode == 0, result.stderr
    return result.stdout


def kinds(rendered: str) -> list[str]:
    return sorted(re.findall(r"^kind: (\w+)$", rendered, flags=re.MULTILINE))


def test_the_version_is_the_same_everywhere():
    pyproject = (REPO / "pyproject.toml").read_text()
    chart = (CHART / "Chart.yaml").read_text()

    assert re.search(r'^version = "(.+)"$', pyproject, flags=re.MULTILINE).group(1) == __version__
    assert re.search(r"^version: (.+)$", chart, flags=re.MULTILINE).group(1) == __version__
    assert re.search(r'^appVersion: "(.+)"$', chart, flags=re.MULTILINE).group(1) == __version__


def test_the_chart_reads_the_folders_of_the_repository():
    assert (CHART / "dashboards").resolve() == REPO / "dashboards"
    assert (CHART / "alerts").resolve() == REPO / "alerts"


@needs_helm
def test_by_default_the_chart_gives_one_pod_and_its_service():
    rendered = render(ONE_PRISM_CENTRAL)

    assert kinds(rendered) == ["Deployment", "Service"]
    assert "replicas: 1" in rendered
    assert "type: Recreate" in rendered
    assert "enableServiceLinks: false" in rendered


@needs_helm
def test_the_registry_is_the_only_value_to_change_for_another_registry():
    rendered = render(ONE_PRISM_CENTRAL)

    assert f"image: registry.example.com/nutscope:{__version__}" in rendered


@needs_helm
def test_without_a_registry_the_image_is_a_local_one():
    rendered = render(ONE_PRISM_CENTRAL[1:])

    assert f"image: nutscope:{__version__}" in rendered


@needs_helm
def test_one_prism_central_is_given_by_variables_and_the_secret():
    rendered = render(ONE_PRISM_CENTRAL)

    assert 'value: "pc.example.com"' in rendered
    assert rendered.count("name: nutscope-credential") == 3
    assert "--config" not in rendered


@needs_helm
def test_several_prism_centrals_are_given_by_a_file_and_no_variable():
    rendered = render(SEVERAL_PRISM_CENTRALS)

    assert "--config=/etc/nutscope/config/nutscope.toml" in rendered
    assert "secretName: nutscope-config" in rendered
    assert "name: NUTSCOPE_" not in rendered


@needs_helm
@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (IMAGE, "set prismCentral.host"),
        ([*ONE_PRISM_CENTRAL, "configSecret=nutscope-config"], "not both"),
        ([*IMAGE, "prismCentral.host=pc.example.com"], "set prismCentral.credentialSecret"),
    ],
)
def test_values_that_cannot_work_are_refused(settings: list[str], message: str):
    result = helm_template(settings)

    assert result.returncode != 0
    assert message in result.stderr


@needs_helm
def test_every_alert_rule_is_in_the_prometheus_rule():
    rendered = render([*ONE_PRISM_CENTRAL, "prometheusRule.enabled=true"])
    names = [name for path in ALERTS for name in alert_names(path.read_text())]

    assert kinds(rendered) == ["Deployment", "PrometheusRule", "Service"]
    assert sorted(re.findall(r"- alert: (\w+)", rendered)) == sorted(names)
    assert "{{ $labels." in rendered


@needs_helm
def test_every_dashboard_is_a_config_map_with_the_same_content():
    rendered = render([*ONE_PRISM_CENTRAL, "dashboards.enabled=true"])
    found = dict(re.findall(r"^  nutscope-(\S+\.json): (.+)$", rendered, flags=re.MULTILINE))

    assert kinds(rendered).count("ConfigMap") == len(DASHBOARDS)
    assert rendered.count('grafana_dashboard: "1"') == len(DASHBOARDS)
    assert sorted(found) == [path.name for path in DASHBOARDS]
    for path in DASHBOARDS:
        assert json.loads(json.loads(found[path.name])) == json.loads(path.read_text())


@needs_helm
def test_the_service_monitor_selects_the_service():
    rendered = render([*ONE_PRISM_CENTRAL, "serviceMonitor.enabled=true"])

    assert kinds(rendered) == ["Deployment", "Service", "ServiceMonitor"]
    assert "- port: metrics" in rendered
