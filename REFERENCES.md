# References

The sources of truth for every grounded claim in [`DESIGN.md`](./DESIGN.md). The reviewer should treat anything not citable to one of these (or explicitly marked as an open decision in DESIGN §15) as a design assumption that needs justification.

---

## 1. Anthropic Claude Code monitoring page

**URL:** https://code.claude.com/docs/en/monitoring-usage
**Fetched:** 2026-06-01
**Title:** "Monitoring — Learn how to enable and configure OpenTelemetry for Claude Code."

### Key facts extracted

#### Service identity (constant across all Claude Code variants)

> `service.name`: `claude-code`
> `service.version`: Current Claude Code version
> Meter Name: `com.anthropic.claude_code`

#### Distinguishing attributes (how Cowork / VSCode / CLI / SDK are differentiated)

> `app.entrypoint`: How the session was launched, such as `cli`, `sdk-cli`, `sdk-ts`, `sdk-py`, or `claude-vscode`
> `terminal.type`: Terminal type, such as `iTerm.app`, `vscode`, `cursor`, or `tmux`
> `workspace.host_paths`: host workspace directories selected in the desktop app, as a string array

This is the doc's only explicit acknowledgment of the desktop app. It confirms that desktop-app sessions emit through the same `claude-code` pipeline.

#### Required + optional environment variables

| Variable | Purpose |
|---|---|
| `CLAUDE_CODE_ENABLE_TELEMETRY=1` | Master switch (required) |
| `OTEL_METRICS_EXPORTER` | `otlp` / `prometheus` / `console` / `none` |
| `OTEL_LOGS_EXPORTER` | `otlp` / `console` / `none` |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `grpc` / `http/json` / `http/protobuf` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP collector endpoint |
| `OTEL_EXPORTER_OTLP_HEADERS` | e.g. `Authorization=Bearer …` |
| `OTEL_LOG_USER_PROMPTS=1` | Enable prompt text in events (default: redacted) |
| `OTEL_LOG_TOOL_DETAILS=1` | Enable tool input args (default: redacted) |
| `OTEL_LOG_TOOL_CONTENT=1` | Enable tool I/O in span events (traces beta required) |
| `OTEL_LOG_RAW_API_BODIES=1` (or `=file:<dir>`) | Full Messages-API JSON |
| `OTEL_RESOURCE_ATTRIBUTES` | Custom attrs (team, env, etc.) |
| `OTEL_METRICS_INCLUDE_SESSION_ID` | default: `true` |
| `OTEL_METRICS_INCLUDE_VERSION` | default: `false` |
| `OTEL_METRICS_INCLUDE_ACCOUNT_UUID` | default: `true` |
| `OTEL_METRICS_INCLUDE_ENTRYPOINT` | default: `false` |
| `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` | Enable traces beta |

#### Metric names emitted

```
claude_code.session.count
claude_code.lines_of_code.count
claude_code.pull_request.count
claude_code.commit.count
claude_code.cost.usage
claude_code.token.usage
claude_code.code_edit_tool.decision
claude_code.active_time.total
```

#### Event names emitted (via `OTEL_LOGS_EXPORTER`)

The canonical record name is the **prefixed** form (`claude_code.*`). The unprefixed string that appears in some sections of the live doc is the value of the `event.name` *attribute*, not the record name. Queries against the record name must use the prefixed form, otherwise they silently return zero rows.

```
claude_code.user_prompt
claude_code.tool_result
claude_code.tool_decision
claude_code.api_request
claude_code.api_error
claude_code.api_request_body          # only when OTEL_LOG_RAW_API_BODIES is set
claude_code.api_response_body         # only when OTEL_LOG_RAW_API_BODIES is set
claude_code.hook_execution_start
claude_code.hook_execution_complete
claude_code.hook_plugin_metrics
claude_code.mcp_server_connection
claude_code.permission_mode_changed
claude_code.auth
claude_code.plugin_installed
claude_code.plugin_loaded
claude_code.compaction
```

