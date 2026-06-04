"""M10 step 2 — `otel-collector/traces-overlay.yaml`.

Asserts the collector traces overlay declares a `traces` pipeline whose
exporter is `otlphttp` targeting Tempo's OTLP/HTTP receiver. The overlay
must NOT touch metrics or logs — it's strictly additive (M4 redaction-overlay
pattern, applied via a third `--config=` arg on the collector).
"""

from __future__ import annotations

from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent
OVERLAY = REPO_ROOT / "otel-collector" / "traces-overlay.yaml"


def _overlay() -> dict:
    assert OVERLAY.exists(), f"traces-overlay.yaml missing at {OVERLAY}"
    return yaml.safe_load(OVERLAY.read_text())


def test_overlay_declares_traces_pipeline() -> None:
    cfg = _overlay()
    pipelines = cfg["service"]["pipelines"]
    assert "traces" in pipelines, (
        f"traces pipeline missing; got pipelines={list(pipelines)}"
    )


def test_overlay_exporter_targets_tempo_otlphttp() -> None:
    cfg = _overlay()
    exporters = cfg["exporters"]
    # Per learning [memory:pattern] M1 — OTel binds processor/exporter TYPE
    # from the name prefix before '/'. Custom-named exporters must be
    # `<type>/<name>`. Tempo exporter is otlphttp/tempo.
    assert "otlphttp/tempo" in exporters, (
        f"otlphttp/tempo exporter missing; got {list(exporters)}"
    )
    endpoint = exporters["otlphttp/tempo"]["endpoint"]
    assert endpoint == "http://tempo:4318", (
        f"exporter must target Tempo's OTLP/HTTP receiver at http://tempo:4318; "
        f"got {endpoint!r}"
    )


def test_overlay_traces_pipeline_uses_batch_processor() -> None:
    cfg = _overlay()
    processors = cfg["service"]["pipelines"]["traces"]["processors"]
    assert "batch" in processors, (
        f"traces pipeline must batch before export; got processors={processors}"
    )


def test_overlay_does_not_touch_metrics_or_logs() -> None:
    cfg = _overlay()
    pipelines = cfg["service"]["pipelines"]
    # Overlay is additive — it must not re-declare metrics/logs (those live in
    # base config.yaml). If they appear here, the layered merge would shadow.
    assert set(pipelines) == {"traces"}, (
        f"traces-overlay must declare ONLY the traces pipeline; got {set(pipelines)}"
    )


def test_overlay_does_not_drop_session_id_from_spans() -> None:
    """§16 mitigation drops session.id from METRICS only — spans must retain
    it so traces correlate to events. Assert no attributes/* processor in
    this overlay deletes session.id."""
    cfg = _overlay()
    processors = cfg.get("processors", {})
    for name, body in processors.items():
        if not name.startswith("attributes"):
            continue
        for action in body.get("actions", []):
            if action.get("action") == "delete":
                assert action.get("key") != "session.id", (
                    f"processor {name!r} must NOT drop session.id from spans — "
                    f"that breaks trace<->event join-back."
                )
