"""Caddyfile invariants — listens on :7780, proxies OTLP-HTTP to collector, /healthz=200, no TLS in M1."""

import re
from pathlib import Path

CADDY = Path(__file__).resolve().parent.parent / "Caddyfile"


def _text():
    return CADDY.read_text()


def test_listens_on_7780():
    assert re.search(r":7780\s*\{", _text()), "Caddyfile must declare a `:7780 {` site block"


def test_proxies_otlp_logs_to_collector_4318():
    assert re.search(
        r"reverse_proxy\s+/v1/logs\*?\s+otel-collector:4318", _text()
    ), "Caddy must reverse_proxy /v1/logs* to otel-collector:4318"


def test_proxies_otlp_metrics_to_collector_4318():
    assert re.search(
        r"reverse_proxy\s+/v1/metrics\*?\s+otel-collector:4318", _text()
    ), "Caddy must reverse_proxy /v1/metrics* to otel-collector:4318"


def test_healthz_responds_200():
    assert re.search(r"respond\s+/healthz\s+200", _text()), (
        "Caddyfile must `respond /healthz 200` so runs_end_to_end has a probe"
    )


def test_no_tls_directives_in_m1():
    text = _text()
    # M1 is plain HTTP (Anti: in the plan). Specifically forbid `tls`, `acme_*`,
    # and `auto_https` enable. Allow `auto_https off` since that's a disable.
    stripped = "\n".join(ln.split("#", 1)[0] for ln in text.splitlines())
    assert not re.search(r"^\s*tls\b", stripped, re.MULTILINE), "M1 must NOT terminate TLS"
    assert not re.search(r"\bacme_[a-z_]+\b", stripped), "M1 must NOT configure ACME"
