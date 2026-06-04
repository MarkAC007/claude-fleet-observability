"""FastAPI app entrypoint — claude-fleet-observability dashboard backend (M2).

Wires:
  /healthz                — unauthenticated liveness probe (used by Caddy / runs_end_to_end)
  /auth/forward           — Caddy ForwardAuth target; 200 on session, 401 otherwise
  /auth/login             — branded HTML login page (M7); links to /auth/login/oidc
  /auth/login/oidc        — OIDC kickoff (302 to provider authorize URL)
  /auth/callback          — OIDC code exchange + user provisioning
  /auth/local             — local-account fallback login (bootstrap admin)
  /                       — placeholder dashboard root (panels land in M3)

Routes land incrementally across M2 steps 5–14. Hot-path is one Postgres SELECT
by id on /auth/forward; session is a stateless signed cookie.
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pathlib import Path

from cfo_web.admin import router as admin_router
from cfo_web.agent_api import router as agent_router
from cfo_web.agent_release_store import PgAgentReleaseStore, set_agent_release_store
from cfo_web.agent_tokens import PgAgentTokenStore, set_agent_token_store
from cfo_web.audit_log import PgAuditLogStore, get_audit_log_store, set_audit_log_store
from cfo_web.audit_log_api import router as audit_log_router
from cfo_web.users_api import router as users_router
from cfo_web.brand import resolve_brand
from cfo_web.brand_store import PostgresBrandStore, get_brand_store, set_brand_store
from cfo_web.local_auth import (
    PgLocalStore,
    get_local_store,
    seed_bootstrap_admin,
    set_local_store,
    verify_password,
)
from cfo_web.oidc import fetch_discovery, load_config, make_pkce_pair, make_state_token
from cfo_web.mcp_allowlist_store import PgMcpAllowlistStore, set_mcp_allowlist_store
from cfo_web.mcp_api import router as mcp_router
from cfo_web.settings_store import (
    PgRedactionRulesStore,
    PgTelemetrySettingsStore,
    set_redaction_rules_store,
    set_telemetry_settings_store,
)
from cfo_web.skill_bundle import load_bundle
from cfo_web.skills import router as skills_router, seed_bundle
from cfo_web.skills_store import (
    PgSkillOptinsStore,
    PgSkillsRegistryStore,
    get_skills_store,
    set_optins_store,
    set_skills_store,
)
from cfo_web.metrics_explorer import router as metrics_explorer_router
from cfo_web.panels.cost import cost as cost_panel
from cfo_web.panels.errors import errors as errors_panel
from cfo_web.panels.models import models as models_panel
from cfo_web.panels.plugins import plugins as plugins_panel
from cfo_web.panels.skills import skills as skills_activity_panel
from cfo_web.panels.subagents import subagents as subagents_panel
from cfo_web.panels.filter_options import filter_options
from cfo_web.panels.hooks import hooks_activity
from cfo_web.panels.productivity import productivity
from cfo_web.panels.sessions import sessions as sessions_panel
from cfo_web.panels.summary import summary as summary_panel
from cfo_web.panels.tools import edit_acceptance, latency
from cfo_web.panels.usage_tokens import usage_tokens
from cfo_web.scope import AuthCtx
from cfo_web.traces import query_slow_interactions
from cfo_web.traces_api import router as traces_router
from cfo_web.users import (
    PgUserStore,
    get_user_store,
    set_user_store,
    upsert_from_claims,
)
from cfo_web.wiring import panel_dependencies


def _state_signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(os.environ["CFO_SESSION_SECRET"], salt="oidc-state")


def _session_signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(os.environ["CFO_SESSION_SECRET"], salt="cfo-session")


# GH #85 / CFO-01 + CFO-02: the .env.example placeholders for the session
# secret and agent bearer token are public values. A deployment that
# inherits either default exposes:
#   - CFO_SESSION_SECRET=dev-secret-change-me → any attacker can forge a
#     validly-signed cfo_session cookie impersonating any user id; the
#     pentest landed a full admin session this way.
#   - CFO_AGENT_TOKEN=dev-agent-token-change-me → any attacker can inject
#     metrics + logs into the OTLP ingest pipeline and read the skills
#     manifest.
# Refuse to boot on either default — mirrors the same fail-closed posture
# the bootstrap admin password already gets from operator runbooks.
# Tests opt out via CFO_ALLOW_DEFAULT_SECRETS=1, which is also what dev
# `docker compose up` flips on the dev stack so the .env.example
# placeholders keep working locally without surprising the operator.
_DEFAULT_SESSION_SECRET = "dev-secret-change-me"
_DEFAULT_AGENT_TOKEN = "dev-agent-token-change-me"


def _enforce_secret_guards() -> None:
    if os.environ.get("CFO_ALLOW_DEFAULT_SECRETS", "").lower() in {"1", "true", "yes"}:
        return
    bad: list[str] = []
    if os.environ.get("CFO_SESSION_SECRET") == _DEFAULT_SESSION_SECRET:
        bad.append("CFO_SESSION_SECRET")
    if os.environ.get("CFO_AGENT_TOKEN") == _DEFAULT_AGENT_TOKEN:
        bad.append("CFO_AGENT_TOKEN")
    if bad:
        names = ", ".join(bad)
        raise RuntimeError(
            f"refusing to start: {names} is set to the public default from "
            ".env.example. Generate a strong secret (>=32 bytes CSPRNG) and "
            "set it in your deployment environment, or set "
            "CFO_ALLOW_DEFAULT_SECRETS=1 in trusted dev environments."
        )


_enforce_secret_guards()


SESSION_COOKIE = "cfo_session"
SESSION_MAX_AGE = 60 * 60 * 12  # 12h


# GH #85 / CFO-03: session cookies need `Secure` so they're never sent over
# plaintext HTTP. Set via env so dev `docker compose up` on plain HTTP still
# works without operator intervention; production deployments serving via
# Caddy auto-HTTPS should set CFO_COOKIE_SECURE=1 (or rely on the default,
# which flips to True when CFO_ALLOW_DEFAULT_SECRETS is unset — i.e. in
# any non-dev environment, mirroring the boot-guard's dev-vs-prod signal).
def _cookie_secure() -> bool:
    explicit = os.environ.get("CFO_COOKIE_SECURE")
    if explicit is not None:
        return explicit.lower() in {"1", "true", "yes"}
    return os.environ.get("CFO_ALLOW_DEFAULT_SECRETS", "").lower() not in {
        "1",
        "true",
        "yes",
    }


SKILL_BUNDLE_ROOT = Path(os.environ.get("CFO_SKILL_BUNDLE_ROOT", "/app/skill-bundle"))


def _pg_connect_factory():
    """Yields a psycopg connection bound to CFO_DB_DSN. Caller-side
    `with factory() as conn:` mirrors PostgresBrandStore's contract."""
    from contextlib import contextmanager

    @contextmanager
    def factory():
        import psycopg

        with psycopg.connect(os.environ["CFO_DB_DSN"]) as conn:
            yield conn

    return factory