#### Multi-team org support (the catch-all-and-filter pattern, prescribed by Anthropic)

> Organizations with multiple teams or departments can add custom attributes to distinguish between different groups using the `OTEL_RESOURCE_ATTRIBUTES` environment variable:
>
> ```bash
> # Add custom attributes for team identification
> export OTEL_RESOURCE_ATTRIBUTES="department=engineering,team.id=platform,cost_center=eng-123"
> ```

#### Identity attribution for non-OAuth deployments

> When Claude Code authenticates with a direct API key, or against Bedrock, Vertex AI, or Microsoft Foundry, there is no Claude account in the session and only `user.id` and `session.id` are populated. In these deployments, attach user identity yourself with `OTEL_RESOURCE_ATTRIBUTES`, set per user through the managed settings file or a launch wrapper:
>
> ```bash
> export OTEL_RESOURCE_ATTRIBUTES="enduser.id=jdoe@example.com,enduser.directory_id=S-1-5-21-..."
> ```

#### SIEM integration (the doc's stated security-audit pattern)

> OpenTelemetry events are the audit data source for Claude Code activity. Every event carries identity attributes that tie tool calls, MCP activity, and permission decisions back to the user who triggered them, and the OTLP logs exporter can deliver these events to any Security Information and Event Management (SIEM) platform with an OTLP receiver or to an OpenTelemetry Collector that forwards to your SIEM's native ingest API.

---

## 2. Standard OTEL attributes (always on every event)

From the same monitoring page:

| Attribute | When present |
|---|---|
| `session.id` | Always (gated by `OTEL_METRICS_INCLUDE_SESSION_ID`) |
| `app.version` | Gated by `OTEL_METRICS_INCLUDE_VERSION` |
| `app.entrypoint` | Gated by `OTEL_METRICS_INCLUDE_ENTRYPOINT` |
| `organization.id` | When authenticated |
| `user.account_uuid` | When authenticated (gated by `OTEL_METRICS_INCLUDE_ACCOUNT_UUID`) |
| `user.account_id` | When authenticated (same gate) |
| `user.id` | Always (anonymous device/install identifier) |
| `user.email` | When OAuth-authenticated |
| `terminal.type` | When detected |
| `prompt.id` (events only) | UUID v4 correlating all events from one prompt |
| `workspace.host_paths` (events only) | When running through the desktop app |

---

## 3. Anthropic Claude Code settings page

**URL:** https://code.claude.com/docs/en/settings
**Fetched:** 2026-06-01
**Title:** "Claude Code Settings: Filesystem Paths and Precedence"

### Managed settings file paths (verbatim)

| OS | Path |
|---|---|
| macOS | `/Library/Application Support/ClaudeCode/managed-settings.json` |
| Linux + WSL | `/etc/claude-code/managed-settings.json` |
| Windows | `C:\Program Files\ClaudeCode\managed-settings.json` |

Plus a `.d/` drop-in directory at the same root for modular policy.

### Settings precedence (verbatim, from highest to lowest)

1. Managed (highest) — cannot be overridden
2. Command-line arguments
3. Local (`.claude/settings.local.json`)
4. Project (`.claude/settings.json`)
5. User (`~/.claude/settings.json`) — lowest

### MDM/OS-level policy delivery

- **macOS:** domain `com.anthropic.claudecode`. Deploy via Jamf, Kandji, etc.
- **Windows:** registry key `HKLM\SOFTWARE\Policies\ClaudeCode`, value `Settings` (REG_SZ JSON). Deploy via GPO / Intune.
- **Legacy Windows path deprecated** as of v2.1.75: `C:\ProgramData\ClaudeCode\managed-settings.json` — admins must migrate to the Program Files path.

### managed-settings.json example shape (verbatim)

```json
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.example.com:4317",
    "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer example-token"
  }
}
```

---

## 4. Cowork admin console screenshot (2026-06-01)

Captured from the Anthropic admin console for the Scinote organization, Cowork settings page. Quoted verbatim:

