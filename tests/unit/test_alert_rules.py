"""Alert emails show only labels (infrastructure/monitoring/grafana/provisioning/alerting)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
RULES = [rule for group in yaml.safe_load(
    (ROOT / "infrastructure/monitoring/prometheus/alerts.yml").read_text())["groups"]
    for rule in group["rules"]]


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule["alert"])
def test_an_alert_has_what_its_email_shows(rule):
    assert rule["labels"]["severity"] in {"critical", "warning", "info"}
    assert rule["labels"]["summary"]
    # A changing value in a label would make a new alert, and a new email, each time.
    assert "$value" not in str(rule["labels"])


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule["alert"])
def test_the_runbook_explains_every_alert(rule):
    assert f"| `{rule['alert']}` |" in (ROOT / "docs/operations/runbook.md").read_text()


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule["alert"])
def test_a_label_used_in_the_summary_survives_the_expression(rule):
    """`max(...)` without `by` drops every label, and the summary would have a gap."""
    for label in re.findall(r"\$labels\.(\w+)", rule["labels"]["summary"]):
        aggregated = re.search(r"\b(sum|max|min|avg|count)\b", rule["expr"])
        assert not aggregated or f"by ({label})" in rule["expr"]


def test_rules_and_dashboard_only_use_metrics_that_exist():
    """A renamed metric makes an alert that never fires and an empty panel, without any error."""
    dashboard = json.loads((ROOT / "infrastructure/monitoring/grafana/dashboards/aurora-operations.json").read_text())
    expressions = [rule["expr"] for rule in RULES] + [
        target["expr"] for panel in dashboard["panels"] for target in panel.get("targets", [])]
    used = {name for expr in expressions for name in re.findall(r"\baurora_\w+", expr)}
    code = "".join(p.read_text() for folder in ("backend", "workers") for p in (ROOT / folder).rglob("*.py"))
    defined = set(re.findall(r"""["'](aurora_[a-z_]+)["']""", code))
    assert len(used) > 10
    assert {name for name in used if re.sub("_bucket$", "", name) not in defined} == set()


def test_dashboard_panels_have_their_own_ids_and_places():
    panels = json.loads((ROOT / "infrastructure/monitoring/grafana/dashboards/aurora-operations.json").read_text())["panels"]
    assert len({p["id"] for p in panels}) == len(panels)
    cells = [(x, y) for p in panels for g in [p["gridPos"]]
             for x in range(g["x"], g["x"] + g["w"]) for y in range(g["y"], g["y"] + g["h"])]
    assert len(set(cells)) == len(cells)
