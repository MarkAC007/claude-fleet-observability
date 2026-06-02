"""M7 step 3: BrandStore Protocol + InMemory impl + module-level get/set helpers.

The store keeps the single-row brand-table semantics (id=1 upsert) in pure
Python so unit tests run without a Postgres container — matches the M2/M5
UserStore / SkillsRegistryStore Protocol-plus-InMemory shape (memory:pattern).

The PostgresBrandStore is exercised by the M7 integration tests; this file
only covers the InMemory impl + the get/set wiring helpers.
"""

from __future__ import annotations

from cfo_web.brand_store import (
    BrandStore,
    InMemoryBrandStore,
    get_brand_store,
    set_brand_store,
)
from cfo_web.brand import BrandRow


def test_inmemory_store_starts_empty():
    store = InMemoryBrandStore()
    assert store.get() is None


def test_inmemory_store_upsert_then_get_round_trip():
    store = InMemoryBrandStore()
    store.upsert(BrandRow(org_name="X", primary_hex="#abc"))
    row = store.get()
    assert row is not None
    assert row.org_name == "X"
    assert row.primary_hex == "#abc"
    # Unset fields remain None — the resolver fills from env/default.
    assert row.logo_url is None
    assert row.accent_hex is None
    assert row.custom_css is None


def test_inmemory_store_upsert_replaces_single_row():
    store = InMemoryBrandStore()
    store.upsert(BrandRow(org_name="A"))
    store.upsert(BrandRow(org_name="B", primary_hex="#111"))
    row = store.get()
    assert row is not None
    assert row.org_name == "B"
    assert row.primary_hex == "#111"


def test_module_helpers_are_swappable():
    original = get_brand_store()
    try:
        sentinel = InMemoryBrandStore()
        set_brand_store(sentinel)
        assert get_brand_store() is sentinel
    finally:
        set_brand_store(original)


def test_protocol_shape_includes_get_and_upsert():
    # Structural Protocol check via attribute lookup.
    methods = {"get", "upsert"}
    for impl in (InMemoryBrandStore(),):
        missing = [m for m in methods if not callable(getattr(impl, m, None))]
        assert not missing, f"{type(impl).__name__} missing methods: {missing}"
    # And the Protocol itself is exported (so the psycopg impl in app code
    # can be typed against it).
    assert BrandStore is not None
