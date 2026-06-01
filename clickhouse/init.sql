-- claude-fleet-observability — ClickHouse init schema (M1)
--
-- Two layers:
--   1. The physical columns the otel-collector clickhouseexporter INSERTs into
--      (CamelCase OTel log schema). We tell the exporter create_schema=false in
--      otel-collector/config.yaml so this file is the single source of truth.
--   2. MATERIALIZED snake_case projections matching DESIGN §4's query model,
--      derived from LogAttributes/ResourceAttributes at INSERT time. Queries
--      can pivot on event_name / user_id / session_id without `LogAttributes[…]`
--      sprinkled everywhere.
--
-- Partition by month on Timestamp (cheap retention drops). ORDER BY
-- (Timestamp, ServiceName) — the exporter requires Timestamp leading the key.
-- TTL trims rows after 90 days per DESIGN §9.

CREATE DATABASE IF NOT EXISTS cfo;

CREATE TABLE IF NOT EXISTS cfo.claude_events (
    -- Physical columns matching the clickhouseexporter INSERT shape ---------
    Timestamp           DateTime64(9, 'UTC') CODEC(Delta, ZSTD(1)),
    TimestampDate       Date          DEFAULT toDate(Timestamp),
    TimestampTime       DateTime      DEFAULT toDateTime(Timestamp),
    TraceId             String        CODEC(ZSTD(1)),
    SpanId              String        CODEC(ZSTD(1)),
    TraceFlags          UInt32,
    SeverityText        LowCardinality(String),
    SeverityNumber      Int32,
    ServiceName         LowCardinality(String),
    Body                String,
    ResourceSchemaUrl   LowCardinality(String),
    ResourceAttributes  Map(LowCardinality(String), String),
    ScopeSchemaUrl      LowCardinality(String),
    ScopeName           String,
    ScopeVersion        LowCardinality(String),
    ScopeAttributes     Map(LowCardinality(String), String),
    LogAttributes       Map(LowCardinality(String), String),

    -- DESIGN §4 query model — snake_case projections, materialized at INSERT --
    -- event_name is the canonical prefixed form (claude_code.*); event_name_short
    -- is the unprefixed value from the `event.name` attribute. Querying the
    -- unprefixed string against event_name silently returns zero rows.
    timestamp           DateTime64(9, 'UTC') ALIAS Timestamp,
    event_name          LowCardinality(String) MATERIALIZED
        if(LogAttributes['event.name'] = '', '',
           concat('claude_code.', LogAttributes['event.name'])),
    event_name_short    LowCardinality(String) MATERIALIZED LogAttributes['event.name'],
    user_id             String                 MATERIALIZED LogAttributes['user.id'],
    account_uuid        String                 MATERIALIZED LogAttributes['user.account_uuid'],
    enduser_id          String                 MATERIALIZED LogAttributes['enduser.id'],
    user_email          String                 MATERIALIZED LogAttributes['user.email'],
    organization_id     String                 MATERIALIZED LogAttributes['organization.id'],
    session_id          String                 MATERIALIZED LogAttributes['session.id'],
    prompt_id           String                 MATERIALIZED LogAttributes['prompt.id'],
    app_entrypoint      LowCardinality(String) MATERIALIZED LogAttributes['app.entrypoint'],
    app_version         LowCardinality(String) MATERIALIZED LogAttributes['app.version'],
    terminal_type       LowCardinality(String) MATERIALIZED LogAttributes['terminal.type'],
    attributes          Map(LowCardinality(String), String) ALIAS LogAttributes,
    resources           Map(LowCardinality(String), String) ALIAS ResourceAttributes
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(Timestamp)
ORDER BY (Timestamp, ServiceName)
TTL toDateTime(Timestamp) + INTERVAL 90 DAY
SETTINGS index_granularity = 8192;
