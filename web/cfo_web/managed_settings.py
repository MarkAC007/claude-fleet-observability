"""M4 managed-settings JSON generator.

Turns a `TelemetrySettings` row into the JSON blob that ships to each user
machine at one of the three OS-specific paths from REFERENCES §3. Pure
function over the dataclass — no DB, no network — so it can be unit tested
and reused by the install-script + cc-agent-URL endpoints.

DESIGN §9 invariant: `OTEL_LOG_*` flags are off-by-default and the JSON
omits them when the corresponding boolean is False (matches the §3 example
shape). Raw API bodies (`--with-raw-bodies`) is a compile-time toggle and
must NEVER appear in this output.
"""

from __future__ import annotations

from typing import Any

from cfo_web.settings_store import TelemetrySettings


# OS paths for the managed-settings file (REFERENCES §3, verbatim).
OS_PATHS: dict[str, str] = {
    "macos": "/Library/Application Support/ClaudeCode/managed-settings.json",
    "linux": "/etc/claude-code/managed-settings.json",
    "windows": r"C:\Program Files\ClaudeCode\managed-settings.json",
}


def generate(settings: TelemetrySettings) -> dict[str, Any]:
    """Render a managed-settings.json blob from the given settings row.

    Off-by-default `OTEL_LOG_*` flags are omitted entirely; empty
    `otlp_headers` is omitted. The output is OS-independent — the same JSON
    is written to all three OS paths.
    """
    env: dict[str, str] = {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_EXPORTER_OTLP_PROTOCOL": settings.otlp_protocol,
        "OTEL_EXPORTER_OTLP_ENDPOINT": settings.otlp_endpoint,
    }
    if settings.otlp_headers:
        env["OTEL_EXPORTER_OTLP_HEADERS"] = settings.otlp_headers
    if settings.log_user_prompts:
        env["OTEL_LOG_USER_PROMPTS"] = "1"
    if settings.log_tool_details:
        env["OTEL_LOG_TOOL_DETAILS"] = "1"
    if settings.log_tool_content:
        env["OTEL_LOG_TOOL_CONTENT"] = "1"
    return {"env": env}


def os_path(os: str) -> str:
    """Return the verbatim REFERENCES §3 path for `os` ∈ {macos,linux,windows}."""
    if os not in OS_PATHS:
        raise ValueError(f"unknown os: {os!r}; expected one of {sorted(OS_PATHS)}")
    return OS_PATHS[os]


def _bash_install_script(blob_json: str, path: str) -> str:
    # Use a heredoc so the JSON payload (with double-quotes) is embedded
    # without escaping. `chmod 0600` so the file's secret (OTLP bearer
    # token) is not world-readable.
    return f"""#!/usr/bin/env bash
set -euo pipefail
target='{path}'
sudo mkdir -p "$(dirname "$target")"
sudo tee "$target" >/dev/null <<'CFO_MANAGED_SETTINGS_EOF'
{blob_json}
CFO_MANAGED_SETTINGS_EOF
sudo chmod 0600 "$target"
echo "wrote managed-settings.json to $target"
"""


def _powershell_install_script(blob_json: str, path: str) -> str:
    # PowerShell here-string `@'...'@` is a single-quoted multi-line literal,
    # so the JSON's double-quotes don't need escaping. icacls strips inherited
    # permissions and grants SYSTEM + Administrators read/write only.
    return rf"""$ErrorActionPreference = 'Stop'
$target = '{path}'
New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
$payload = @'
{blob_json}
'@
Set-Content -Path $target -Value $payload -Encoding utf8
icacls $target /inheritance:r /grant:r "SYSTEM:(F)" "Administrators:(F)"
Write-Host "wrote managed-settings.json to $target"
"""


def render_install_script(blob: dict, os: str) -> str:
    """Render the bash or PowerShell installer for `blob` targeting `os`."""
    import json as _json

    path = os_path(os)
    body = _json.dumps(blob, indent=2, sort_keys=True)
    if os in ("macos", "linux"):
        return _bash_install_script(body, path)
    return _powershell_install_script(body, path)
