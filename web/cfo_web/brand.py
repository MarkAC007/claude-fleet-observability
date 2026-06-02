"""M7 — env-driven brand resolver (DESIGN §8).

Resolution rule:
    env value (non-empty) > brand-table row value > DESIGN §8 default.

The brand table is a per-field fallback for fields the operator did not pin
in the deploy `.env`. The web container's `/api/brand` endpoint serves the
resolved `BrandConfig` to the SPA bootstrap and to the server-rendered
login page.

There is no per-team or per-workspace branding — single-brand by design.
The `assets_dir` is fixed to the compose bind-mount target (`/app/brand`);
operators cannot relocate it at runtime.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


# DESIGN §8 names seven env vars. The brand-field <-> env-var mapping is
# the only place this knowledge lives — keep it terse and authoritative.
_ENV_KEYS: tuple[tuple[str, str], ...] = (
    ("org_name", "ORG_NAME"),
    ("logo_url", "ORG_LOGO_URL"),
    ("favicon_url", "ORG_FAVICON_URL"),
    ("primary_hex", "ORG_PRIMARY"),
    ("accent_hex", "ORG_ACCENT"),
    ("domain", "ORG_DOMAIN"),
    ("login_tagline", "ORG_LOGIN_TAGLINE"),
)


# Brand-table columns that mirror a BrandConfig field. `domain` and
# `login_tagline` are env-only (no Postgres column); `custom_css` is a
# stored column with no BrandConfig surface (v1 displays but doesn't apply).
_ROW_KEYS: tuple[tuple[str, str], ...] = (
    ("org_name", "org_name"),
    ("logo_url", "logo_url"),
    ("favicon_url", "favicon_url"),
    ("primary_hex", "primary_hex"),
    ("accent_hex", "accent_hex"),
)


@dataclass(frozen=True)
class BrandConfig:
    org_name: str
    logo_url: str
    favicon_url: str
    primary_hex: str
    accent_hex: str
    domain: str
    login_tagline: str
    assets_dir: str


@dataclass(frozen=True)
class BrandRow:
    org_name: str | None = None
    logo_url: str | None = None
    favicon_url: str | None = None
    primary_hex: str | None = None
    accent_hex: str | None = None
    custom_css: str | None = None


DEFAULT_BRAND = BrandConfig(
    org_name="Acme Corp",
    logo_url="/brand/acme-logo.svg",
    favicon_url="/brand/favicon.ico",
    primary_hex="#1e40af",
    accent_hex="#f97316",
    domain="claude.acme.com",
    login_tagline="Engineering observability for our Anthropic deployment.",
    assets_dir="/app/brand",
)


def resolve_brand(env: Mapping[str, str], row: BrandRow | None) -> BrandConfig:
    """Compose a BrandConfig from env vars, the optional DB row, and defaults.

    Per-field resolution: env (non-empty) wins; else row column (non-None);
    else the DESIGN §8 default. `assets_dir` is fixed.
    """
    resolved: dict[str, str] = {"assets_dir": DEFAULT_BRAND.assets_dir}
    for field, env_key in _ENV_KEYS:
        env_val = env.get(env_key, "")
        if env_val:
            resolved[field] = env_val
            continue
        row_val = _row_get(row, field)
        if row_val is not None:
            resolved[field] = row_val
            continue
        resolved[field] = getattr(DEFAULT_BRAND, field)
    return BrandConfig(**resolved)


def env_locked_keys(env: Mapping[str, str]) -> dict[str, bool]:
    """For each BrandConfig field, whether the corresponding env var is set.

    The admin UI uses this to render env-pinned fields as read-only and to
    warn ops when a DB override is being shadowed.
    """
    return {field: bool(env.get(env_key, "")) for field, env_key in _ENV_KEYS}


def _row_get(row: BrandRow | None, field: str) -> str | None:
    if row is None:
        return None
    column = _row_column(field)
    if column is None:
        return None
    val = getattr(row, column, None)
    return val if val else None


def _row_column(field: str) -> str | None:
    for f, col in _ROW_KEYS:
        if f == field:
            return col
    return None
