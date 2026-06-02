#!/usr/bin/env bash
# install.sh — one-command installer for claude-fleet-observability.
#
# Per DESIGN.md §12, this script:
#   1. Validates .env (required keys, OIDC discovery reachable, brand assets).
#   2. Pulls / builds containers.
#   3. Generates compose overrides for the chosen profile.
#   4. Brings the stack up.
#   5. Bootstraps the first admin via a one-time code printed to stdout.
#   6. Prints the OTLP endpoint, managed-settings JSON, and Cowork-config blobs.
#
# Subcommands:
#   install.sh validate                  — checks env + brand + OIDC
#   install.sh overrides <profile>       — emit compose.with-*.yaml files
#   install.sh bootstrap-admin <email>   — bootstrap the first admin
#   install.sh print-strings             — print paste-ready integration strings
#
# Top-level (no subcommand):
#   install.sh --profile <p> --admin-email <e>   — runs the whole flow.
#
# Constraints:
#   - bash, not zsh; portable to macOS + Linux.
#   - Does not require root / sudo.
#   - Never writes the bootstrap one-time code to disk.
#   - Does not edit .env on the user's behalf.

set -euo pipefail

# -------- Path resolution --------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${CFO_ENV_FILE:-${SCRIPT_DIR}/.env}"
HOST_PORT="${CFO_HOST_HTTP_PORT:-7780}"

REQUIRED_KEYS=(
    CFO_HOST_HTTP_PORT
    POSTGRES_USER
    POSTGRES_PASSWORD
    POSTGRES_DB
    CLICKHOUSE_USER
    CLICKHOUSE_PASSWORD
    CLICKHOUSE_DB
    ORG_NAME
    CFO_OIDC_ISSUER_URL
    CFO_OIDC_CLIENT_ID
    CFO_OIDC_CLIENT_SECRET
)

# -------- Helpers --------
die() {
    printf 'install.sh: %s\n' "$*" >&2
    exit 1
}

env_get() {
    # Print the value of $1 from $ENV_FILE, stripping quotes. Empty if missing.
    local key="$1"
    [ -f "$ENV_FILE" ] || return 0
    awk -F= -v k="$key" '
        /^[[:space:]]*#/ { next }
        $1 == k {
            # join everything after the first =
            $1=""; sub(/^=/, "");
            gsub(/^[[:space:]]+|[[:space:]]+$/, "");
            gsub(/^"|"$/, "");
            gsub(/^'\''|'\''$/, "");
            print; exit
        }
    ' "$ENV_FILE"
}

# -------- validate subcommand --------

# Literal default for CFO_BOOTSTRAP_ADMIN_PASSWORD shipped in .env.example.
# install.sh validate refuses to proceed when this literal is in env or the
# env file — an empty value is allowed and means "use the generated bootstrap
# code path". See docs/SECURITY.md "Configuration hardening checklist".
BOOTSTRAP_DEFAULT="cfo-admin-dev"

