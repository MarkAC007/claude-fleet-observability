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
    OIDC_ISSUER_URL
    OIDC_CLIENT_ID
    OIDC_CLIENT_SECRET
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
cmd_validate() {
    [ -f "$ENV_FILE" ] || die "missing required key: env file $ENV_FILE not found"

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
    issuer="$(env_get OIDC_ISSUER_URL)"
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

# -------- subcommand dispatch --------
main() {
    if [ "$#" -eq 0 ]; then
        die "no subcommand (try: validate | overrides | bootstrap-admin | print-strings)"
    fi
    case "$1" in
        validate)
            shift
            cmd_validate "$@"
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
