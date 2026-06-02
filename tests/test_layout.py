"""Layout invariants: the M1 ingest skeleton must ship a specific set of files."""

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

REQUIRED = [
    "compose.yaml",
    "otel-collector/config.yaml",
    "prometheus/prometheus.yml",
    "clickhouse/init.sql",
    "postgres/init.sql",
    "Caddyfile",
    "scripts/start-cfo-server.sh",
    # M2 — OIDC auth + user provisioning
    "web/Dockerfile",
    "web/requirements.txt",
    "web/cfo_web/__init__.py",
    "web/cfo_web/app.py",
    "mock-oidc/Dockerfile",
    "mock-oidc/requirements.txt",
    "mock-oidc/mock_oidc/__init__.py",
    "mock-oidc/mock_oidc/app.py",
    "requirements-dev.txt",
]


def test_required_files_exist():
    missing = [p for p in REQUIRED if not (REPO / p).is_file()]
    assert not missing, f"missing: {missing}"
