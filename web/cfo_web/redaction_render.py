"""M4 redaction-overlay YAML renderer.

Maps each (action, target_attr, pattern) tuple to a hard-coded OTel
collector processor template. User input flows ONLY into safe substitutions
(processor name fragments + scalar values inside a structured YAML
document) — never into freeform YAML.

The rendered overlay merges with the base `otel-collector/config.yaml`
via OTel's `--config=` multi-config flag. Because OTel replaces (rather
than appends to) the `service.pipelines.<name>.processors` list when both
configs define it, the overlay redefines those lists with the M1 base
entries plus the new processor names.

Allowlist: only `attributes`, `transform`, `redaction`, `filter` may
appear as processor types (the prefix before '/'). Each rule's `action`
maps to exactly one type; the user can't widen this with target_attr or
pattern values.
"""

from __future__ import annotations

import yaml

from cfo_web.settings_store import RedactionRule


PROCESSOR_TYPE_ALLOWLIST: frozenset[str] = frozenset(
    {"attributes", "transform", "redaction", "filter"}
)


# Base pipeline processor lists from M1's otel-collector/config.yaml.
# Kept in sync structurally — the test_compose_redaction_overlay step asserts
# the base config still contains exactly these processor names.
BASE_LOGS_PROCESSORS: tuple[str, ...] = ("batch",)
BASE_METRICS_PROCESSORS: tuple[str, ...] = (
    "attributes/drop_high_cardinality_for_metrics",
    "batch",
)


# ----- per-action processor templates -------------------------------------


def _drop(rule: RedactionRule) -> tuple[str, dict]:
    name = f"attributes/redact_m4_drop_{rule.id}"
    body = {
        "actions": [
            {"action": "delete", "key": rule.target_attr},
        ],
    }
    return name, body


def _hash(rule: RedactionRule) -> tuple[str, dict]:
    name = f"transform/redact_m4_hash_{rule.id}"
    body = {
        "log_statements": [
            {
                "context": "log",
                "statements": [
                    f'set(attributes["{rule.target_attr}"], SHA256(attributes["{rule.target_attr}"])) where attributes["{rule.target_attr}"] != nil',
                ],
            },
        ],
    }
    return name, body


def _redact(rule: RedactionRule) -> tuple[str, dict]:
    name = f"redaction/redact_m4_redact_{rule.id}"
    pattern = rule.pattern or ""
    body = {
        "allow_all_keys": True,
        "blocked_values": [pattern] if pattern else [],
        "summary": "info",
    }
    return name, body


def _sample(rule: RedactionRule) -> tuple[str, dict]:
    name = f"filter/redact_m4_sample_{rule.id}"
    # Drop log records whose target_attr key is non-nil (= "sample-out").
    body = {
        "logs": {
            "log_record": [
                f'attributes["{rule.target_attr}"] != nil',
            ],
        },
    }
    return name, body


_ACTION_DISPATCH = {
    "drop": _drop,
    "hash": _hash,
    "redact": _redact,
    "sample": _sample,
}


def render(rules: list[RedactionRule]) -> str:
    """Render the YAML overlay for the given rules.

    Inactive rules are skipped. Unknown actions raise immediately — this
    should never happen because the store enforces the enum at write time.
    """
    processors: dict[str, dict] = {}
    log_proc_names: list[str] = []
    metric_proc_names: list[str] = []

    for rule in rules:
        if not rule.active:
            continue
        fn = _ACTION_DISPATCH.get(rule.action)
        if fn is None:
            raise ValueError(f"unknown action: {rule.action!r}")
        name, body = fn(rule)
        # Hard double-check: the rendered name's type prefix must be in the allowlist.
        proc_type = name.split("/", 1)[0]
        if proc_type not in PROCESSOR_TYPE_ALLOWLIST:
            raise ValueError(
                f"renderer produced disallowed processor type: {proc_type!r}"
            )
        processors[name] = body
        if rule.surface in ("claude_code", "both"):
            log_proc_names.append(name)
            metric_proc_names.append(name)
        elif rule.surface == "cowork":
            # Cowork events arrive on the same OTLP receiver / logs pipeline
            # as Claude Code, so the processor lands on the logs pipeline.
            log_proc_names.append(name)

    doc = {
        "processors": processors,
        "service": {
            "pipelines": {
                "logs": {
                    "processors": list(BASE_LOGS_PROCESSORS) + log_proc_names,
                },
                "metrics": {
                    "processors": list(BASE_METRICS_PROCESSORS) + metric_proc_names,
                },
            },
        },
    }
    return yaml.safe_dump(doc, sort_keys=False)