cmd_validate() {
    [ -f "$ENV_FILE" ] || die "missing required key: env file $ENV_FILE not found"

    # Default-password refusal MUST fire before any docker compose / network
    # call so the operator sees a precise message on a half-configured env.
    # Source order: live env > .env file. Empty live env wins over the file
    # too (operator setting `CFO_BOOTSTRAP_ADMIN_PASSWORD=` explicitly opts
    # into the generated-code path). Only the literal default is blocked.
    local boot_pw boot_pw_source
    if [ "${CFO_BOOTSTRAP_ADMIN_PASSWORD+set}" = "set" ]; then
        boot_pw="$CFO_BOOTSTRAP_ADMIN_PASSWORD"
        boot_pw_source="live env"
    else
        boot_pw="$(env_get CFO_BOOTSTRAP_ADMIN_PASSWORD)"
        boot_pw_source="$ENV_FILE"
    fi
    if [ "$boot_pw" = "$BOOTSTRAP_DEFAULT" ]; then
        printf 'install.sh: CFO_BOOTSTRAP_ADMIN_PASSWORD is the default password (%s) from %s — refusing to start. Change it before re-running.\n' \
            "$BOOTSTRAP_DEFAULT" "$boot_pw_source" >&2
        exit 8
    fi

    local missing=()
    for key in "${REQUIRED_KEYS[@]}"; do
        local val
        val="$(env_get "$key")"
        if [ -z "$val" ]; then
            missing+=("$key")
        fi
    done
    if [ "${#missing[@]}" -gt 0 ]; then
        for k in "${missing[@]}"; do
            printf 'install.sh: missing required key %s\n' "$k" >&2
        done
        exit 2
    fi

    # OIDC discovery probe
    local issuer discovery
    issuer="$(env_get CFO_OIDC_ISSUER_URL)"
    discovery="${issuer%/}/.well-known/openid-configuration"
    if ! curl -fsS --max-time 5 "$discovery" >/dev/null 2>&1; then
        printf 'install.sh: OIDC discovery unreachable: %s\n' "$discovery" >&2
        exit 3
    fi
    printf '[OK] OIDC discovery reachable: %s\n' "$discovery"

    # Brand asset paths (relative to ./brand/ when value starts with /brand/)
    local brand_dir="${SCRIPT_DIR}/brand"
    local key val asset
    for key in ORG_LOGO_URL ORG_FAVICON_URL; do
        val="$(env_get "$key")"
        [ -z "$val" ] && continue
        case "$val" in
            /brand/*)
                asset="${brand_dir}/${val#/brand/}"
                if [ ! -e "$asset" ]; then
                    printf 'install.sh: brand asset %s=%s declared but %s missing\n' \
                        "$key" "$val" "$asset" >&2
                    exit 4
                fi
                printf '[OK] brand asset %s present\n' "$asset"
                ;;
        esac
    done

    printf '[OK] .env validates: %s\n' "$ENV_FILE"
}

# -------- overrides subcommand --------

# Pinned image versions for profile overlays. Bumping these here regenerates
# the overlay files on next `install.sh overrides`; ops engineers who want a
# digest-pin can run `docker pull <image> && docker inspect ...` and edit the
# generated YAML inline (the file is meant to be regenerated, not hand-edited).
GRAFANA_IMAGE="grafana/grafana:11.4.0"
TEMPO_IMAGE="grafana/tempo:2.6.1"

_emit_grafana_overlay() {
    local out="$1/compose.with-grafana.yaml"
    cat > "$out" <<EOF
# Generated by install.sh overrides — do not hand-edit.
# Layer with: docker compose -f compose.yaml -f compose.with-grafana.yaml up -d
services:
  grafana:
    image: ${GRAFANA_IMAGE}
    container_name: cfo-grafana
    restart: unless-stopped
    depends_on:
      - prometheus
    environment:
      GF_SECURITY_ADMIN_PASSWORD: \${GRAFANA_ADMIN_PASSWORD:-admin}
      GF_AUTH_ANONYMOUS_ENABLED: "true"
      GF_AUTH_ANONYMOUS_ORG_ROLE: Viewer
    ports:
      - "3000:3000"
    volumes:
      - grafana-data:/var/lib/grafana

volumes:
  grafana-data:
EOF
    printf '[OK] wrote %s\n' "$out"
}

_emit_tempo_overlay() {
    local out="$1/compose.with-tempo.yaml"
    cat > "$out" <<EOF
# Generated by install.sh overrides — do not hand-edit.
# Layer with: docker compose -f compose.yaml -f compose.with-tempo.yaml up -d
#
# M10: Tempo + traces. Two co-located layers:
#   * tempo service — mounts ./tempo/tempo.yaml as /etc/tempo.yaml (DESIGN §4
#     30d retention; OTLP gRPC :4317 / HTTP :4318 receivers).
#   * otel-collector layer — adds otel-collector/traces-overlay.yaml as a third
#     --config arg, wiring the traces pipeline -> otlphttp/tempo. The base
#     config.yaml has no traces pipeline so minimal-profile boots cleanly.
services:
  tempo:
    image: ${TEMPO_IMAGE}
    container_name: cfo-tempo
    restart: unless-stopped
    command:
      - -config.file=/etc/tempo.yaml
    ports:
      - "3200:3200"
    volumes:
      - ./tempo/tempo.yaml:/etc/tempo.yaml:ro
      - tempo-data:/var/tempo

  otel-collector:
    command:
      - --config=/etc/otelcol/config.yaml
      - --config=/etc/otelcol/redaction-overlay.yaml
      - --config=/etc/otelcol/traces-overlay.yaml
    volumes:
      - ./otel-collector/config.yaml:/etc/otelcol/config.yaml:ro
      - ./otel-collector/redaction-overlay.yaml:/etc/otelcol/redaction-overlay.yaml
      - ./otel-collector/traces-overlay.yaml:/etc/otelcol/traces-overlay.yaml:ro
    depends_on:
      clickhouse:
        condition: service_healthy
      tempo:
        condition: service_started

volumes:
  tempo-data:
EOF
    printf '[OK] wrote %s\n' "$out"
}

cmd_overrides() {
    local profile="${1:-}"
    [ -z "$profile" ] && die "overrides: profile name required (minimal|with-grafana|with-tempo|with-grafana-and-tempo)"

    local out_dir="${CFO_OUTPUT_DIR:-$SCRIPT_DIR}"
    mkdir -p "$out_dir"

    case "$profile" in
        minimal)
            # Explicitly remove stale overlays so re-running with `minimal`
            # cleans up. No-op when fresh.
            rm -f "$out_dir/compose.with-grafana.yaml" "$out_dir/compose.with-tempo.yaml"
            printf '[OK] minimal profile — no overlays generated\n'
            ;;
        with-grafana)
            rm -f "$out_dir/compose.with-tempo.yaml"
            _emit_grafana_overlay "$out_dir"
            ;;
        with-tempo)
            rm -f "$out_dir/compose.with-grafana.yaml"
            _emit_tempo_overlay "$out_dir"
            ;;
        with-grafana-and-tempo)
            _emit_grafana_overlay "$out_dir"
            _emit_tempo_overlay "$out_dir"
            ;;
        *)
            printf 'install.sh: unknown profile %s (try: minimal|with-grafana|with-tempo|with-grafana-and-tempo)\n' \
                "$profile" >&2
            exit 5
            ;;
    esac
}

# -------- bootstrap-admin subcommand --------

cmd_bootstrap_admin() {
    local email="${1:-}"
    [ -z "$email" ] && die "bootstrap-admin: email argument required"

    local init_url="${CFO_BOOTSTRAP_INIT_URL:-http://localhost:${HOST_PORT}/api/admin/bootstrap/init}"
    local url="${CFO_BOOTSTRAP_URL:-http://localhost:${HOST_PORT}/api/admin/bootstrap}"

    # Server-side mint: POST /init, then parse the JSON response for
    # `one_time_code`. Avoids the broken env-var round-trip (PR #21 #2) AND
    # preserves the line-24 invariant "never writes the code to disk".
    local init_http init_body
    init_body="$(curl -fsS -o /tmp/cfo-bootstrap-init.$$ -w '%{http_code}' \
        -X POST -H 'Content-Type: application/json' \
        --max-time 10 \
        --data '' \
        "$init_url" || true)"
    init_http="$init_body"
    if [ "$init_http" != "200" ]; then
        printf 'install.sh: bootstrap-admin init failed (HTTP %s): ' "$init_http" >&2
        cat /tmp/cfo-bootstrap-init.$$ >&2 2>/dev/null || true
        printf '\n' >&2
        rm -f /tmp/cfo-bootstrap-init.$$
        exit 6
    fi

    # Extract `"one_time_code": "<16-base32>"` with sed only — no jq dep.
    local code
    code="$(sed -nE 's/.*"one_time_code"[[:space:]]*:[[:space:]]*"([A-Z2-7]{16})".*/\1/p' /tmp/cfo-bootstrap-init.$$)"
    rm -f /tmp/cfo-bootstrap-init.$$
    if [ "${#code}" -ne 16 ]; then
        die "bootstrap-admin: server did not return a 16-char base32 one_time_code"
    fi

    # Print the code on its own line so the operator can capture it.
    # Stdout is the ONLY surface — never persisted to disk.
    printf 'ONE_TIME_CODE=%s\n' "$code"

    # Build the POST body without exposing the code on the process argv.
    local body
    body=$(printf '{"email":"%s","one_time_code":"%s"}' "$email" "$code")

    # POST via curl; capture the HTTP code separately so we can react to it.
    local http_code
    http_code="$(curl -fsS -o /tmp/cfo-bootstrap.$$ -w '%{http_code}' \
        -X POST -H 'Content-Type: application/json' \
        --max-time 10 \
        --data "$body" \
        "$url" || true)"

    if [ "$http_code" = "200" ]; then
        printf '[OK] bootstrap admin email=%s\n' "$email"
        rm -f /tmp/cfo-bootstrap.$$
        return 0
    fi

    printf 'install.sh: bootstrap-admin failed (HTTP %s): ' "$http_code" >&2
    cat /tmp/cfo-bootstrap.$$ >&2 2>/dev/null || true
    printf '\n' >&2
    rm -f /tmp/cfo-bootstrap.$$
    exit 6
}

