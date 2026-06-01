"""Prometheus config invariants — scrape the collector + retain 90d via compose command."""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent


def test_scrape_targets_collector_8889():
    cfg = yaml.safe_load((REPO / "prometheus" / "prometheus.yml").read_text())
    scrapes = cfg.get("scrape_configs", [])
    targets = []
    for job in scrapes:
        for sc in job.get("static_configs", []):
            targets.extend(sc.get("targets", []))
    assert any("otel-collector:8889" in t for t in targets), (
        f"Prometheus must scrape otel-collector:8889; got {targets}"
    )


def test_compose_sets_90d_retention():
    compose = yaml.safe_load((REPO / "compose.yaml").read_text())
    cmd = compose["services"]["prometheus"].get("command", [])
    joined = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
    assert "--storage.tsdb.retention.time=90d" in joined, (
        f"prometheus must run with 90d retention; got command: {cmd}"
    )
