# claude-fleet-observability — mock-oidc (M2)
#
# Tiny in-repo OIDC provider for dev / CI. Discovery + JWKS + authorize + token.
# NOT for production — production deployments swap CFO_OIDC_ISSUER_URL to
# Authentik / Keycloak / Okta / Azure / Google.

FROM python:3.12-slim@sha256:034724ef64585eeb0a82e94e1ad84d2573b27a764a30bd1ad79e3b34d7e34dca

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

COPY mock_oidc/*.py /app/mock_oidc/

EXPOSE 8080

CMD ["uvicorn", "mock_oidc.app:app", "--host", "0.0.0.0", "--port", "8080"]