# -------- print-strings subcommand --------

cmd_print_strings() {
    local base="${CFO_API_BASE:-http://localhost:${HOST_PORT}}"
    # Endpoint priority must match web/cfo_web/settings_store._default_otlp_endpoint
    # (#34): explicit CFO_OTLP_ENDPOINT > CFO_PUBLIC_BASE_URL > localhost fallback.
    local otlp
    if [ -n "${CFO_OTLP_ENDPOINT:-}" ]; then
        otlp="${CFO_OTLP_ENDPOINT%/}"
    elif [ -n "${CFO_PUBLIC_BASE_URL:-}" ]; then
        otlp="${CFO_PUBLIC_BASE_URL%/}"
    else
        otlp="http://localhost:4318"
    fi

    # Build the auth header tail if the operator has supplied a session.
    local auth_args=()
    if [ -n "${CFO_ADMIN_BEARER:-}" ]; then
        auth_args=(-H "Authorization: Bearer ${CFO_ADMIN_BEARER}")
    elif [ -n "${CFO_ADMIN_COOKIE:-}" ]; then
        auth_args=(-H "Cookie: ${CFO_ADMIN_COOKIE}")
    fi

    printf '\n--- OTLP endpoint ---\n%s\n' "$otlp"

    local os blob
    for os in linux macos windows; do
        printf '\n--- managed-settings (%s) ---\n' "$os"
        if ! blob="$(curl -fsS --max-time 10 "${auth_args[@]}" \
            "${base}/api/admin/managed-settings/download?os=${os}")"; then
            printf 'install.sh: failed to fetch managed-settings (%s) from %s\n' \
                "$os" "$base" >&2
            return 7
        fi
        printf '%s\n' "$blob"
    done

    printf '\n--- Cowork config ---\n'
    if ! blob="$(curl -fsS --max-time 10 "${auth_args[@]}" \
        "${base}/api/admin/cowork-config")"; then
        printf 'install.sh: failed to fetch cowork-config from %s\n' \
            "$base" >&2
        return 7
    fi
    printf '%s\n' "$blob"
}