_INIT_SQL_PATH = Path(__file__).resolve().parent.parent.parent / "postgres" / "init.sql"


def _apply_schema_idempotent(factory) -> None:
    """Apply postgres/init.sql against the live DB on startup.

    The bind-mount entrypoint in compose only fires on first volume init —
    any table added AFTER first init (M2 local_accounts, M4 telemetry_settings,
    M6 cc_agent_claim_codes / agent_release_config, etc.) is missing from
    long-lived deploys. The DDL uses CREATE IF NOT EXISTS everywhere, so this
    is safe to run on every startup. Self-healing schema; no migration tool.
    """
    candidates = [
        _INIT_SQL_PATH,
        Path("/app/postgres/init.sql"),
        Path(__file__).resolve().parent.parent / "postgres" / "init.sql",
    ]
    sql_path = next((p for p in candidates if p.is_file()), None)
    if sql_path is None:
        return
    sql = sql_path.read_text()
    with factory() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # M9.1: when CFO_DB_DSN is set, swap every store to its Pg* impl BEFORE
    # bootstrap seeding runs. Otherwise seeding writes the bootstrap admin
    # row into the InMemory store and the first OIDC login FK-violates against
    # the empty Pg users table (the M9 retro symptom). With no DSN every store
    # stays InMemory; the unit-test path is byte-identical to pre-M9.1.
    if os.environ.get("CFO_DB_DSN"):
        factory = _pg_connect_factory()
        _apply_schema_idempotent(factory)
        set_user_store(PgUserStore(factory))
        set_audit_log_store(PgAuditLogStore(factory))
        set_brand_store(PostgresBrandStore(factory))
        set_skills_store(PgSkillsRegistryStore(factory))
        set_optins_store(PgSkillOptinsStore(factory))
        set_mcp_allowlist_store(PgMcpAllowlistStore(factory))
        set_agent_token_store(PgAgentTokenStore(factory))
        set_agent_release_store(PgAgentReleaseStore(factory))
        set_local_store(PgLocalStore(factory))
        set_telemetry_settings_store(PgTelemetrySettingsStore(factory))
        set_redaction_rules_store(PgRedactionRulesStore(factory))

    # Idempotent bootstrap. No-op when CFO_BOOTSTRAP_ADMIN_* env vars are unset.
    seed_bootstrap_admin(get_user_store(), get_local_store())
    # Idempotent: load_bundle returns [] when manifest.yaml is absent (dev
    # without a built skill-bundle), seed_bundle preserves admin lifecycle.
    seed_bundle(get_skills_store(), load_bundle(SKILL_BUNDLE_ROOT))
    yield


