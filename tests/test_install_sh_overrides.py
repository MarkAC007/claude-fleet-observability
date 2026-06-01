"""M9 step 3 — `install.sh overrides <profile>`.

Asserts that the profile-overlay subcommand emits a parseable docker-compose
override file with the right service + port + depends_on shape and a
version-pinned image (no `:latest`).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL = REPO_ROOT / "install.sh"


def _run_overrides(workdir: Path, profile: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ}
    return subprocess.run(
        ["bash", str(INSTALL), "overrides", profile],
        capture_output=True,
        text=True,
        env=env,
        cwd=workdir,
        timeout=10,
    )


def _bootstrap_workdir(tmp_path: Path) -> Path:
    # install.sh resolves SCRIPT_DIR relative to its own location, so we run
    # from a tmp cwd; the script reads/writes overrides relative to cwd via
    # an explicit CFO_OUTPUT_DIR env override.
    (tmp_path / "brand").mkdir(exist_ok=True)
    return tmp_path


def _assert_image_pinned(image: str) -> None:
    assert image, "service must declare an image"
    assert not image.endswith(":latest"), (
        f"image {image!r} pinned at :latest — must be version-pinned"
    )
    # Version-pin format: name:semver (e.g. grafana/grafana:11.4.0).
    # The pin may also be a digest (@sha256:...) if a future revision wants.
    assert ":" in image and not image.endswith(":"), (
        f"image {image!r} must declare a version tag"
    )


def test_overrides_with_grafana(tmp_path) -> None:
    work = _bootstrap_workdir(tmp_path)
    env = {**os.environ, "CFO_OUTPUT_DIR": str(work)}
    result = subprocess.run(
        ["bash", str(INSTALL), "overrides", "with-grafana"],
        capture_output=True,
        text=True,
        env=env,
        cwd=work,
        timeout=10,
    )
    assert result.returncode == 0, (
        f"overrides with-grafana exited {result.returncode}; "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    overlay = work / "compose.with-grafana.yaml"
    assert overlay.exists(), f"{overlay} not emitted"
    parsed = yaml.safe_load(overlay.read_text())
    assert "services" in parsed
    assert set(parsed["services"]) == {"grafana"}
    grafana = parsed["services"]["grafana"]
    _assert_image_pinned(grafana["image"])
    assert grafana["image"].startswith("grafana/grafana:")
    # Port :3000 exposed on the host
    ports = grafana.get("ports", [])
    assert any("3000" in str(p) for p in ports), f"grafana missing :3000 — got {ports}"
    # depends_on prometheus
    depends = grafana.get("depends_on") or []
    if isinstance(depends, dict):
        depends = list(depends)
    assert "prometheus" in depends, (
        f"grafana must depend on prometheus; got {depends}"
    )


def test_overrides_with_tempo(tmp_path) -> None:
    work = _bootstrap_workdir(tmp_path)
    env = {**os.environ, "CFO_OUTPUT_DIR": str(work)}
    result = subprocess.run(
        ["bash", str(INSTALL), "overrides", "with-tempo"],
        capture_output=True,
        text=True,
        env=env,
        cwd=work,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    overlay = work / "compose.with-tempo.yaml"
    assert overlay.exists()
    parsed = yaml.safe_load(overlay.read_text())
    # M10 — the with-tempo overlay also layers otel-collector to add the
    # traces overlay command/volume; tests/test_install_sh_overrides_m10.py
    # owns the detailed shape assertions for that layer.
    assert "tempo" in parsed["services"]
    tempo = parsed["services"]["tempo"]
    _assert_image_pinned(tempo["image"])
    assert tempo["image"].startswith("grafana/tempo:")


def test_overrides_minimal_emits_no_file(tmp_path) -> None:
    work = _bootstrap_workdir(tmp_path)
    env = {**os.environ, "CFO_OUTPUT_DIR": str(work)}
    result = subprocess.run(
        ["bash", str(INSTALL), "overrides", "minimal"],
        capture_output=True,
        text=True,
        env=env,
        cwd=work,
        timeout=10,
    )
    assert result.returncode == 0
    # No overlay files should exist
    overlays = list(work.glob("compose.with-*.yaml"))
    assert overlays == [], f"minimal profile must emit no overlays, got {overlays}"


def test_overrides_with_grafana_and_tempo(tmp_path) -> None:
    work = _bootstrap_workdir(tmp_path)
    env = {**os.environ, "CFO_OUTPUT_DIR": str(work)}
    result = subprocess.run(
        ["bash", str(INSTALL), "overrides", "with-grafana-and-tempo"],
        capture_output=True,
        text=True,
        env=env,
        cwd=work,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert (work / "compose.with-grafana.yaml").exists()
    assert (work / "compose.with-tempo.yaml").exists()


def test_overrides_rejects_unknown_profile(tmp_path) -> None:
    work = _bootstrap_workdir(tmp_path)
    env = {**os.environ, "CFO_OUTPUT_DIR": str(work)}
    result = subprocess.run(
        ["bash", str(INSTALL), "overrides", "with-clickhouse-replicas"],
        capture_output=True,
        text=True,
        env=env,
        cwd=work,
        timeout=10,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "unknown profile" in combined.lower()
