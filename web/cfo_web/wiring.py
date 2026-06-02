"""Production singletons for ClickHouse + Prometheus + team maps.

The panel functions accept these as kwargs so unit tests can inject
InMemory{Ch,Prom}Client. At request time `app.py` reads the module-level
singletons here.
"""

from __future__ import annotations

import os
from typing import Any

from cfo_web.ch_client import ChClient, HttpChClient
from cfo_web.prom_client import HttpPromClient, PromClient

_CH: ChClient | None = None
_PROM: PromClient | None = None


def get_ch_client() -> ChClient:
    global _CH
    if _CH is None:
        _CH = HttpChClient()
    return _CH


def set_ch_client(c: ChClient) -> None:
    global _CH
    _CH = c


def get_prom_client() -> PromClient:
    global _PROM
    if _PROM is None:
        _PROM = HttpPromClient()
    return _PROM


def set_prom_client(p: PromClient) -> None:
    global _PROM
    _PROM = p


def load_team_maps() -> tuple[dict[str, str], dict[str, str]]:
    """Read team-by-user maps from Postgres at request time.

    For M3 unit tests this returns empty maps; the real DB-backed path is
    populated when `CFO_DB_DSN` is set and `psycopg` can open a connection.
    """
    dsn = os.environ.get("CFO_DB_DSN")
    if not dsn:
        return {}, {}
    try:
        import psycopg

        by_acc: dict[str, str] = {}
        by_eu: dict[str, str] = {}
        with psycopg.connect(dsn) as conn:
            cur = conn.execute(
                "SELECT account_uuid, enduser_id, team FROM users WHERE team IS NOT NULL"
            )
            for acc, eu, team in cur.fetchall():
                if acc:
                    by_acc[acc] = team
                if eu:
                    by_eu[eu] = team
        return by_acc, by_eu
    except Exception:
        # Don't fail panel requests on a DB hiccup; degraded mode returns no team filtering.
        return {}, {}


def panel_dependencies() -> dict[str, Any]:
    by_acc, by_eu = load_team_maps()
    return {
        "ch": get_ch_client(),
        "prom": get_prom_client(),
        "teams_by_account_uuid": by_acc,
        "teams_by_enduser_id": by_eu,
    }
