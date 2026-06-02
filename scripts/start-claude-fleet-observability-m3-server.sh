#!/usr/bin/env bash
# Start the M3 dashboard stack and wait for /healthz.
#
# Idempotent: if /healthz already returns 200 we short-circuit so the
# runs_end_to_end gate can call this repeatedly without rebuilding.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

HEALTH_URL="http://localhost:7780/healthz"

probe() {
  curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1
}

if probe; then
  echo "M3 stack already healthy at $HEALTH_URL — short-circuit."
  exit 0
fi

echo "Bringing up M3 stack via docker compose..."
docker compose -f compose.yaml up -d --build --wait

# Wait up to 90s for /healthz.
for i in $(seq 1 45); do
  if probe; then
    echo "M3 stack healthy."
    exit 0
  fi
  sleep 2
done

echo "TIMEOUT waiting for $HEALTH_URL"
docker compose -f compose.yaml ps
exit 1
