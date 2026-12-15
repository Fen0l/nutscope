import json
import re
from pathlib import Path

import pytest

from site_catalog import alert_group_text, alert_names, build, catalog, flow, registry, source
from site_screenshots import place

REPO = Path(__file__).resolve().parent.parent
DASHBOARDS = sorted(REPO.glob("dashboards/*.json"))
ALERTS = sorted(REPO.glob("alerts/*.yaml"))

ALERT_FILE = """# A comment.
groups:
  - name: nutscope-example
    rules:
      - alert: NutanixFirst
        expr: nutscope_example == 1
      - alert: NutanixSecond
        expr: nutscope_example == 2
"""


def test_panels_go_left_to_right_and_a_panel_that_does_not_fit_starts_a_line():
    sizes = [(6, 5), (6, 5), (6, 5), (6, 5), (24, 8), (12, 4), (12, 6), (24, 3)]

    assert flow(sizes) == [(0, 0), (6, 0), (12, 0), (18, 0), (0, 5), (0, 13), (12, 13), (0, 19)]


def test_the_text_of_an_alert_file_is_what_follows_its_groups_line():
    text = alert_group_text(ALERT_FILE)

    assert text.startswith("  - name: nutscope-example\n")
    assert text.endswith("expr: nutscope_example == 2\n")


def test_an_alert_file_without_a_groups_line_is_refused():
    with pytest.raises(ValueError):
        alert_group_text("rules:\n  - alert: NutanixFirst\n")


def test_the_names_of_the_rules_are_read_from_the_text():
    assert alert_names(ALERT_FILE) == ["NutanixFirst", "NutanixSecond"]


def test_the_catalog_has_one_area_per_dashboard_with_its_panels_as_shipped():
    areas = catalog(REPO)["areas"]

    assert [area["key"] for area in areas] == [path.stem for path in DASHBOARDS]
    for area, path in zip(areas, DASHBOARDS, strict=True):
        dashboard = json.loads(path.read_text())
        assert area["panels"] == dashboard["panels"]
        assert dashboard["title"] == "Nutanix / " + area["title"]


def test_an_area_carries_the_alert_rules_of_the_file_with_its_name():
    lifecycle = next(area for area in catalog(REPO)["areas"] if area["key"] == "lifecycle")

    assert "NutanixLcmUpdatesAvailable" in lifecycle["alert_names"]
    assert lifecycle["alert_text"].startswith("  - name: nutscope-lifecycle\n")
    assert lifecycle["uses_cluster"] is True


def test_the_catalog_carries_the_variables_the_settings_and_the_exporter_rules():
    built = catalog(REPO)

    assert built["variables"]["datasource"]["type"] == "datasource"
    assert built["variables"]["cluster"]["type"] == "query"
    assert built["settings"]["time"] == {"from": "now-7d", "to": "now"}
    assert built["settings"]["refresh"] == "5m"
    assert built["exporter_alert_text"].startswith("  - name: nutscope-exporter\n")


def variables_of(path: Path) -> dict[str, dict]:
    templating = json.loads(path.read_text())["templating"]["list"]
    return {variable["name"]: variable for variable in templating}


def test_every_alert_file_has_one_group_named_after_the_file():
    for path in ALERTS:
        text = path.read_text()
        assert len(re.findall(r"^groups:[ \t]*$", text, re.M)) == 1, path.name
        assert text.count("  - name: ") == 1, path.name
        assert f"  - name: nutscope-{path.stem}\n" in text, path.name


def test_every_alert_file_but_the_one_of_the_exporter_has_a_dashboard_of_its_name():
    dashboards = {path.stem for path in DASHBOARDS}

    assert {path.stem for path in ALERTS} - dashboards == {"exporter"}


def test_every_dashboard_has_the_same_variables():
    datasource = variables_of(REPO / "dashboards/lifecycle.json")["datasource"]
    cluster = variables_of(REPO / "dashboards/lifecycle.json")["cluster"]
    prism_central = variables_of(REPO / "dashboards/lifecycle.json")["pc"]

    for path in DASHBOARDS:
        variables = variables_of(path)
        assert set(variables) <= {"datasource", "pc", "cluster", "vm"}, path.name
        assert variables["datasource"] == datasource, path.name
        assert variables["pc"] == prism_central, path.name
        assert variables.get("cluster", cluster) == cluster, path.name


