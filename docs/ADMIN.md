# claude-fleet-observability — Admin guide

This guide is for the platform engineer who will install, configure, and run
claude-fleet-observability on behalf of a 20–500-developer Anthropic-using
organisation. If you are a developer looking at your own data, see
[`USER.md`](./USER.md).

## Prerequisites

You need:

| Requirement | Version | Notes |
| --- | --- | --- |
| Docker Engine | ≥ 24 | `docker compose` v2 must be on PATH. |
| A host with ≥ 4 vCPU / 8 GiB RAM | n/a | Targets ≤ 500 users single-host (DESIGN §12). |
| An OIDC identity provider | OIDC Discovery + PKCE | Okta, Azure AD / Entra ID, Google Workspace, Authentik, Keycloak, or any compliant provider. |
| A TCP port for the dashboard | default `7780` | Override via `CFO_HOST_HTTP_PORT` in `.env`. |
| Outbound HTTPS to the OIDC issuer | n/a | Behind a corporate proxy, set `HTTPS_PROXY` before running `install.sh`. |

There is no `sudo` requirement — every step in `install.sh` runs as the
host user who has access to the docker socket.

## Install

```bash
git clone git@github.com:<your-fork>/claude-fleet-observability.git
cd claude-fleet-observability
cp .env.example .env
$EDITOR .env                # set ORG_*, OIDC_*, retention, port
./install.sh --profile minimal --admin-email <bootstrap-admin>
```

`install.sh` ends by printing a single `ONE_TIME_CODE=...` line and the
paste-ready OTLP / managed-settings / Cowork-config blobs. Capture the
code from stdout — it is never written to disk and never logged. Hand it
to the bootstrap admin to complete first-run setup.

## Run install.sh

`install.sh` is a thin bash orchestrator that composes four subcommands.
You can invoke each subcommand standalone for debugging:

| Subcommand | Purpose |
| --- | --- |
| `install.sh validate` | Validates `.env`: required keys present, OIDC discovery URL reachable, brand assets exist. Exits non-zero with a specific stderr message on failure. |
| `install.sh overrides <profile>` | Generates compose overlay files for `minimal`, `with-grafana`, `with-tempo`, or `with-grafana-and-tempo`. |
| `install.sh bootstrap-admin <email>` | Generates a 16-character base32 one-time code, POSTs it to `/api/admin/bootstrap`, prints the code to stdout, and never persists it. |
| `install.sh print-strings` | Curls `/api/admin/managed-settings/download?os=...` for linux/macos/windows and `/api/admin/cowork-config`, emitting clearly-delimited blocks. |

![Telemetry settings](./screenshots/admin-telemetry.png)
![Skill governance](./screenshots/admin-skills.png)
![User administration](./screenshots/admin-users.png)

Top-level flags:

* `--profile {minimal,with-grafana,with-tempo,with-grafana-and-tempo}` — picks the docker-compose overlay set. Default: `minimal`.
* `--admin-email <email>` — required for the bootstrap step.

`install.sh` does **not** edit `.env` for you. Any change to org config goes
through the editor, then a re-run of `install.sh validate` confirms it.

## At-rest encryption (LUKS)

DESIGN §9 / §15 decision #4 makes at-rest encryption a default-on posture
for the deployment. The dashboard host MUST mount the Postgres + ClickHouse
data volumes on an encrypted disk. The recommended pattern on Linux is
**LUKS** at the host level:

```bash
# Format the data disk once. NEVER run on a populated disk.
cryptsetup luksFormat /dev/<data-disk>
cryptsetup open /dev/<data-disk> cfo-data
mkfs.ext4 /dev/mapper/cfo-data
mount /dev/mapper/cfo-data /var/lib/cfo

# Bind-mount Postgres + ClickHouse data dirs under /var/lib/cfo before
# `docker compose up`:
mkdir -p /var/lib/cfo/postgres /var/lib/cfo/clickhouse
```

Then in `compose.yaml` (or an override), point the `postgres-data` and
`clickhouse-data` named volumes at the LUKS-backed bind mounts. On reboot
the operator must run `cryptsetup open` + `mount` before `docker compose
up -d` — automate that under a systemd unit on production hosts.

On macOS / Windows hosts, the equivalent is FileVault / BitLocker at the
disk level. The DESIGN does not require LUKS specifically — only "LUKS
or equivalent".

## SOC2 / GDPR defaults

