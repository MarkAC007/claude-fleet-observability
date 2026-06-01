"""First-run bootstrap one-time code mint store.

Protocol-plus-InMemory shape (mirrors `users`, `audit_log`, `brand_store`,
etc). Deliberately NOT backed by Postgres — the minted code MUST stay
process-local so a web-container restart issues a fresh code on the next
`POST /api/admin/bootstrap/init`. Persistent first-run consumption is
tracked separately in `audit_log` (the `bootstrap_admin` row).

Semantics:
  * `mint()`  — generate a 16-char base32 code (80 bits). Refuses with
    RuntimeError if a code is already outstanding (one-shot mint) or if a
    prior code has already been consumed in this process.
  * `consume(code)` — True only if `code` matches the outstanding mint;
    flips the consumed latch on success.
  * `is_consumed()` — True after a successful consume; never resets.
"""

from __future__ import annotations

import secrets
from typing import Protocol, runtime_checkable


_BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
_CODE_LEN = 16


@runtime_checkable
class BootstrapCodeStore(Protocol):
    def mint(self) -> str: ...
    def consume(self, code: str) -> bool: ...
    def is_consumed(self) -> bool: ...


class InMemoryBootstrapCodeStore:
    """Process-local mint store. Reset by restarting the web container."""

    def __init__(self) -> None:
        self._minted: str | None = None
        self._consumed: bool = False

    def mint(self) -> str:
        if self._consumed:
            raise RuntimeError("bootstrap code already consumed")
        if self._minted is not None:
            raise RuntimeError("bootstrap code already minted")
        self._minted = "".join(
            secrets.choice(_BASE32) for _ in range(_CODE_LEN)
        )
        return self._minted

    def consume(self, code: str) -> bool:
        if self._consumed or self._minted is None:
            return False
        if not secrets.compare_digest(code, self._minted):
            return False
        self._consumed = True
        self._minted = None
        return True

    def is_consumed(self) -> bool:
        return self._consumed


_store: BootstrapCodeStore = InMemoryBootstrapCodeStore()


def get_bootstrap_code_store() -> BootstrapCodeStore:
    return _store


def set_bootstrap_code_store(store: BootstrapCodeStore) -> None:
    global _store
    _store = store
