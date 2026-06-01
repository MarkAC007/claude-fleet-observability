#!/usr/bin/env bash
# build.sh — produce a shiv-bundled cc-agent .pyz for the current platform.
#
# Outputs: dist/cc-agent-${PLATFORM}.pyz
#
# Used by the .github/workflows/cc-agent-release.yml matrix and by local
# smoke tests. The CI flow cosign-signs the result with keyless OIDC.

set -euo pipefail

PLATFORM="${PLATFORM:-$(python -c 'import platform,sys; sysmap={"Linux":"linux","Darwin":"macos","Windows":"windows"}; print(f"{sysmap[platform.system()]}_{platform.machine().lower()}")')}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${HERE}/dist/cc-agent-${PLATFORM}.pyz"

mkdir -p "${HERE}/dist"

cd "${HERE}"

python -m shiv \
    -c cc-agent \
    -o "${OUT}" \
    --reproducible \
    -p '/usr/bin/env python3' \
    .

echo "cc-agent: built ${OUT}"