The stack ships with a **SOC2-friendly, GDPR-compatible** default posture
(DESIGN §15 decision #4):

* **No content logging by default.** `OTEL_LOG_USER_PROMPTS=0 (default)`,
  `OTEL_LOG_TOOL_DETAILS=0 (default)`, and `OTEL_LOG_TOOL_CONTENT=0 (default)`
  are all OFF. The managed-settings.json blob printed by `install.sh
  print-strings` reflects these defaults. Flipping any of these to `1`
  requires explicit admin action through the Telemetry Settings page —
  the change is audited.
* **Raw-API-body capture is compile-time-gated.** `OTEL_LOG_RAW_API_BODIES`
  cannot be enabled at runtime in the default build. To enable raw-body
  storage, rebuild with `--with-raw-bodies` (the Anthropic doc warns this
  "implies consent to everything the other flags would reveal" — we treat
  that as binding policy).
* **Event retention is bounded at 90-day hot storage**, with an optional
  1-year cold tier on S3. See "Retention" below.
* `audit_log` rows live **forever** (or until explicit operator delete),
  per compliance regimes that require an indelible admin-action trail.

## Retention

| Store | Default | Driver |
| --- | --- | --- |
| Prometheus metrics | 90 days | `--storage.tsdb.retention.time=90d` |
| ClickHouse events | 90 days hot, optional cold S3 | `TTL ts + INTERVAL 90 DAY` |
| Tempo traces | 30 days | `block_retention: 720h` |
| Postgres OLTP | indefinite | manual cleanup |
| Postgres `audit_log` | **audit_log retention: forever** | no DELETE endpoint |

The 90-day window covers month-over-month trend reporting and the standard
SOC2 lookback. Org-specific extensions raise retention via the relevant
storage's config knob — there is no dashboard UI for retention change
because the change has compliance implications and should flow through
the same review process as other infrastructure changes.

## Redaction (Cowork content-gating)

The Cowork admin console exposes only endpoint / protocol / headers /
resource-attributes (DESIGN §6). There is no `OTEL_LOG_*` toggle on the
Cowork surface. If the org needs stricter content gating for Cowork events
than Anthropic's defaults, the lever is **server-side redaction in the
OTel Collector ingest pipeline**, configured via the dashboard's Redaction
page (`/admin/redaction`):

* `drop` — strip the attribute entirely before it lands in ClickHouse.
* `hash` — replace with a stable SHA-256 of the value (for per-user
  analytics without raw content).
* `redact` — regex-driven mask (for PII like emails, ticket IDs).
* `sample` — drop a percentage of matching events.

Each rule writes an `audit_log` row tagged `redaction_rules.create` and
takes effect on the next collector reload. The collector reload command
is documented under "Backup / Restart".

## Audit log

Every admin action — skill approval, redaction rule change, role grant,
managed-settings update, bootstrap — writes a row to the Postgres
`audit_log` table. The dashboard exposes it at `/admin/audit-log` for
admins, with CSV / JSON export. There is **no DELETE endpoint**; the
retention regime is "forever or operator-driven SQL truncate".

![Audit log view](./screenshots/admin-audit-log.png)

A few load-bearing Antis:

* No plaintext bearer token, OIDC client secret, or session secret ever
  appears in `before_json` / `after_json`. Audit rows are safe to share
  with compliance auditors.
* Role-gated: viewer and member roles get 403 on `/api/audit-log`.
* The CSV export applies the OWASP formula-injection guard (cells starting
  with `=` / `+` / `-` / `@` / `tab` / `CR` are prefixed with an apostrophe).

## Backup

Configure nightly backups via cron / systemd timer on the dashboard host:

```bash
# Postgres OLTP
docker compose exec -T postgres pg_dump -U cfo cfo \
    | gzip > /backup/pg-$(date -u +%F).sql.gz

# ClickHouse events (90-day hot window — backup what fits the rolling RPO)
docker compose exec -T clickhouse clickhouse-client \
    --query "BACKUP TABLE cfo.claude_events TO S3('s3://...', 'KEY', 'SECRET')"

# Prometheus snapshot (admin API must be on; default off — gate behind a
# firewall before enabling)
curl -s -XPOST http://localhost:9090/api/v1/admin/tsdb/snapshot
```

Restore drill: monthly. Re-run the OIDC discovery probe via
`./doctor.py --skip-docker --skip-env` after restore so a broken IdP
configuration surfaces before login traffic.

## Doctor

`./doctor.py` is a stdlib-only Python health-check. Run it after install
or when something feels off:

```bash
./doctor.py                # all checks
./doctor.py --skip-docker  # skip docker daemon + compose ps
./doctor.py --skip-env     # skip .env / brand asset checks
./doctor.py --skip-oidc    # skip OIDC discovery probe
```

Exit codes: `0` when every check is OK or WARN, non-zero on any FAIL. CI
and monitoring systems can hook the exit code directly.

## Roles & OIDC

| Role | Sees | Can do |
| --- | --- | --- |
| `viewer` | own activity only | read-only on own panels |
| `member` | own activity only | read-only on own panels |
| `admin` | all users' activity | approve / deprecate skills, manage MCP allowlist, edit brand, issue / revoke cc-agent tokens, edit any user's role, query audit log |

Role mapping is driven by the OIDC `groups` claim (override via
`CFO_OIDC_GROUPS_CLAIM`). The default admin groups are `admins` and
`fleet-admins`; override via `CFO_OIDC_ROLE_ADMIN_GROUPS` (comma-separated).

A user with no claim mapping is provisioned as `member` with empty scope
("Your account isn't linked to Claude telemetry yet — ask an admin to
link it"). An admin must run the link flow (set `account_uuid` or
`enduser_id` on the users row) before the user sees data.

The bootstrap admin minted by `install.sh bootstrap-admin` has the
`admin` role even when no OIDC groups claim is configured — it exists
so the org can complete OIDC setup from inside the dashboard.
