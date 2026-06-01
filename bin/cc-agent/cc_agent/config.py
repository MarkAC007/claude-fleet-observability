r"""OS-aware filesystem layout for the cc-agent runtime state.

The agent stores its per-user bearer token, daemon log, and reconcile state
in OS-appropriate locations:

- Linux / macOS — `$XDG_CONFIG_HOME/cc-agent/` (default `~/.config/cc-agent/`).
- Windows       — `%APPDATA%\cc-agent\`.

All paths are computed from environment variables; no platform-specific
ioctl / registry calls happen at import time so unit tests can monkeypatch
`HOME` / `APPDATA` and ask for any system.
"""

from __future__ import annotations

import os
import platform
from pathlib import Path


def _config_dir_for(*, system: str) -> Path:
    if system == "Windows":
        base = os.environ.get("APPDATA")
        if base:
            return Path(base) / "cc-agent"
        # Fallback when APPDATA missing (rare; CI fixtures).
        return Path(os.environ.get("HOME", str(Path.home()))) / "cc-agent"
    # Linux + macOS.
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "cc-agent"
    home = os.environ.get("HOME") or str(Path.home())
    return Path(home) / ".config" / "cc-agent"


def config_dir(system: str | None = None) -> Path:
    return _config_dir_for(system=system or platform.system())


def token_path_for(*, system: str) -> Path:
    return _config_dir_for(system=system) / "token"


def token_path(system: str | None = None) -> Path:
    return token_path_for(system=system or platform.system())


def log_path(system: str | None = None) -> Path:
    return config_dir(system) / "cc-agent.log"


def backfill_state_path(system: str | None = None) -> Path:
    return config_dir(system) / "backfill.json"
