"""otel-collector config invariants — receivers, the §16 attributes processor, exporters."""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
CFG = REPO / "otel-collector" / "config.yaml"


def _load():
    return yaml.safe_load(CFG.read_text())


def test_otlp_receiver_on_grpc_and_http():
    cfg = _load()
    receivers = cfg.get("receivers", {})
    otlp = receivers.get("otlp", {})
    protocols = otlp.get("protocols", {})
    assert "grpc" in protocols, "OTLP gRPC receiver required"
    assert "http" in protocols, "OTLP HTTP receiver required"
    grpc_ep = protocols["grpc"].get("endpoint", "")
    http_ep = protocols["http"].get("endpoint", "")
    assert grpc_ep.endswith(":4317"), f"OTLP gRPC must listen on :4317; got {grpc_ep}"
    assert http_ep.endswith(":4318"), f"OTLP HTTP must listen on :4318; got {http_ep}"


def test_logs_pipeline_exports_to_clickhouse():
    cfg = _load()
    logs = cfg["service"]["pipelines"]["logs"]
    assert any("clickhouse" in e for e in logs.get("exporters", [])), (
        f"logs pipeline must export to clickhouse; got {logs.get('exporters')}"
    )


def test_metrics_pipeline_exports_to_prometheus():
    cfg = _load()
    metrics = cfg["service"]["pipelines"]["metrics"]
    assert any("prometheus" in e for e in metrics.get("exporters", [])), (
        f"metrics pipeline must export to prometheus; got {metrics.get('exporters')}"
    )


def test_attributes_processor_drops_session_id_from_metrics_only():
    cfg = _load()
    processors = cfg["processors"]
    # find a metrics-scoped attributes processor — name must be addressable from a pipeline
    metrics_pl = cfg["service"]["pipelines"]["metrics"]
    metrics_procs = metrics_pl.get("processors", [])
    logs_pl = cfg["service"]["pipelines"]["logs"]
    logs_procs = logs_pl.get("processors", [])

    drop_proc = None
    for name in metrics_procs:
        proc = processors.get(name, {})
        if not isinstance(proc, dict):
            continue
        actions = proc.get("actions", [])
        keys = {a.get("key") for a in actions if a.get("action") == "delete"}
        if "session.id" in keys:
            drop_proc = name
            break
    assert drop_proc is not None, (
        "metrics pipeline must include an attributes processor with a delete action for 'session.id'"
    )

    # The same processor name must NOT be present on the logs pipeline — events keep session.id.
    assert drop_proc not in logs_procs, (
        f"events pipeline must retain session.id; processor '{drop_proc}' leaked onto logs pipeline"
    )


def test_attributes_processor_also_drops_user_email_from_metrics():
    cfg = _load()
    processors = cfg["processors"]
    metrics_procs = cfg["service"]["pipelines"]["metrics"].get("processors", [])
    keys_dropped = set()
    for name in metrics_procs:
        proc = processors.get(name, {})
        for action in proc.get("actions", []):
            if action.get("action") == "delete":
                keys_dropped.add(action.get("key"))
    assert "user.email" in keys_dropped, (
        f"metrics pipeline must also drop user.email; deleted keys = {keys_dropped}"
    )