def test_every_dashboard_has_the_same_refresh_tags_and_schema_version():
    def settings(path: Path) -> tuple:
        dashboard = json.loads(path.read_text())
        return dashboard["refresh"], dashboard["tags"], dashboard["schemaVersion"]

    for path in DASHBOARDS:
        assert settings(path) == settings(DASHBOARDS[0]), path.name


def test_every_dashboard_is_laid_out_left_to_right_line_after_line():
    for path in DASHBOARDS:
        grid = [panel["gridPos"] for panel in json.loads(path.read_text())["panels"]]
        shipped = [(place["x"], place["y"]) for place in grid]
        assert flow([(place["w"], place["h"]) for place in grid]) == shipped, path.name


def test_no_dashboard_has_a_row_and_nothing_links_to_a_dashboard_by_uid():
    for path in DASHBOARDS:
        panels = json.loads(path.read_text())["panels"]
        assert all(panel["type"] != "row" for panel in panels), path.name
    for path in [*DASHBOARDS, *ALERTS]:
        assert "/d/" not in path.read_text(), path.name


def test_the_website_is_built_with_its_pages_its_downloads_and_its_catalog(tmp_path):
    out = tmp_path / "_site"
    (out / "left-over.html").parent.mkdir()
    (out / "left-over.html").write_text("from an earlier build")

    build(REPO, out)

    assert not (out / "left-over.html").exists()
    pages = ("index.html", "exporter.html", "dashboards.html", "build.html")
    for name in (*pages, "style.css", "builder.js"):
        assert (out / name).is_file(), name
    assert (out / "dashboards/lifecycle.json").is_file()
    assert (out / "alerts/exporter.yaml").is_file()
    assert (out / "screenshots/overview.png").is_file()
    assert json.loads((out / "catalog.json").read_text()) == catalog(REPO)


def test_a_dashboard_without_an_alert_file_and_without_cluster_is_an_area_too(tmp_path):
    (tmp_path / "dashboards").mkdir()
    (tmp_path / "alerts").mkdir()
    dashboard = json.loads((REPO / "dashboards/iam.json").read_text())
    (tmp_path / "dashboards/alone.json").write_text(json.dumps(dashboard))
    (tmp_path / "alerts/exporter.yaml").write_text((REPO / "alerts/exporter.yaml").read_text())

    (alone,) = catalog(tmp_path)["areas"]

    assert alone["key"] == "alone"
    assert alone["alert_names"] == []
    assert alone["alert_text"] == ""
    assert alone["uses_cluster"] is False
    assert alone["screenshot"] is False


def test_an_area_says_whether_the_site_has_a_picture_of_its_dashboard():
    overview = next(area for area in catalog(REPO)["areas"] if area["key"] == "overview")

    assert overview["screenshot"] is True


def test_every_panel_has_the_picture_that_the_builder_shows():
    for area in catalog(REPO)["areas"]:
        for panel in area["panels"]:
            picture = REPO / "site/screenshots/panels" / f"{area['key']}-{panel['id']}.png"
            assert picture.is_file(), picture.name


def test_a_panel_is_cut_from_the_picture_at_its_place_on_the_grid():
    assert place({"x": 0, "y": 0, "w": 4, "h": 4}) == "255x144+16+65"
    assert place({"x": 20, "y": 4, "w": 4, "h": 2}) == "255x68+1329+217"


def test_the_registry_is_under_the_owner_of_the_repository_in_lower_case():
    assert registry({"GITHUB_REPOSITORY_OWNER": "Some0wner"}) == "ghcr.io/some0wner"
    assert registry({}) == "ghcr.io/fen0l"


def test_the_address_to_clone_is_the_repository_that_builds_the_site():
    assert (
        source({"GITHUB_REPOSITORY": "someone/nutscope"}) == "https://github.com/someone/nutscope"
    )
    assert source({}) == "https://github.com/Fen0l/nutscope"


def test_the_pages_write_the_addresses_only_where_the_script_can_replace_them():
    for page in sorted((REPO / "site").glob("*.html")):
        text = page.read_text()
        text = text.replace(f'<span class="registry">{registry({})}</span>', "")
        text = text.replace(f'<span class="source">{source({})}</span>', "")
        assert re.findall(r"ghcr\.io|github\.com", text) == [], page.name
