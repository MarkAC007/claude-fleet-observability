# claude-fleet-observability — web (M2)
#
# FastAPI dashboard backend. Owns the OIDC + ForwardAuth + session flow and the
# scope_to_user() query injector. Single base = python:3.12-slim pinned.

FROM python:3.12-slim@sha256:034724ef64585eeb0a82e94e1ad84d2573b27a764a30bd1ad79e3b34d7e34dca

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

# Glob COPY per rig followup: enumerated lists break when a new module lands.
COPY cfo_web/*.py /app/cfo_web/

EXPOSE 8000

CMD ["uvicorn", "cfo_web.app:app", "--host", "0.0.0.0", "--port", "8000"]