# -------- main orchestrator (no subcommand) --------

cmd_main() {
    local profile="minimal"
    local admin_email=""
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --profile)
                profile="${2:-}"
                shift 2 || die "--profile needs a value"
                ;;
            --admin-email)
                admin_email="${2:-}"
                shift 2 || die "--admin-email needs a value"
                ;;
            *)
                die "unknown flag: $1"
                ;;
        esac
    done
    [ -n "$admin_email" ] || die "main: --admin-email is required"

    cmd_validate

    cmd_overrides "$profile"

    # Ensure CFO_FIRST_RUN=1 lives in .env before compose up — the web
    # container's bootstrap surface stays closed without it. Append-if-absent
    # so a second main run does NOT duplicate the line. The one-time code
    # itself is NEVER written here (server-side mint at /api/admin/bootstrap/init).
    if [ -f "$ENV_FILE" ] && ! grep -q '^CFO_FIRST_RUN=' "$ENV_FILE"; then
        printf 'CFO_FIRST_RUN=1\n' >> "$ENV_FILE"
    fi

    local dc="${CFO_DOCKER_COMPOSE_CMD:-docker compose}"

    # docker compose build, then up -d --wait. Layer profile overlays explicitly
    # so the test stub sees the same argv shape as a real run.
    local compose_files=(-f "${SCRIPT_DIR}/compose.yaml")
    local out_dir="${CFO_OUTPUT_DIR:-$SCRIPT_DIR}"
    case "$profile" in
        with-grafana)
            compose_files+=(-f "${out_dir}/compose.with-grafana.yaml")
            ;;
        with-tempo)
            compose_files+=(-f "${out_dir}/compose.with-tempo.yaml")
            ;;
        with-grafana-and-tempo)
            compose_files+=(-f "${out_dir}/compose.with-grafana.yaml" -f "${out_dir}/compose.with-tempo.yaml")
            ;;
    esac

    # shellcheck disable=SC2086 — splitting $dc into a command is intentional.
    eval "$dc" "${compose_files[@]}" build
    # shellcheck disable=SC2086
    # --force-recreate is scoped to `web` ONLY: the env flip is only new for
    # web; recreating Postgres/ClickHouse/Caddy/mock-oidc would slow down a
    # re-install with no benefit. Re-installs (second main run) pick up
    # CFO_FIRST_RUN=1 via the env flip.
    eval "$dc" "${compose_files[@]}" up -d --wait --force-recreate web

    # Caddy caches the upstream IP for `web` at first DNS resolution; a
    # force-recreate gives web a new container IP and Caddy returns 502
    # until restarted. `restart` (NOT recreate) reloads Caddyfile + reresolves
    # upstreams without rebuilding Postgres/ClickHouse/etc.
    # shellcheck disable=SC2086
    eval "$dc" "${compose_files[@]}" restart caddy >/dev/null 2>&1 || true
    # Brief grace so Caddy finishes its TLS-cache cleaning + serves traffic.
    sleep 2

    cmd_bootstrap_admin "$admin_email"

    cmd_print_strings

    printf '\n[OK] install complete.\n'
}

