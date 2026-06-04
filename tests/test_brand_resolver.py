"""M7 step 2: cfo_web.brand.resolve_brand — env wins, DB row fills gaps, defaults catch the rest.

Resolution rule (DESIGN §8):
  env value (when set, non-empty) > brand-table row value > DESIGN §8 default.

`assets_dir` is fixed to /app/brand (the compose mount target).
"""

from __future__ import annotations

from cfo_web.brand import BrandConfig, BrandRow, DEFAULT_BRAND, resolve_brand

FULL_ENV = {
    "ORG_NAME": "Acme Corp",
    "ORG_LOGO_URL": "/brand/acme-logo.svg",
    "ORG_FAVICON_URL": "/brand/favicon.ico",
    "ORG_PRIMARY": "#1e40af",
    "ORG_ACCENT": "#f97316",
    "ORG_DOMAIN": "claude.acme.com",
    "ORG_LOGIN_TAGLINE": "Engineering observability for our Anthropic deployment.",
}

FULL_ROW = BrandRow(
    org_name="DB Org",
    logo_url="/brand/db-logo.svg",
    favicon_url="/brand/db-favicon.ico",
    primary_hex="#aa0000",
    accent_hex="#00aa00",
    custom_css=".body { font-size: 14px; }",
)


def test_all_defaults_when_env_empty_and_no_row():
    cfg = resolve_brand({}, None)
    assert isinstance(cfg, BrandConfig)
    # The DESIGN §8 defaults must be visible — they are the placeholder Acme example.
    assert cfg.org_name == DEFAULT_BRAND.org_name
    assert cfg.logo_url == DEFAULT_BRAND.logo_url
    assert cfg.favicon_url == DEFAULT_BRAND.favicon_url
    assert cfg.primary_hex == DEFAULT_BRAND.primary_hex
    assert cfg.accent_hex == DEFAULT_BRAND.accent_hex
    assert cfg.domain == DEFAULT_BRAND.domain
    assert cfg.login_tagline == DEFAULT_BRAND.login_tagline
    assert cfg.assets_dir == "/app/brand"


def test_env_only_populates_all_fields():
    cfg = resolve_brand(FULL_ENV, None)
    assert cfg.org_name == "Acme Corp"
    assert cfg.logo_url == "/brand/acme-logo.svg"
    assert cfg.favicon_url == "/brand/favicon.ico"
    assert cfg.primary_hex == "#1e40af"
    assert cfg.accent_hex == "#f97316"
    assert cfg.domain == "claude.acme.com"
    assert (
        cfg.login_tagline == "Engineering observability for our Anthropic deployment."
    )


def test_row_only_populates_overlapping_fields():
    cfg = resolve_brand({}, FULL_ROW)
    # Row covers six of the seven brand fields (no `domain` or `login_tagline`
    # in the brand table — those live only in env).
    assert cfg.org_name == "DB Org"
    assert cfg.logo_url == "/brand/db-logo.svg"
    assert cfg.favicon_url == "/brand/db-favicon.ico"
    assert cfg.primary_hex == "#aa0000"
    assert cfg.accent_hex == "#00aa00"
    # domain + login_tagline fall through to defaults because the row does
    # not have those columns.
    assert cfg.domain == DEFAULT_BRAND.domain
    assert cfg.login_tagline == DEFAULT_BRAND.login_tagline


def test_env_wins_when_both_set():
    cfg = resolve_brand(FULL_ENV, FULL_ROW)
    # Env value is authoritative — DB row is shadowed.
    assert cfg.org_name == "Acme Corp"
    assert cfg.logo_url == "/brand/acme-logo.svg"
    assert cfg.primary_hex == "#1e40af"
    assert cfg.accent_hex == "#f97316"


def test_row_fills_only_env_unset_fields():
    partial_env = {"ORG_NAME": "Env Org Only"}
    cfg = resolve_brand(partial_env, FULL_ROW)
    assert cfg.org_name == "Env Org Only"  # env wins
    # All other fields come from the row.
    assert cfg.logo_url == "/brand/db-logo.svg"
    assert cfg.favicon_url == "/brand/db-favicon.ico"
    assert cfg.primary_hex == "#aa0000"
    assert cfg.accent_hex == "#00aa00"


def test_empty_string_env_value_is_treated_as_unset():
    # Operator who clears an env var ("ORG_PRIMARY=") should fall through to DB
    # or default, not freeze the SPA's CSS variable to "".
    env = dict(FULL_ENV)
    env["ORG_PRIMARY"] = ""
    cfg = resolve_brand(env, FULL_ROW)
    assert cfg.primary_hex == "#aa0000"  # DB row, not empty string


def test_env_locked_returns_keys_that_were_set_in_env():
    from cfo_web.brand import env_locked_keys

    locked = env_locked_keys(FULL_ENV)
    # Maps brand-field names (the BrandConfig attribute names) to True/False.
    assert locked == {
        "org_name": True,
        "logo_url": True,
        "favicon_url": True,
        "primary_hex": True,
        "accent_hex": True,
        "domain": True,
        "login_tagline": True,
    }
    locked_empty = env_locked_keys({})
    assert all(v is False for v in locked_empty.values())
    assert set(locked_empty.keys()) == set(locked.keys())


def test_assets_dir_is_fixed_to_app_brand():
    # The compose bind mount lands at /app/brand; resolver does NOT take this
    # from env (operators don't get to move the mount path at runtime).
    cfg = resolve_brand({"ORG_NAME": "Whatever"}, None)
    assert cfg.assets_dir == "/app/brand"
