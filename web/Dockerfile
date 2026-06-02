# claude-fleet-observability — web (M3)
#
# Two-stage build:
#   1. ui-build (node:20-slim, pinned) — builds the React SPA → dist/
#   2. final   (python:3.12-slim, pinned) — installs Python deps, COPYs the
#      Python source + SPA dist together. Single container, single image.

FROM node:20-slim@sha256:bac8ff0b5302b06924a5e288fb4ceecef9c8bb0bb92515985d2efdc3a2447052 AS ui-build

WORKDIR /ui

# .npmrc carries the host supply-chain lockdown (min-release-age, ignore-scripts,
# allow-git=none) — MUST come before `npm ci`.
COPY cfo_web/ui/.npmrc /ui/.npmrc
COPY cfo_web/ui/package.json cfo_web/ui/package-lock.json* /ui/
RUN npm ci || (echo "no lockfile — committing initial generation" && \
    npm install --no-audit --no-fund --ignore-scripts && npm ci)

COPY cfo_web/ui/ /ui/
RUN npm run build


FROM python:3.12-slim@sha256:090ba77e2958f6af52a5341f788b50b032dd4ca28377d2893dcf1ecbdfdfe203

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

# Glob COPY per rig followup: enumerated lists break when a new module is added.
COPY cfo_web/*.py /app/cfo_web/
COPY cfo_web/panels/*.py /app/cfo_web/panels/

# Built SPA assets from the ui-build stage. The Vite config writes to
# `../static/dist` relative to the ui/ workdir, so the absolute path in the
# build container is /ui/static/dist (one level up from /ui).
RUN mkdir -p /app/cfo_web/static/dist
COPY --from=ui-build /ui/../static/dist /app/cfo_web/static/dist

EXPOSE 8000

CMD ["uvicorn", "cfo_web.app:app", "--host", "0.0.0.0", "--port", "8000"]
