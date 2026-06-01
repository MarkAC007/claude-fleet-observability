"""Anti: M3 must not introduce a new top-level container service.

M3 extends the existing `web` image with a multi-stage Node build for the SPA
plus new Python modules. No new top-level service. The DESIGN §3 container
roster is fixed at M1's set + M2's mock-oidc.
"""

from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parent.parent / "compose.yaml"

# Snapshot from M2 HEAD (before M3 started). Any addition here is a planning bug.
EXPECTED_SERVICES = {
    "otel-collector",
    "prometheus",
    "clickhouse",
    "postgres",
    "caddy",
    "web",
    "mock-oidc",
}


def test_compose_services_unchanged():
    data = yaml.safe_load(COMPOSE.read_text())
    got = set(data.get("services", {}).keys())
    new = got - EXPECTED_SERVICES
    removed = EXPECTED_SERVICES - got
    assert not new and not removed, (
        f"compose service set drifted; new={new}, removed={removed}"
    )


def test_web_service_still_builds_from_local_path():
    data = yaml.safe_load(COMPOSE.read_text())
    web = data["services"]["web"]
    assert "build" in web, "web service must `build:` locally"
    # `build:` can be a string ("./web"), a dict ({context: ./web}), or
    # M5's repo-root context + web/Dockerfile pair.
    if isinstance(web["build"], str):
        ctx = web["build"]
        dockerfile = ""
    else:
        ctx = web["build"].get("context", "")
        dockerfile = web["build"].get("dockerfile", "")
    legacy = ctx == "./web"
    repo_root = ctx in (".", "./") and "web/Dockerfile" in dockerfile
    assert legacy or repo_root, (
        f"web build must use ./web context OR root context + web/Dockerfile; "
        f"got context={ctx!r} dockerfile={dockerfile!r}"
    )


def test_caddy_still_owns_host_port_7780():
    data = yaml.safe_load(COMPOSE.read_text())
    caddy = data["services"]["caddy"]
    ports = caddy.get("ports") or []
    assert any("7780" in str(p) for p in ports), (
        "M3 must NOT relocate the dashboard host port from 7780"
    )
