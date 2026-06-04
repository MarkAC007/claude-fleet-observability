"""ClickHouse init.sql invariants — claude_events MergeTree, partition, order, TTL."""

import re
from pathlib import Path

INIT = Path(__file__).resolve().parent.parent / "clickhouse" / "init.sql"


def _sql():
    return INIT.read_text()


def _claude_events_block():
    sql = _sql()
    m = re.search(
        r"CREATE\s+TABLE(\s+IF\s+NOT\s+EXISTS)?\s+(\w+\.)?claude_events\s*\((.*?)\)\s*ENGINE",
        sql,
        re.DOTALL | re.IGNORECASE,
    )
    assert m, "CREATE TABLE for claude_events not found"
    return m.group(3)


def test_create_table_exists():
    _claude_events_block()


def test_required_columns_present():
    body = _claude_events_block()
    # Exporter-required physical columns + DESIGN §4 query-model projections.
    required = [
        # Physical (exporter writes these directly):
        "Timestamp",
        "Body",
        "LogAttributes",
        "ServiceName",
        # DESIGN §4 query model (MATERIALIZED or ALIAS):
        "timestamp",
        "event_name",
        "event_name_short",
        "user_id",
        "account_uuid",
        "enduser_id",
        "session_id",
        "organization_id",
        "app_entrypoint",
        "terminal_type",
        "attributes",
    ]
    missing = [c for c in required if not re.search(rf"\b{c}\b", body)]
    assert not missing, f"missing columns: {missing}"


def test_engine_partition_and_order():
    sql = _sql()
    assert re.search(r"ENGINE\s*=\s*MergeTree", sql, re.IGNORECASE), (
        "must use MergeTree engine"
    )
    assert re.search(
        r"PARTITION\s+BY\s+toYYYYMM\s*\(\s*timestamp\s*\)", sql, re.IGNORECASE
    ), "must PARTITION BY toYYYYMM(timestamp)"
    # ORDER BY must lead with the exporter's required Timestamp column.
    # The DESIGN §4 user_id / session_id projections are MATERIALIZED, so they
    # land in the query model but aren't part of the sort key.
    assert re.search(
        r"ORDER\s+BY\s*\(\s*Timestamp\s*,\s*ServiceName\s*\)", sql, re.IGNORECASE
    ), "must ORDER BY (Timestamp, ServiceName) — exporter pins Timestamp first"


def test_90_day_ttl_present():
    sql = _sql()
    # ClickHouse TTL must reduce DateTime64 to DateTime/Date — accept either
    # toDateTime(timestamp) or toDate(timestamp) prefix.
    assert re.search(
        r"TTL\s+(?:toDate(?:Time)?\(\s*)?timestamp(?:\s*\))?\s*\+\s*INTERVAL\s+90\s+DAY",
        sql,
        re.IGNORECASE,
    ), "must enforce 90-day TTL on timestamp (anti-case: unbounded partition growth)"


def test_attributes_is_map_string_string():
    body = _claude_events_block()
    # LogAttributes is the physical column; `attributes` is the §4 ALIAS.
    assert re.search(
        r"LogAttributes\s+Map\s*\(\s*LowCardinality\(\s*String\s*\)\s*,\s*String\s*\)",
        body,
        re.IGNORECASE,
    ), "LogAttributes must be Map(LowCardinality(String), String) per exporter contract"
    assert (
        re.search(r"\battributes\b\s+Map\s*\(", body, re.IGNORECASE)
        or re.search(r"\battributes\b\s+Map\(?LowCardinality", body, re.IGNORECASE)
        or re.search(r"\battributes\b[^,]+ALIAS\s+LogAttributes", body, re.IGNORECASE)
    ), "attributes (§4 query model) must alias LogAttributes"
