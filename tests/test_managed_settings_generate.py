"""M4 step 5 — managed-settings JSON generator.

The generator turns a `TelemetrySettings` row into the JSON-blob shape from
REFERENCES §3 verbatim — `{"env": {...}}` with the OTEL_* environment
variables Anthropic's Claude Code reads. OS-independent (the same JSON ships
to all three OS paths); only the install scripts differ.

Antis:
- No `team=` substring anywhere in the output.
- No `OTEL_LOG_RAW_API_BODIES` / `RAW_API_BODIES` / `--with-raw-bodies` key.
- The `OTEL_LOG_*` flags only appear when the corresponding boolean is True
  (off-by-default: omitting the key matches Anthropic's documented default).
"""

from __future__ import annotations

import json

from cfo_web.managed_settings import generate
from cfo_web.settings_store import TelemetrySettings


def test_generates_reference_shape_with_required_env_keys():
    settings = TelemetrySettings(
        log_user_prompts=False,
        log_tool_details=False,
        log_tool_content=False,
        otlp_endpoint="https://collector.acme.com",
        otlp_protocol="grpc",
        otlp_headers="Authorization=Bearer t-1",
    )
    blob = generate(settings)
    assert "env" in blob
    env = blob["env"]
    assert env["CLAUDE_CODE_ENABLE_TELEMETRY"] == "1"
    assert env["OTEL_METRICS_EXPORTER"] == "otlp"
    assert env["OTEL_LOGS_EXPORTER"] == "otlp"
    assert env["OTEL_EXPORTER_OTLP_PROTOCOL"] == "grpc"
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "https://collector.acme.com"
    assert env["OTEL_EXPORTER_OTLP_HEADERS"] == "Authorization=Bearer t-1"


def test_log_flags_omitted_when_off():
    settings = TelemetrySettings(
        log_user_prompts=False,
        log_tool_details=False,
        log_tool_content=False,
    )
    env = generate(settings)["env"]
    # Off-by-default → omit (per DESIGN §9 "off by default" and §3 example).
    assert "OTEL_LOG_USER_PROMPTS" not in env
    assert "OTEL_LOG_TOOL_DETAILS" not in env
    assert "OTEL_LOG_TOOL_CONTENT" not in env


def test_log_flags_set_to_1_when_on():
    settings = TelemetrySettings(
        log_user_prompts=True,
        log_tool_details=True,
        log_tool_content=True,
    )
    env = generate(settings)["env"]
    assert env["OTEL_LOG_USER_PROMPTS"] == "1"
    assert env["OTEL_LOG_TOOL_DETAILS"] == "1"
    assert env["OTEL_LOG_TOOL_CONTENT"] == "1"


def test_no_team_in_generated_output():
    """Anti — managed-settings ships per-machine; team comes from Postgres."""
    settings = TelemetrySettings(otlp_headers="Authorization=Bearer t-1")
    blob = generate(settings)
    text = json.dumps(blob).lower()
    assert "team" not in text, f"managed-settings must not embed 'team'; got: {text}"


def test_no_raw_bodies_key_in_generated_output():
    """Anti — DESIGN §9: compile-time gated only, never an env-var."""
    settings = TelemetrySettings(
        log_user_prompts=True,
        log_tool_details=True,
        log_tool_content=True,
    )
    env = generate(settings)["env"]
    forbidden = (
        "OTEL_LOG_RAW_API_BODIES",
        "OTEL_LOG_RAW_BODIES",
        "RAW_API_BODIES",
        "WITH_RAW_BODIES",
    )
    present = [k for k in forbidden if k in env]
    assert not present, f"forbidden raw-bodies env keys present: {present}"


def test_empty_headers_omitted_from_env():
    settings = TelemetrySettings(otlp_headers="")
    env = generate(settings)["env"]
    # Empty header string is not a useful env value — omit.
    assert "OTEL_EXPORTER_OTLP_HEADERS" not in env