app = FastAPI(title="claude-fleet-observability — web", lifespan=lifespan)


# GH #85 / CFO-03: browser-hardening response headers. The login page
# embeds the brand SVG inline and the SPA loads its bundle from /assets
# (same-origin), so a tight CSP is workable. HSTS is only meaningful
# behind TLS — emitted on every response, but the browser only enforces
# it on HTTPS responses; harmless on plain HTTP responses.
_SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        # `font-src 'self' data:` because the built SPA CSS includes
        # @font-face URLs as data: URIs; without this, fonts fall back to
        # `default-src 'self'` and get blocked (codex review GH #85).
        "font-src 'self' data:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


@app.middleware("http")
async def _security_headers(request, call_next):
    response = await call_next(request)
    for k, v in _SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    return response


app.include_router(admin_router)
app.include_router(skills_router)
app.include_router(mcp_router)
app.include_router(agent_router)
app.include_router(audit_log_router)
app.include_router(users_router)
# GH #29: Tempo-backed routes 404 when CFO_TRACES_ENABLED isn't "true",
# but OpenAPI still advertised them — confusing operators and API
# consumers who saw a documented endpoint that never worked. Always
# register so the 404 path is consistent (no SPA catchall fall-through),
# but exclude from OpenAPI when disabled so /openapi.json only lists
# endpoints the deployment actually serves.
_TRACES_INCLUDED_IN_SCHEMA = (
    os.environ.get("CFO_TRACES_ENABLED", "false").lower() == "true"
)
app.include_router(
    traces_router,
    include_in_schema=_TRACES_INCLUDED_IN_SCHEMA,
)
app.include_router(metrics_explorer_router)

_DIST = Path(__file__).resolve().parent / "static" / "dist"


def _brand_assets_dir() -> str:
    """Where to read /brand/* assets from. Overridable for tests; the
    container always uses /app/brand (the compose bind mount target)."""
    return os.environ.get("CFO_BRAND_ASSETS_DIR", "/app/brand")


def _mount_brand_assets() -> None:
    brand_dir = _brand_assets_dir()
    if not Path(brand_dir).is_dir():
        return
    app.mount(
        "/brand",
        StaticFiles(directory=brand_dir, check_dir=False),
        name="brand-assets",
    )


