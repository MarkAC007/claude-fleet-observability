# claude-fleet-observability — web (M5)
#
# Build context: REPO ROOT (compose.yaml sets `context: .` so the
# skill-bundle/ directory at the repo root is reachable for the M5 bundle
# copy). Earlier milestones used `./web` as the context — that's now
# encoded into every COPY path via the `web/` prefix below.
#
# Two-stage build:
#   1. ui-build (node:20-slim, pinned) — builds the React SPA → dist/
#   2. final   (python:3.12-slim, pinned) — installs Python deps, COPYs the
#      Python source + SPA dist + bundled skills together. Single image.

FROM node:20-slim@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0 AS ui-build

WORKDIR /ui

# .npmrc carries the host supply-chain lockdown (min-release-age, ignore-scripts,
# allow-git=none) — MUST come before `npm ci`.
COPY web/cfo_web/ui/.npmrc /ui/.npmrc
COPY web/cfo_web/ui/package.json web/cfo_web/ui/package-lock.json* /ui/
RUN npm ci || (echo "no lockfile — committing initial generation" && \
    npm install --no-audit --no-fund --ignore-scripts && npm ci)

COPY web/cfo_web/ui/ /ui/
RUN npm run build


FROM python:3.12-slim@sha256:090ba77e2958f6af52a5341f788b50b032dd4ca28377d2893dcf1ecbdfdfe203

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY web/requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

# Glob COPY per rig followup: enumerated lists break when a new module is added.
COPY web/cfo_web/*.py /app/cfo_web/
COPY web/cfo_web/panels/*.py /app/cfo_web/panels/

# M5: bundled skills baked into the image. The lifespan seeder upserts
# them into skills_registry on first boot; the manifest + content endpoints
# serve them to reconcile-script clients.
COPY skill-bundle/ /app/skill-bundle/

# M9.1: ship the authoritative DDL alongside the app so the lifespan can apply
# it idempotently on every startup. The compose bind-mount only fires on first
# postgres-data-volume init; long-lived deploys never see tables added after.
COPY postgres/init.sql /app/postgres/init.sql

# Built SPA assets from the ui-build stage. The Vite config writes to
# `../static/dist` relative to the ui/ workdir, so the absolute path in the
# build container is /ui/static/dist (one level up from /ui).
RUN mkdir -p /app/cfo_web/static/dist
COPY --from=ui-build /ui/../static/dist /app/cfo_web/static/dist

EXPOSE 8000

CMD ["uvicorn", "cfo_web.app:app", "--host", "0.0.0.0", "--port", "8000"]
