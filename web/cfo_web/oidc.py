"""OIDC client glue.

The client is provider-agnostic — it speaks only Discovery + JWKS. That's why
the DESIGN §16 test matrix (Authentik / Keycloak / Okta / Azure / Google) is
satisfied by the same code path: change CFO_OIDC_ISSUER_URL, done.

Discovery is fetched lazily on the first /auth/login/oidc request and cached for
the process lifetime — mock-oidc and real providers both publish stable docs.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
from dataclasses import dataclass

import httpx


@dataclass
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str
    redirect_uri: str
    groups_claim: str
    role_admin_groups: list[str]
    role_member_groups: list[str]
    role_viewer_groups: list[str]


def load_config() -> OidcConfig:
    return OidcConfig(
        issuer=os.environ["CFO_OIDC_ISSUER_URL"],
        client_id=os.environ["CFO_OIDC_CLIENT_ID"],
        client_secret=os.environ["CFO_OIDC_CLIENT_SECRET"],
        redirect_uri=os.environ.get(
            "CFO_OIDC_REDIRECT_URI", "http://localhost:7780/auth/callback"
        ),
        groups_claim=os.environ.get("CFO_OIDC_GROUPS_CLAIM", "groups"),
        role_admin_groups=_split(os.environ.get("CFO_OIDC_ROLE_ADMIN_GROUPS", "")),
        role_member_groups=_split(os.environ.get("CFO_OIDC_ROLE_MEMBER_GROUPS", "")),
        role_viewer_groups=_split(os.environ.get("CFO_OIDC_ROLE_VIEWER_GROUPS", "")),
    )


def _split(s: str) -> list[str]:
    return [t.strip() for t in s.split(",") if t.strip()]


_DISCOVERY_CACHE: dict[str, dict] = {}


def fetch_discovery(issuer: str) -> dict:
    if issuer in _DISCOVERY_CACHE:
        return _DISCOVERY_CACHE[issuer]
    r = httpx.get(f"{issuer}/.well-known/openid-configuration", timeout=5.0)
    r.raise_for_status()
    doc = r.json()
    _DISCOVERY_CACHE[issuer] = doc
    return doc


def reset_discovery_cache() -> None:
    _DISCOVERY_CACHE.clear()


def make_pkce_pair() -> tuple[str, str]:
    """Returns (code_verifier, code_challenge) for PKCE S256."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def make_state_token() -> str:
    return secrets.token_urlsafe(24)
