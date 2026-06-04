"""M10 step 1 — `tempo/tempo.yaml` runtime config.

Asserts the Tempo config file declares OTLP receivers (gRPC + HTTP), uses the
local storage backend pointing under `/var/tempo`, and pins compaction's
`block_retention` to `720h` (DESIGN §4 "30d retention" verbatim).
"""

from __future__ import annotations

from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPO_YAML = REPO_ROOT / "tempo" / "tempo.yaml"


def _config() -> dict:
    assert TEMPO_YAML.exists(), f"tempo/tempo.yaml missing at {TEMPO_YAML}"
    return yaml.safe_load(TEMPO_YAML.read_text())


def test_tempo_has_otlp_grpc_and_http_receivers() -> None:
    cfg = _config()
    receivers = cfg["distributor"]["receivers"]
    assert "otlp" in receivers, (
        f"otlp receiver missing from distributor; got {receivers}"
    )
    protocols = receivers["otlp"]["protocols"]
    assert "grpc" in protocols, "otlp.grpc protocol missing"
    assert "http" in protocols, "otlp.http protocol missing"


def test_tempo_local_storage_under_var_tempo() -> None:
    cfg = _config()
    backend = cfg["storage"]["trace"]["backend"]
    assert backend == "local", (
        f"backend must be 'local' for single-host v1; got {backend!r}"
    )
    local_path = cfg["storage"]["trace"]["local"]["path"]
    assert local_path.startswith("/var/tempo"), (
        f"local trace path must live under /var/tempo (the docker volume mount target); "
        f"got {local_path!r}"
    )


def test_tempo_block_retention_is_30_days() -> None:
    cfg = _config()
    retention = cfg["compactor"]["compaction"]["block_retention"]
    assert retention == "720h", (
        f"DESIGN §4 mandates 30d retention; compactor.compaction.block_retention "
        f"must be '720h', got {retention!r}"
    )