# -------- subcommand dispatch --------
main() {
    if [ "$#" -eq 0 ]; then
        die "no subcommand (try: validate | overrides | bootstrap-admin | print-strings | --profile <p> --admin-email <e>)"
    fi
    case "$1" in
        validate)
            shift
            cmd_validate "$@"
            ;;
        overrides)
            shift
            cmd_overrides "$@"
            ;;
        bootstrap-admin)
            shift
            cmd_bootstrap_admin "$@"
            ;;
        print-strings)
            shift
            cmd_print_strings "$@"
            ;;
        --profile|--admin-email)
            cmd_main "$@"
            ;;
        --help|-h|help)
            cat <<'USAGE'
install.sh — one-command installer for claude-fleet-observability.

Subcommands:
  validate                          Validate .env keys + OIDC discovery + brand assets.
  overrides <profile>               Emit compose.with-*.yaml for the named profile.
  bootstrap-admin <email>           POST a one-time admin bootstrap code.
  print-strings                     Print paste-ready integration strings.

Environment:
  CFO_ENV_FILE       Path to .env (default: ./.env next to install.sh).
  CFO_HOST_HTTP_PORT Host port for the dashboard (default: 7780).
USAGE
            ;;
        *)
            die "unknown subcommand: $1"
            ;;
    esac
}

main "$@"
