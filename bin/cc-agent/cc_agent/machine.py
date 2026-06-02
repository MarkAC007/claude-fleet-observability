"""Stable per-host machine identity resolution.

The cc-agent binds its bearer to the host that claimed it. The dashboard
stores the machine_id on `cc_agent_tokens`; every subsequent server call
sends `X-CC-Agent-Machine-Id`. The expectation: this value is stable across
reboots and routine OS upgrades on the same physical host.

Sources, in preference order per OS:
- Linux: `/etc/machine-id`.
- macOS: `IOPlatformUUID` via `ioreg`.
- Windows: HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid (winreg).
- Fallback (any OS): `uuid.getnode()` (NIC-derived 48-bit int → hex). This
  is the documented v1 fallback; loss requires the user to re-claim, which
  is the intended ergonomics per DESIGN §5.
"""

from __future__ import annotations

import platform
import subprocess
import uuid


_LINUX_MACHINE_ID_PATH = "/etc/machine-id"


def _macos_machine_id() -> str:
    """Parse ioreg output for IOPlatformUUID."""
    out = subprocess.check_output(
        ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
        text=True,
    )
    for line in out.splitlines():
        if "IOPlatformUUID" in line:
            # `"IOPlatformUUID" = "ABCD-…"` — split on '"' and take the last
            # quoted segment.
            parts = [p for p in line.split('"') if p]
            return parts[-1].strip()
    raise RuntimeError("IOPlatformUUID not found in ioreg output")


def _windows_machine_guid() -> str:
    """Read HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid."""
    import winreg  # type: ignore[import-not-found]

    key = winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Microsoft\Cryptography",
    )
    try:
        value, _ = winreg.QueryValueEx(key, "MachineGuid")
        return str(value)
    finally:
        winreg.CloseKey(key)


def _fallback() -> str:
    return f"{uuid.getnode():x}"


def resolve_machine_id(system: str | None = None) -> str:
    sys_name = system or platform.system()
    try:
        if sys_name == "Linux":
            with open(_LINUX_MACHINE_ID_PATH, "r", encoding="utf-8") as f:
                return f.read().strip()
        if sys_name == "Darwin":
            return _macos_machine_id()
        if sys_name == "Windows":
            return _windows_machine_guid()
    except (OSError, RuntimeError, subprocess.SubprocessError):
        pass
    return _fallback()
