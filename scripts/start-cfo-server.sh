#!/usr/bin/env bash
# start-cfo-server.sh — idempotent stack-up for the rig runs_end_to_end gate.
#
# Behaviour:
#   1. If http://localhost:${CFO_HOST_HTTP_PORT:-7780}/healthz returns 200, exit 0.
#   2. Else `docker compose up -d --wait` from the repo root and exit with its status.
#
# Called by the runs_end_to_end gate (project.json.serve_cmd) and by the
# integration test bring-up helpers.

set -euo pipefail

PORT="${CFO_HOST_HTTP_PORT:-7780}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$REPO_DIR"

if curl -fsS --max-time 2 "http://localhost:${PORT}/healthz" >/dev/null 2>&1; then
    echo "stack already healthy on :${PORT}"
    exit 0
fi

echo "bringing stack up via docker compose…"
docker compose up -d --wait
