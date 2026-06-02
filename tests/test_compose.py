"""compose.yaml invariants: exact service set, pinned images, host port mapping."""

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
COMPOSE = REPO / "compose.yaml"

EXPECTED_SERVICES = {"otel-collector", "prometheus", "clickhouse", "postgres", "caddy"}


def _load():
    return yaml.safe_load(COMPOSE.read_text())


def test_services_match_expected_set():
    services = _load().get("services", {})
    assert set(services.keys()) == EXPECTED_SERVICES, (
        f"unexpected services: {set(services.keys()) ^ EXPECTED_SERVICES}"
    )


def test_no_out_of_scope_services():
    services = set(_load().get("services", {}).keys())
    forbidden = {"web", "redis", "tempo", "grafana", "fastapi"}
    leaked = services & forbidden
    assert not leaked, f"M1 forbids these services: {leaked}"


def test_every_image_is_pinned():
    services = _load().get("services", {})
    unpinned = []
    for name, svc in services.items():
        image = svc.get("image", "")
        if not image:
            unpinned.append((name, "no image"))
            continue
        if ":" not in image or image.endswith(":latest"):
            unpinned.append((name, image))
        elif not re.search(r":[\w][\w.\-]+$", image):
            unpinned.append((name, image))
    assert not unpinned, f"unpinned images: {unpinned}"


def test_caddy_publishes_host_port_7780():
    caddy = _load()["services"]["caddy"]
    ports = caddy.get("ports", [])
    assert any(str(p).startswith("7780:") for p in ports), f"caddy ports={ports}"


def test_postgres_runs_init_sql():
    pg = _load()["services"]["postgres"]
    vols = pg.get("volumes", [])
    assert any("postgres/init.sql" in str(v) and "docker-entrypoint-initdb.d" in str(v) for v in vols), (
        f"postgres must mount postgres/init.sql into /docker-entrypoint-initdb.d/; got {vols}"
    )


def test_clickhouse_runs_init_sql():
    ch = _load()["services"]["clickhouse"]
    vols = ch.get("volumes", [])
    assert any("clickhouse/init.sql" in str(v) and "docker-entrypoint-initdb.d" in str(v) for v in vols), (
        f"clickhouse must mount clickhouse/init.sql into /docker-entrypoint-initdb.d/; got {vols}"
    )
