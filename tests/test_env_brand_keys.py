"""M7 step 1: ORG_* env vars in .env.example + compose.yaml web.environment,
and ./brand/ → /app/brand:ro bind mount on the web service.

DESIGN §8 (Branding) names seven env vars: ORG_NAME, ORG_LOGO_URL,
ORG_FAVICON_URL, ORG_PRIMARY, ORG_ACCENT, ORG_DOMAIN, ORG_LOGIN_TAGLINE.
The dashboard SPA + login page consume these via /api/brand.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
ENV_EXAMPLE = REPO / ".env.example"
COMPOSE = REPO / "compose.yaml"

ORG_KEYS = (
    "ORG_NAME",
    "ORG_LOGO_URL",
    "ORG_FAVICON_URL",
    "ORG_PRIMARY",
    "ORG_ACCENT",
    "ORG_DOMAIN",
    "ORG_LOGIN_TAGLINE",
)


def _env_keys() -> set[str]:
    """Keys with a `KEY=VALUE` line in .env.example (comments stripped)."""
    keys: set[str] = set()
    for raw in ENV_EXAMPLE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        keys.add(line.split("=", 1)[0].strip())
    return keys


def _web_env() -> dict[str, str]:
    web = yaml.safe_load(COMPOSE.read_text())["services"]["web"]
    env = web.get("environment", {})
    if isinstance(env, list):
        # `- KEY=VALUE` form
        out: dict[str, str] = {}
        for item in env:
            if "=" in item:
                k, v = item.split("=", 1)
                out[k.strip()] = v.strip()
        return out
    assert isinstance(env, dict), (
        f"web.environment must be dict or list; got {type(env)}"
    )
    return {str(k): str(v) for k, v in env.items()}


def test_env_example_has_all_seven_org_keys():
    keys = _env_keys()
    missing = [k for k in ORG_KEYS if k not in keys]
    assert not missing, f"missing ORG_* keys in .env.example: {missing}"


def test_compose_web_passes_all_seven_org_keys():
    env = _web_env()
    missing = [k for k in ORG_KEYS if k not in env]
    assert not missing, f"compose.yaml web.environment missing ORG_* keys: {missing}"


def test_compose_web_org_keys_use_env_var_indirection():
    """Each ORG_* in web.environment must read from the host env via ${ORG_X:-default},
    not be hardcoded. That's how operators override at deploy time per DESIGN §8."""
    env = _web_env()
    bad: list[str] = []
    for k in ORG_KEYS:
        val = env.get(k, "")
        if not val.startswith("${"):
            bad.append(f"{k}={val!r}")
    assert not bad, f"ORG_* env vars must use ${{...:-default}} indirection; got: {bad}"


def test_compose_web_mounts_brand_dir_readonly():
    web = yaml.safe_load(COMPOSE.read_text())["services"]["web"]
    vols = [str(v) for v in web.get("volumes", [])]
    brand = [v for v in vols if "./brand" in v and "/app/brand" in v]
    assert brand, f"web must bind-mount ./brand to /app/brand; volumes={vols}"
    assert any(":ro" in v for v in brand), (
        f"web ./brand mount must be read-only (:ro); got {brand}"
    )


def test_brand_directory_exists_with_gitkeep():
    """The host ./brand/ directory must exist (so the compose bind mount has
    something to mount on a fresh checkout). A .gitkeep keeps it tracked."""
    brand_dir = REPO / "brand"
    assert brand_dir.is_dir(), f"./brand/ must exist (got {brand_dir})"
    assert (brand_dir / ".gitkeep").is_file(), "./brand/.gitkeep must exist"
