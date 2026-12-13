"""Alert emails show only labels (infrastructure/monitoring/grafana/provisioning/alerting)."""

from __future__ import annotations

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
