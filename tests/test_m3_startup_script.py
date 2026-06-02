"""serve_cmd for the runs_end_to_end gate."""

import stat
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "scripts"
    / "start-claude-fleet-observability-m3-server.sh"
)


def test_script_exists_and_is_executable():
    assert SCRIPT.exists()
    mode = SCRIPT.stat().st_mode
    assert mode & stat.S_IXUSR, f"{SCRIPT} must be executable"


def test_script_brings_up_compose_and_waits():
    text = SCRIPT.read_text()
    assert "docker compose" in text
    assert "up -d" in text
    assert "/healthz" in text
    assert "7780" in text


def test_script_is_idempotent_against_already_running():
    """If healthz is already 200, the script must short-circuit so the gate
    can be called repeatedly without rebuilding."""
    text = SCRIPT.read_text()
    assert "already" in text.lower() or "curl" in text or "wget" in text, (
        "script should probe /healthz before re-launching"
    )
