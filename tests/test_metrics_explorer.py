"""/api/admin/metrics/lookup + /api/filters/hosts."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_SESSION_SECRET", "test")
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "x")
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    import importlib
    import cfo_web.app as app_mod

    importlib.reload(app_mod)
    return TestClient(app_mod.app)


class _FakeProm:
    def __init__(self):
        self.instant_calls: list[str] = []
        self.label_calls: list[str] = []

    def instant(self, promql: str) -> list[dict]:
        self.instant_calls.append(promql)
        if promql == "jeff_verification_probe_ratio":
            return [
                {
                    "metric": {
                        "__name__": "jeff_verification_probe_ratio",
                        "host_name": "mark-macbook-pro",
                        "probe_source": "jeff",
                    },
                    "value": [1780479604.676, "42"],
                }
            ]
        if promql == "last_over_time(stale_metric[1h])":
            return [
                {
                    "metric": {
                        "__name__": "stale_metric",
                        "host_name": "mark-macbook-pro",
                    },
                    "value": [1780479604.676, "1"],
                }
            ]
        return []

    def label_values(self, label: str) -> list[str]:
        self.label_calls.append(label)
        if label == "host_name":
            return ["mark-macbook-pro", "mark-workstation"]
        return []


def _patched(fake):
    return patch(
        "cfo_web.wiring.panel_dependencies",
        return_value={
            "prom": fake,
            "ch": None,
            "teams_by_account_uuid": {},
            "teams_by_enduser_id": {},
        },
    )


def test_metrics_lookup_returns_series_for_valid_name(client):
    fake = _FakeProm()
    with _patched(fake):
        r = client.get(
            "/api/admin/metrics/lookup",
            params={"name": "jeff_verification_probe_ratio"},
            headers={"X-Auth-Role": "admin"},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "jeff_verification_probe_ratio"
    assert body["series_count"] == 1
    series = body["series"][0]
    assert series["labels"]["host_name"] == "mark-macbook-pro"
    assert series["labels"]["probe_source"] == "jeff"
    assert "__name__" not in series["labels"]
    assert series["value"] == "42"


def test_metrics_lookup_rejects_non_admin(client):
    fake = _FakeProm()
    with _patched(fake):
        r = client.get(
            "/api/admin/metrics/lookup",
            params={"name": "any_metric"},
            headers={"X-Auth-Role": "member"},
        )
    assert r.status_code == 403


def test_metrics_lookup_rejects_promql_injection(client):
    fake = _FakeProm()
    with _patched(fake):
        for bad in (
            'foo{job="x"}',
            "foo + bar",
            "vector(1)",
            "up; drop_metric",
            "",
            "foo:bar",
        ):
            r = client.get(
                "/api/admin/metrics/lookup",
                params={"name": bad},
                headers={"X-Auth-Role": "admin"},
            )
            assert r.status_code in (
                400,
                422,
            ), f"input {bad!r} should be 400 or 422, got {r.status_code}"
    assert fake.instant_calls == []


def test_metrics_lookup_unknown_name_returns_empty(client):
    fake = _FakeProm()
    with _patched(fake):
        r = client.get(
            "/api/admin/metrics/lookup",
            params={"name": "nonexistent_metric"},
            headers={"X-Auth-Role": "admin"},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["series_count"] == 0
    assert body["stale"] is False
    assert body["series"] == []


def test_metrics_lookup_falls_back_to_last_over_time_for_stale_probes(client):
    """One-shot probes go stale in Prom after 5 min (default). The lookup
    falls back to last_over_time[1h] so the value still shows up, flagged
    as stale=true."""
    fake = _FakeProm()
    with _patched(fake):
        r = client.get(
            "/api/admin/metrics/lookup",
            params={"name": "stale_metric"},
            headers={"X-Auth-Role": "admin"},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["series_count"] == 1
    assert body["stale"] is True
    # And the fake recorded the fallback query, not just the instant.
    assert "last_over_time(stale_metric[1h])" in fake.instant_calls
    assert "stale_metric" in fake.instant_calls


def test_filters_hosts_returns_sorted_list_for_admin(client):
    fake = _FakeProm()
    with _patched(fake):
        r = client.get(
            "/api/filters/hosts",
            headers={"X-Auth-Role": "admin"},
        )
    assert r.status_code == 200
    assert r.json() == {"hosts": ["mark-macbook-pro", "mark-workstation"]}


def test_filters_hosts_rejects_non_admin(client):
    """Codex review: hostnames often embed user/topology info. Admin-only."""
    fake = _FakeProm()
    with _patched(fake):
        for role in ("member", "viewer", ""):
            r = client.get(
                "/api/filters/hosts",
                headers={"X-Auth-Role": role},
            )
            assert (
                r.status_code == 403
            ), f"role={role!r} should be 403, got {r.status_code}"
