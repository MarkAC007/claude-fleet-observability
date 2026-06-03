# claude-fleet-observability — User guide

This guide is for developers using Claude Code (CLI / VS Code / SDK) or
Claude Desktop's Cowork mode whose org has deployed
claude-fleet-observability. If you are the platform engineer who installs
and operates the stack, see [`ADMIN.md`](./ADMIN.md) instead.

# Logging in

Open the dashboard URL your admin shared (typically
`https://claude.<your-org>.com`). You will be redirected to your org's
identity provider for OIDC login — same single-sign-on you use for any
other internal tool.

![Login page](./screenshots/login.png)

## Default credentials (local development only)

If you are running a local stack against `mock-oidc` (the default
`docker compose up` flow), two default identities are pre-seeded:

| Path | Credentials | Notes |
| --- | --- | --- |
| Local form login | `admin@local` / `cfo-admin-dev` | DEV-ONLY. `install.sh validate` refuses to start with the literal default — change `CFO_BOOTSTRAP_ADMIN_PASSWORD` before any prod-ish use. |
| SSO via mock-oidc | `alice@example.com` | Passwordless. Swap by setting `CFO_OIDC_ISSUER_URL` to a real provider. |

Both paths are local-development conveniences and should never appear in
a production deployment. The admin guide
[`ADMIN.md`](./ADMIN.md) covers swapping `mock-oidc` for Authentik /
Keycloak / Okta / Azure AD / Google Workspace / any compliant OIDC
provider.

You will land on the dashboard:

![Dashboard](./screenshots/dashboard.png)

* If your admin has linked your account, you see **your own** session
  activity, token usage, and tool calls.
* If you are an **admin**, you see the same panels across the entire org
  with the additional filter bar at the top.

# What you see

Five KPI tiles up top — sessions, tokens, cost, tool calls, errors —
give the 30-day snapshot at a glance. Below them, the panels break the
same numbers into a token-usage time series (stacked by input / output
/ cacheRead / cacheCreation), a cost panel with per-user breakdown,
sortable tool latency, edit acceptance rate, an error drill-down
(timestamp / model / error type / message), and hook activity. The
sessions list is collapsed at the bottom — click to expand.

# Full-coverage telemetry checklist

Verify your Claude Code / Claude Desktop sender has all four
OTEL_LOGS / OTEL_METRICS exporters wired so every panel sees data:

```
CLAUDE_CODE_ENABLE_TELEMETRY=1
OTEL_METRICS_EXPORTER=otlp
OTEL_LOGS_EXPORTER=otlp            # <-- often missing; without it the
                                   #     event panels (sessions, tool
                                   #     latency, errors) stay empty.
OTEL_EXPORTER_OTLP_ENDPOINT=https://<your-dashboard>
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
OTEL_EXPORTER_OTLP_HEADERS=Authorization=Bearer <CFO_AGENT_TOKEN>
```

If only `OTEL_METRICS_EXPORTER` is set, you'll see KPI tile numbers
move but the Sessions / Tool Latency / Errors panels will stay empty
because those query the OTLP-logs path.

The admin "Metrics" route at `/admin/metrics` lets you verify a custom
or one-shot probe arrived end-to-end — type its metric name, see the
labels and current value. One-shot probes are flagged as stale once
Prometheus's 5-minute staleness window elapses; the value still shows.

Each panel respects the filter bar:

* **range** — today, 7 days, 30 days, 90 days.
* **host** (admin only) — limits to a single emitting host. The dropdown
  is populated from the OTLP `host.name` resource attribute every client
  ships, so you can isolate one developer machine's telemetry without
  guessing label values.
* **team** (admin only) — limits to a single team. The `team` value comes
  from your `managed-settings.json` (Claude Code) or your `users.team`
  column (Cowork).
* **user** (admin only) — limits to a single user; accepts an email or a
  raw `acc_…` account UUID.

If you see "Your account isn't linked to Claude telemetry yet — ask an
admin to link it", see "Asking an admin to link your account" below.

# Connecting your machine (cc-agent)

The `cc-agent` daemon is an optional component that:

* Reconciles your local `~/.claude/skills/` directory against the
  approved-skills manifest so org-approved skills stay in sync.
* Backfills locally-recorded JSONL session history into the dashboard
  for sessions older than the OTLP rollout.

You only need `cc-agent` if your org chose the daemon delivery shape
over MDM-driven config. If your admin set you up via Jamf / Kandji /
Intune / GPO, your `~/.claude/skills/` is already kept in sync
server-side and you can skip this section.

To connect a new machine:

1. In the dashboard, go to **My profile → Connected machines** and click
   **Connect this machine**.
2. The dashboard prints a one-time code.
3. On your machine, run:

   ```bash
   cc-agent connect <one-time-code>
   ```

4. The daemon prints `bound: <machine-name>`. You can confirm in the
   dashboard under **My profile → Connected machines**.

A connected machine reconciles every 5 minutes by default. To force a
sync now: `cc-agent reconcile`. To disconnect: revoke the machine in the
dashboard, then `cc-agent disconnect`.

# Approved skills

Your org's admin curates the catalogue of approved skills at
`/admin/skills`. As an end user, you see two categories on your **My
skills** page:

* **Mandatory.** Auto-reconciled onto your machine. Removing one manually
  is a no-op — `cc-agent` (or the MDM script) puts it back at the next
  sync.
* **Recommended.** Opt-in. Tick the box to subscribe; `cc-agent` adds it
  to `~/.claude/skills/` on the next sync, untick to remove.

Personal skills you put into `~/.claude/skills/<your-skill>/` directly
are **never touched** by the reconciler — ownership is tracked in
`~/.claude/skills/.cfo-reconcile.json` and only paths the reconciler
created are subject to removal.

If a skill you depend on shows the **deprecated** chip, it will be
removed from your machine after a configurable grace period (default 7
days). Pin a personal copy under `~/.claude/skills/<your-skill>-fork/`
before that window expires if you need it long-term.

# Asking an admin to link your account

If your dashboard shows "Your account isn't linked to Claude telemetry
yet — ask an admin to link it", what happened is:

* Your OIDC login succeeded (you have a session).
* The dashboard could not resolve your OIDC subject to a Claude telemetry
  identity — either an Anthropic OAuth `account_uuid` or an
  `enduser.id` from the org's `OTEL_RESOURCE_ATTRIBUTES`.

The link is admin-driven. Send your admin the email address you log in
with and ask them to:

* For OAuth-authenticated Claude (Pro / Max / Enterprise): map your email
  to your Anthropic `account_uuid` and stamp it on your users row.
* For non-OAuth Claude (Bedrock / Vertex / Microsoft Foundry / direct
  API-key): set `enduser.id=<your-email>` in the org's managed
  `OTEL_RESOURCE_ATTRIBUTES` and stamp the same value on your users row.

Once linked, refresh the dashboard and your data appears. There is no
way for you to self-serve this link — the join key is rooted in
infrastructure config the admin controls.

Content-redaction toggles, retention windows, and ingest configuration
are all admin-driven by design. If you need a behavioural change there,
open an internal ticket with your platform team — those knobs live in
the admin guide.
