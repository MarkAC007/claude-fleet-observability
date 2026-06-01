"""M7 — single-row brand-table store (Protocol + InMemory impl + psycopg impl).

The brand table has `CHECK (id = 1)`; this store treats it as a 1-row
override surface. `get()` returns the current row (or None if never written).
`upsert(row)` replaces it.

Follows the M2 UserStore / M5 SkillsRegistryStore Protocol-plus-InMemory
pattern (memory:pattern) — unit tests run in-process; the psycopg impl
swaps in via `set_brand_store()` from app wiring.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from cfo_web.brand import BrandRow


class BrandStore(Protocol):
    def get(self) -> BrandRow | None: ...
    def upsert(self, row: BrandRow) -> None: ...


@dataclass
class InMemoryBrandStore:
    _row: BrandRow | None = None

    def get(self) -> BrandRow | None:
        return self._row

    def upsert(self, row: BrandRow) -> None:
        self._row = row


class PostgresBrandStore:
    """psycopg-backed brand-row store. `connect_factory` returns a context
    manager yielding a psycopg connection; the same wiring shape M2 uses."""

    def __init__(self, connect_factory: Any) -> None:
        self._connect = connect_factory

    def get(self) -> BrandRow | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT org_name, logo_url, favicon_url, primary_hex, "
                    "accent_hex, custom_css FROM brand WHERE id = 1"
                )
                hit = cur.fetchone()
        if hit is None:
            return None
        return BrandRow(
            org_name=hit[0],
            logo_url=hit[1],
            favicon_url=hit[2],
            primary_hex=hit[3],
            accent_hex=hit[4],
            custom_css=hit[5],
        )

    def upsert(self, row: BrandRow) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO brand "
                    "(id, org_name, logo_url, favicon_url, primary_hex, "
                    " accent_hex, custom_css) "
                    "VALUES (1, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (id) DO UPDATE SET "
                    "  org_name = EXCLUDED.org_name, "
                    "  logo_url = EXCLUDED.logo_url, "
                    "  favicon_url = EXCLUDED.favicon_url, "
                    "  primary_hex = EXCLUDED.primary_hex, "
                    "  accent_hex = EXCLUDED.accent_hex, "
                    "  custom_css = EXCLUDED.custom_css",
                    (
                        row.org_name,
                        row.logo_url,
                        row.favicon_url,
                        row.primary_hex,
                        row.accent_hex,
                        row.custom_css,
                    ),
                )
            conn.commit()


_brand_store: BrandStore = InMemoryBrandStore()


def get_brand_store() -> BrandStore:
    return _brand_store


def set_brand_store(store: BrandStore) -> None:
    global _brand_store
    _brand_store = store
