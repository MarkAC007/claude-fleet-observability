"""compose.yaml invariants: exact service set, pinned images, host port mapping."""

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
COMPOSE = REPO / "compose.yaml"

EXPECTED_SERVICES = {
    "otel-collector",
    "prometheus",
    "clickhouse",
    "postgres",
    "caddy",
    # M2 additions
    "web",
    "mock-oidc",
}


def _load():
    return yaml.safe_load(COMPOSE.read_text())


def test_services_match_expected_set():
    services = _load().get("services", {})
    assert set(services.keys()) == EXPECTED_SERVICES, (
        f"unexpected services: {set(services.keys()) ^ EXPECTED_SERVICES}"
    )


def test_no_out_of_scope_services():
    # M2 admits web + mock-oidc; redis/tempo/grafana remain deferred.
    services = set(_load().get("services", {}).keys())
    forbidden = {"redis", "tempo", "grafana"}
    leaked = services & forbidden
    assert not leaked, f"M2 forbids these services: {leaked}"


def test_every_image_is_pinned():
    # web + mock-oidc are built from local Dockerfiles (no image: key); those
    # are pinned at the FROM line — covered by test_web_dockerfile / test_mock_oidc_dockerfile.
    services = _load().get("services", {})
    unpinned = []
    for name, svc in services.items():
        if "build" in svc and "image" not in svc:
            continue
        image = svc.get("image", "")
        if not image:
            unpinned.append((name, "no image"))
            continue
        if ":" not in image or image.endswith(":latest"):
            unpinned.append((name, image))
        elif not re.search(r":[\w][\w.\-]+$", image):
            unpinned.append((name, image))
    assert not unpinned, f"unpinned images: {unpinned}"


def test_web_service_builds_from_local_dockerfile_and_exposes_8000():
    web = _load()["services"]["web"]
    build = web.get("build")
    assert build, "web must build the local Dockerfile"
    if isinstance(build, str):
        build_ctx = build
        dockerfile = ""
    else:
        build_ctx = build.get("context", "")
        dockerfile = build.get("dockerfile", "")
    # M5 shifted to repo-root context with `dockerfile: web/Dockerfile`.
    # M2-M4 used `./web` as the context. Either is acceptable as long as
    # the Dockerfile is the one in `./web/`.
    legacy_ctx = build_ctx in ("./web", "web", "./web/")
    new_ctx_with_dockerfile = (
        build_ctx in (".", "./") and "web/Dockerfile" in dockerfile
    )
    assert legacy_ctx or new_ctx_with_dockerfile, (
        f"web build must use ./web context OR root context + web/Dockerfile; "
        f"got context={build_ctx!r} dockerfile={dockerfile!r}"
    )
    expose = [str(p) for p in web.get("expose", [])]
    assert "8000" in expose, f"web must expose 8000 (not publish); expose={expose}"
    # Host-port publish for web is forbidden — Caddy is the only public surface.
    assert not web.get("ports"), (
        f"web must NOT publish host ports; ports={web.get('ports')}"
    )


def test_mock_oidc_service_builds_from_local_dockerfile():
    moidc = _load()["services"]["mock-oidc"]
    build = moidc.get("build")
    assert build, "mock-oidc must build: ./mock-oidc"
    build_ctx = build if isinstance(build, str) else build.get("context", "")
    assert "./mock-oidc" in build_ctx or build_ctx == "./mock-oidc", (
        f"mock-oidc build context: {build_ctx}"
    )
    expose = [str(p) for p in moidc.get("expose", [])]
    assert "8080" in expose, f"mock-oidc must expose 8080; expose={expose}"
    assert not moidc.get("ports"), (
        f"mock-oidc must NOT publish host ports; ports={moidc.get('ports')}"
    )


def test_web_depends_on_postgres_and_mock_oidc():
    web = _load()["services"]["web"]
    deps = web.get("depends_on") or {}
    if isinstance(deps, list):
        deps = {d: {} for d in deps}
    assert "postgres" in deps, f"web must depend on postgres; depends_on={deps}"
    assert "mock-oidc" in deps, f"web must depend on mock-oidc; depends_on={deps}"


def test_caddy_publishes_host_port_7780():
    caddy = _load()["services"]["caddy"]
    ports = caddy.get("ports", [])
    assert any(str(p).startswith("7780:") for p in ports), f"caddy ports={ports}"


def test_postgres_runs_init_sql():
    pg = _load()["services"]["postgres"]
    vols = pg.get("volumes", [])
    assert any(
        "postgres/init.sql" in str(v) and "docker-entrypoint-initdb.d" in str(v)
        for v in vols
    ), (
        f"postgres must mount postgres/init.sql into /docker-entrypoint-initdb.d/; got {vols}"
    )


def test_clickhouse_runs_init_sql():
    ch = _load()["services"]["clickhouse"]
    vols = ch.get("volumes", [])
    assert any(
        "clickhouse/init.sql" in str(v) and "docker-entrypoint-initdb.d" in str(v)
        for v in vols
    ), (
        f"clickhouse must mount clickhouse/init.sql into /docker-entrypoint-initdb.d/; got {vols}"
    )
