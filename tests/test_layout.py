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
]


def test_required_files_exist():
    missing = [p for p in REQUIRED if not (REPO / p).is_file()]
    assert not missing, f"missing: {missing}"