def _mount_spa() -> None:
    """Mount the React SPA at `/` if a built dist/ directory is present.

    The mount is added LAST so /auth/*, /api/*, /healthz keep their
    precedence over the catch-all static serving.
    """
    if not _DIST.exists() or not (_DIST / "index.html").exists():
        return

    @app.get("/")
    def _spa_root() -> FileResponse:
        return FileResponse(_DIST / "index.html")

    app.mount(
        "/assets",
        StaticFiles(directory=_DIST / "assets", check_dir=False),
        name="spa-assets",
    )
    app.mount(
        "/static",
        StaticFiles(directory=_DIST.parent, check_dir=False),
        name="spa-static",
    )

    # Browser-history catch-all. TanStack Router uses `createBrowserHistory`,
    # so direct navigation or refresh on /admin/users etc. hits the server,
    # not the SPA. Serve index.html for any non-API/non-auth GET so the SPA
    # owns client-side routing. Reserved prefixes return 404 so unmatched API
    # paths (incl. path-traversal attempts) don't accidentally fall through
    # to the SPA HTML.
    _SPA_RESERVED_PREFIXES = (
        "api/",
        "auth/",
        "assets/",
        "static/",
        "brand/",
        "v1/",
        "healthz",
    )

    @app.get("/{full_path:path}")
    def _spa_catchall(full_path: str) -> Response:
        if any(full_path.startswith(p) for p in _SPA_RESERVED_PREFIXES):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return FileResponse(_DIST / "index.html")


@app.get("/healthz")
def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.get("/api/brand")
def api_brand() -> dict:
    """Public, unauthenticated. DESIGN §8: SPA bootstrap + login page consume this
    BEFORE first paint, so it cannot require a session. Returns the resolved
    BrandConfig (env wins, DB row fills gaps, defaults catch the rest)."""
    cfg = resolve_brand(os.environ, get_brand_store().get())
    return {
        "org_name": cfg.org_name,
        "logo_url": cfg.logo_url,
        "favicon_url": cfg.favicon_url,
        "primary_hex": cfg.primary_hex,
        "accent_hex": cfg.accent_hex,
        "domain": cfg.domain,
        "login_tagline": cfg.login_tagline,
        "assets_dir": cfg.assets_dir,
    }


@app.get("/api/me")
def api_me(request: Request) -> JSONResponse:
    """Return the current session's identity for the SPA. The SPA uses the
    role to gate admin-only navigation. 401 if no/expired/invalid session."""
    blob = request.cookies.get(SESSION_COOKIE)
    if not blob:
        return JSONResponse({"error": "unauthenticated"}, status_code=401)
    try:
        payload = json.loads(_session_signer().loads(blob, max_age=SESSION_MAX_AGE))
    except (BadSignature, ValueError):
        return JSONResponse({"error": "invalid_session"}, status_code=401)
    user_id = payload.get("user_id")
    if user_id is None:
        return JSONResponse({"error": "invalid_session"}, status_code=401)
    row = get_user_store().get(user_id)
    if row is None:
        return JSONResponse({"error": "unknown_user"}, status_code=401)
    return JSONResponse(
        {
            "id": row.id,
            "email": row.email,
            "display_name": row.display_name,
            "role": row.role,
        }
    )