> **Cowork** — Enable for your organization
> Cowork is generally available. Your network egress settings apply to all sessions.
> Resources: Safe use tips · OTEL export
>
> **Monitoring**
> Cowork supports OpenTelemetry (OTel) events for monitoring and observability. **Cowork reuses Claude Code's OTel events schema via the Claude Agent SDK.**
>
> | Field | Sample value shown |
> |---|---|
> | OTLP endpoint | `https://collector.example.com` |
> | OTLP protocol | `http/json` |
> | OTLP headers | `Authorization=Bearer your-token` |
> | Resource attributes | `deployment.environment=prod,team=platform` |

This screenshot is the direct evidence that:

1. Cowork's OTEL is enabled organization-wide from the Anthropic admin console — no per-user-machine configuration.
2. Cowork emits the same OTEL schema as Claude Code (via the Claude Agent SDK).
3. The exact configuration fields match Claude Code's environment variables (`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_PROTOCOL`, `OTEL_EXPORTER_OTLP_HEADERS`, `OTEL_RESOURCE_ATTRIBUTES`).
4. Cowork is "generally available" (not beta) as of 2026-06-01. Dispatch and "Act without asking" are still beta.

---

## 5. Anthropic reference monitoring repo

**URL:** https://github.com/anthropics/claude-code-monitoring-guide
**Last updated:** 2026-06-01 (active maintenance)
**Author:** Kashyap Coimbatore Murali (cited in README)

### What it ships

| File | Purpose |
|---|---|
| `docker-compose.yml` | 3-service compose: `otel-collector` + `prometheus` + `grafana` |
| `otel-collector-config.yaml` | OTLP receiver on `:4317` (gRPC) + `:4318` (HTTP); fan-out to Prometheus exporter on `:8889`; **no logs/traces exporters configured** |
| `prometheus.yml` | Scrapes the collector's Prometheus metrics endpoint; 200h retention |
| `grafana/dashboards/working-dashboard.json` | One dashboard, 8 panels: Total Cost · Active Users · Total Tokens · Lines of Code · Cost by Model (pie) · Token Usage by Type (pie) · Cost by User (table) · LoC by Type (table) |
| `claude_code_roi_full.md` | 22KB ROI-measurement walkthrough |
| `report-generation-prompt.md` | Prompt template for Linear-integrated productivity reports |

### What it doesn't ship (relevant to our design)

- No OTLP **logs** pipeline (no events stored anywhere).
- No OTLP **traces** pipeline.
- No auth on Grafana (admin/admin default).
- No TLS / Caddy / reverse proxy.
- No skill governance, no MCP allowlist, no audit log.
- Single dashboard, no per-user filtering UI.

### Our design's relationship to this repo

We adopt:
- The OTel Collector image (`otel/opentelemetry-collector-contrib:latest`) and its OTLP receiver config.
- The Prometheus storage pattern (retention extended to 90 days for our use).
- Their Grafana provisioning pattern (extended with read-only OIDC auth via ForwardAuth).

We extend with:
- Logs pipeline → ClickHouse.
- Traces pipeline → Tempo (optional).
- Postgres for OLTP (users, skills, audit).
- Caddy + OIDC for the dashboard surface.
- A React SPA backend (FastAPI) that reads from all three telemetry stores.

This relationship is reflected in the architecture diagram of [`DESIGN.md` §3](./DESIGN.md#3-architecture).

---

## 6. Prior art (internal)

**Repo:** `command-centre` (private, single-user)
**Status:** shipped 2026-06-01

The personal predecessor of this design. Validates the 33-panel UX, the OTEL ingest endpoints (`/v1/logs`, `/v1/metrics`), the SQLite schema, the runs_end_to_end Docker pattern, and the install script flow. The enterprise design forks the panel work to multi-user data sources, replaces SQLite with Postgres + ClickHouse + Tempo, and adds the governance + auth layers.

If the reviewer has access to that repo, the panel definitions and React SPA structure are the right reference for the user-facing surface. If not, the panel list in DESIGN §11 (API surface) is sufficient.