@app.get("/auth/forward")
def auth_forward(request: Request) -> Response:
    """Caddy ForwardAuth target.

    Validates the signed session cookie and returns 200 + X-Auth-* headers that
    Caddy copies into the upstream request. Missing / tampered / expired cookie
    → 401, which Caddy turns into a redirect to /auth/login.
    """
    blob = request.cookies.get(SESSION_COOKIE)
    if not blob:
        return JSONResponse({"error": "unauthenticated"}, status_code=401)
    try:
        payload = json.loads(_session_signer().loads(blob, max_age=SESSION_MAX_AGE))
    except (BadSignature, ValueError):
        return JSONResponse({"error": "invalid_session"}, status_code=401)

    user_id = payload.get("user_id")
    if user_id is None:
        return JSONResponse({"error": "invalid_session"}, status_code=401)
    row = get_user_store().get(user_id)
    if row is None:
        return JSONResponse({"error": "unknown_user"}, status_code=401)

    headers = {
        "X-Auth-User-Id": str(row.id),
        "X-Auth-Role": row.role,
        "X-Auth-Account-Uuid": row.account_uuid or "",
        "X-Auth-Enduser-Id": row.enduser_id or "",
    }
    return Response(status_code=200, headers=headers)


def _render_login_page(brand) -> str:
    """Server-side render the branded login page. Zero JS dependency so it
    works without the SPA bundle. HTML-escape every brand value (operator
    input flows into here)."""
    from html import escape

    org_name = escape(brand.org_name)
    tagline = escape(brand.login_tagline)
    logo_url = escape(brand.logo_url)
    favicon_url = escape(brand.favicon_url)
    primary = escape(brand.primary_hex)
    accent = escape(brand.accent_hex)

    # Show the SSO link only when OIDC is configured; otherwise the local
    # form is the only path. `load_config()` raises if env is unset.
    try:
        load_config()
        sso_link = '<a class="sso" href="/auth/login/oidc">Sign in with SSO</a>'
    except Exception:  # noqa: BLE001 — explicit fallthrough
        sso_link = ""

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{org_name}</title>
  <link rel="icon" href="{favicon_url}" />
  <style>
    :root {{
      --brand-primary: {primary};
      --brand-accent: {accent};
    }}
    html, body {{
      margin: 0; padding: 0; min-height: 100vh;
      background: #09090b; color: #fafafa;
      font: 16px/1.4 system-ui, -apple-system, sans-serif;
    }}
    main {{
      max-width: 32rem; margin: 8vh auto; padding: 2rem;
      border: 1px solid #27272a; border-radius: 0.75rem;
      background: #18181b;
    }}
    img.logo {{ display: block; max-width: 12rem; margin-bottom: 1.25rem; }}
    h1 {{ margin: 0 0 0.5rem; font-size: 1.5rem; color: var(--brand-primary); }}
    p.tagline {{ margin: 0 0 1.5rem; color: #a1a1aa; }}
    .sso, button[type="submit"] {{
      display: block; width: 100%; box-sizing: border-box;
      padding: 0.75rem 1rem; border-radius: 0.5rem;
      background: var(--brand-primary); color: #fafafa;
      text-align: center; text-decoration: none; cursor: pointer;
      border: 0; font-weight: 600; font-size: 1rem;
    }}
    .sso {{ margin-bottom: 1rem; }}
    .divider {{ display: flex; align-items: center; gap: 0.5rem; margin: 1rem 0; color: #71717a; font-size: 0.875rem; }}
    .divider::before, .divider::after {{ content: ""; flex: 1; height: 1px; background: #27272a; }}
    label {{ display: block; margin-bottom: 0.75rem; font-size: 0.875rem; color: #a1a1aa; }}
    input {{
      display: block; width: 100%; box-sizing: border-box;
      padding: 0.5rem 0.75rem; margin-top: 0.25rem;
      background: #09090b; border: 1px solid #27272a; border-radius: 0.375rem;
      color: #fafafa; font-size: 0.9375rem;
    }}
  </style>
</head>
<body>
  <main>
    <img class="logo" src="{logo_url}" alt="{org_name} logo" />
    <h1>{org_name}</h1>
    <p class="tagline">{tagline}</p>
    {sso_link}
    <div class="divider">or</div>
    <form method="post" action="/auth/local">
      <label>Email <input name="email" type="email" autocomplete="username" required /></label>
      <label>Password <input name="password" type="password" autocomplete="current-password" required /></label>
      <button type="submit">Sign in</button>
    </form>
  </main>
</body>
</html>
"""


@app.get("/auth/login")
def auth_login() -> Response:
    """Branded HTML login page (DESIGN §8). Server-rendered, no JS dep.
    Visible to anon visitors; consumes the resolved brand."""
    brand = resolve_brand(os.environ, get_brand_store().get())
    return Response(content=_render_login_page(brand), media_type="text/html")


@app.get("/auth/login/oidc")
def auth_login_oidc(_request: Request) -> RedirectResponse:
    """Kick off the OIDC code flow: fetch discovery, build authorize URL with
    PKCE + state, set a signed state cookie, 302 to the provider. The
    branded /auth/login page links here."""
    cfg = load_config()
    discovery = fetch_discovery(cfg.issuer)
    verifier, challenge = make_pkce_pair()
    state = make_state_token()

    params = {
        "response_type": "code",
        "client_id": cfg.client_id,
        "redirect_uri": cfg.redirect_uri,
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    location = f"{discovery['authorization_endpoint']}?{urlencode(params)}"

    signer = _state_signer()
    blob = signer.dumps(json.dumps({"state": state, "verifier": verifier}))
    resp = RedirectResponse(url=location, status_code=302)
    resp.set_cookie(
        "cfo_oidc_state",
        blob,
        max_age=600,
        httponly=True,
        samesite="Lax",
        secure=_cookie_secure(),
    )
    return resp


@app.get("/auth/callback")
def auth_callback(request: Request) -> Response:
    cfg = load_config()
    discovery = fetch_discovery(cfg.issuer)

    blob = request.cookies.get("cfo_oidc_state")
    if not blob:
        return JSONResponse({"error": "missing state cookie"}, status_code=400)
    try:
        state_data = json.loads(_state_signer().loads(blob, max_age=600))
    except (BadSignature, ValueError):
        return JSONResponse({"error": "bad state cookie"}, status_code=400)

    qp = request.query_params
    if qp.get("state") != state_data["state"]:
        return JSONResponse({"error": "state mismatch"}, status_code=400)
    code = qp.get("code")
    if not code:
        return JSONResponse({"error": "missing code"}, status_code=400)

    token_resp = httpx.post(
        discovery["token_endpoint"],
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": cfg.redirect_uri,
            "client_id": cfg.client_id,
            "client_secret": cfg.client_secret,
            "code_verifier": state_data["verifier"],
        },
        timeout=10.0,
    )
    if token_resp.status_code != 200:
        return JSONResponse(
            {"error": "token_exchange_failed", "detail": token_resp.text},
            status_code=502,
        )
    id_token = token_resp.json()["id_token"]

    jwks_doc = httpx.get(discovery["jwks_uri"], timeout=5.0).json()
    # Pick the JWK whose kid matches the token header.
    unverified_header = jwt.get_unverified_header(id_token)
    kid = unverified_header.get("kid")
    jwk = next(
        (k for k in jwks_doc["keys"] if k.get("kid") == kid), jwks_doc["keys"][0]
    )
    public_key = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
    claims = jwt.decode(
        id_token,
        public_key,
        algorithms=["RS256"],
        audience=cfg.client_id,
        issuer=cfg.issuer,
    )

    user_row = upsert_from_claims(get_user_store(), claims, cfg)

    # Audit successful OIDC login (GH #31). after_json carries the immutable
    # identity bits only — never tokens, secrets, or the raw id_token payload.
    get_audit_log_store().append(
        actor_user_id=user_row.id,
        action="login.oidc",
        target_type="user",
        target_id=str(user_row.id),
        after_json={
            "role": user_row.role,
            "account_uuid": user_row.account_uuid,
            "enduser_id": user_row.enduser_id,
        },
    )

    session_payload = json.dumps(
        {
            "user_id": user_row.id,
            "role": user_row.role,
            "account_uuid": user_row.account_uuid,
            "enduser_id": user_row.enduser_id,
        }
    )
    session_blob = _session_signer().dumps(session_payload)
    resp = RedirectResponse(url="/", status_code=302)
    resp.set_cookie(
        SESSION_COOKIE,
        session_blob,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="Lax",
        secure=_cookie_secure(),
    )
    resp.delete_cookie("cfo_oidc_state")
    return resp


def _issue_session(user_row, redirect_to: str = "/") -> Response:
    session_payload = json.dumps(
        {
            "user_id": user_row.id,
            "role": user_row.role,
            "account_uuid": user_row.account_uuid,
            "enduser_id": user_row.enduser_id,
        }
    )
    session_blob = _session_signer().dumps(session_payload)
    resp = RedirectResponse(url=redirect_to, status_code=302)
    resp.set_cookie(
        SESSION_COOKIE,
        session_blob,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="Lax",
        secure=_cookie_secure(),
    )
    return resp


def _ctx_from_headers(request: Request) -> AuthCtx:
    """Reconstruct the AuthCtx from the X-Auth-* headers Caddy injects."""
    return AuthCtx(
        role=request.headers.get("x-auth-role", "viewer"),
        account_uuid=request.headers.get("x-auth-account-uuid") or None,
        enduser_id=request.headers.get("x-auth-enduser-id") or None,
    )


def _params_from_query(request: Request) -> dict[str, str]:
    return {k: v for k, v in request.query_params.items()}


@app.get("/api/summary")
def api_summary(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return summary_panel(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        prom=deps["prom"],
        store=get_user_store(),
    )


@app.get("/api/cost")
def api_cost(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return cost_panel(
        ctx,
        _params_from_query(request),
        prom=deps["prom"],
        store=get_user_store(),
    )


@app.get("/api/errors")
def api_errors(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return errors_panel(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        store=get_user_store(),
    )


@app.get("/api/skills/activity")
def api_skills_activity(request: Request) -> dict:
    """Per-skill invocation count + cost + tokens. Distinct from
    /api/skills/manifest (M5 governance registry)."""
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return skills_activity_panel(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        store=get_user_store(),
    )


@app.get("/api/plugins/deployed")
def api_plugins_deployed(request: Request) -> dict:
    """What plugins are deployed across the fleet, by version."""
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return plugins_panel(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        store=get_user_store(),
    )


@app.get("/api/subagents/activity")
def api_subagents_activity(request: Request) -> dict:
    """Per-subagent runs + tokens + duration."""
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return subagents_panel(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        store=get_user_store(),
    )


@app.get("/api/models/usage")
def api_models_usage(request: Request) -> dict:
    """Per-model cost + token + latency split."""
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return models_panel(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        store=get_user_store(),
    )


@app.get("/api/sessions")
def api_sessions(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return sessions_panel(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        prom=deps["prom"],
        store=get_user_store(),
        teams_by_account_uuid=deps["teams_by_account_uuid"],
        teams_by_enduser_id=deps["teams_by_enduser_id"],
    )


@app.get("/api/usage/tokens")
def api_usage_tokens(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return usage_tokens(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        prom=deps["prom"],
        store=get_user_store(),
    )


@app.get("/api/tools/latency")
def api_tools_latency(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return latency(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        prom=deps["prom"],
        store=get_user_store(),
    )


@app.get("/api/tools/edit-acceptance")
def api_tools_edit_acceptance(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return edit_acceptance(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        prom=deps["prom"],
        store=get_user_store(),
    )


@app.get("/api/hooks/activity")
def api_hooks_activity(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return hooks_activity(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        prom=deps["prom"],
        store=get_user_store(),
    )


@app.get("/api/productivity")
def api_productivity(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return productivity(
        ctx,
        _params_from_query(request),
        ch=deps["ch"],
        prom=deps["prom"],
        store=get_user_store(),
    )


@app.get("/api/filters/options")
def api_filter_options(request: Request) -> dict:
    ctx = _ctx_from_headers(request)
    deps = panel_dependencies()
    return filter_options(
        ctx,
        store=get_user_store(),
        teams_by_account_uuid=deps["teams_by_account_uuid"],
        teams_by_enduser_id=deps["teams_by_enduser_id"],
    )


@app.post("/auth/local")
def auth_local(email: str = Form(...), password: str = Form(...)) -> Response:
    """Local-account fallback for the bootstrap admin (DESIGN §5)."""
    norm = email.strip().lower()
    locals_ = get_local_store()
    record = locals_.find_by_email_normalized(norm)
    if record is None:
        # Don't disclose existence — constant-time-ish 401.
        return JSONResponse({"error": "invalid_credentials"}, status_code=401)
    if not verify_password(password, record.password_hash):
        return JSONResponse({"error": "invalid_credentials"}, status_code=401)
    user_row = get_user_store().get(record.user_id)
    if user_row is None:
        return JSONResponse({"error": "user_record_missing"}, status_code=500)
    # Audit successful local-form login (GH #31).
    get_audit_log_store().append(
        actor_user_id=user_row.id,
        action="login.local_form",
        target_type="user",
        target_id=str(user_row.id),
        after_json={"role": user_row.role, "email": user_row.email},
    )
    return _issue_session(user_row, redirect_to="/")


def _traces_enabled() -> bool:
    return os.environ.get("CFO_TRACES_ENABLED", "false").lower() == "true"


def _render_whats_slow_page(rows: list[dict]) -> str:
    """Server-rendered HTML table for /dashboard/whats-slow. Login-page
    pattern (zero-JS) — keeps M10 off the known-broken SPA build path.
    Every Tempo string field flows through html.escape so a poisoned span
    name can't inject script tags."""
    from html import escape

    if rows:
        body_rows = "\n".join(
            f"<tr>"
            f"<td><code>{escape(r['trace_id'])}</code></td>"
            f"<td>{escape(r['root_service_name'])}</td>"
            f"<td>{escape(r['root_span_name'])}</td>"
            f'<td style="text-align:right">{int(r["duration_ms"])}</td>'
            f"</tr>"
            for r in rows
        )
    else:
        body_rows = (
            '<tr><td colspan="4" style="text-align:center;color:#71717a">'
            "No interactions found. Has Claude Code been running with "
            "<code>CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1</code>?</td></tr>"
        )
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8" /><title>What's slow?</title>
<style>
  body {{ font: 16px/1.4 system-ui, sans-serif; background: #09090b; color: #fafafa; margin: 2rem; }}
  h1 {{ margin: 0 0 0.5rem; }} p.tagline {{ color: #a1a1aa; margin-top: 0; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 1.5rem; }}
  th, td {{ padding: 0.5rem 0.75rem; border-bottom: 1px solid #27272a; }}
  th {{ text-align: left; color: #a1a1aa; font-weight: 600; }}
  code {{ font: 0.9em ui-monospace, monospace; color: #d4d4d8; }}
</style></head><body>
<h1>What's slow?</h1>
<p class="tagline">Slowest <code>claude_code.interaction</code> spans, newest first.</p>
<table><thead><tr><th>Trace</th><th>Service</th><th>Span</th><th>Duration (ms)</th></tr></thead>
<tbody>
{body_rows}
</tbody></table>
</body></html>
"""


# GH #29: same OpenAPI-only gating for the SSR view. The handler keeps
# its env-time 404 so disabled deployments don't expose the endpoint,
# but `include_in_schema` removes the unmet-promise entry from the spec.
@app.get(
    "/dashboard/whats-slow",
    include_in_schema=_TRACES_INCLUDED_IN_SCHEMA,
)
def dashboard_whats_slow() -> Response:
    if not _traces_enabled():
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    tempo_url = os.environ.get("CFO_TEMPO_URL", "http://tempo:3200")
    rows = query_slow_interactions(tempo_url, limit=20)
    return Response(content=_render_whats_slow_page(rows), media_type="text/html")


_mount_brand_assets()
_mount_spa()
