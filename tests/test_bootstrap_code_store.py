"""Step 4 — InMemoryBootstrapCodeStore unit tests.

The store is a process-local Protocol-plus-InMemory shape (mirrors
M2/M5/M7/M8/M9.1 stores). No Pg backend: the mint MUST stay process-local so
a web container restart issues a fresh code on the next /init call.
"""

from __future__ import annotations

import re

import pytest

from cfo_web.bootstrap_code_store import (
    BootstrapCodeStore,
    InMemoryBootstrapCodeStore,
    get_bootstrap_code_store,
    set_bootstrap_code_store,
)


CODE_RE = re.compile(r"^[A-Z2-7]{16}$")


def test_mint_returns_16_char_base32() -> None:
    s = InMemoryBootstrapCodeStore()
    code = s.mint()
    assert CODE_RE.match(code), f"mint returned non-base32 code {code!r}"


def test_mint_refuses_second_mint_before_consume() -> None:
    s = InMemoryBootstrapCodeStore()
    s.mint()
    with pytest.raises(RuntimeError, match="already minted"):
        s.mint()


def test_consume_true_on_match_false_on_mismatch() -> None:
    s = InMemoryBootstrapCodeStore()
    code = s.mint()
    assert s.consume("WRONG" + code[5:]) is False
    assert s.is_consumed() is False
    assert s.consume(code) is True
    assert s.is_consumed() is True


def test_consume_idempotent_after_consume() -> None:
    s = InMemoryBootstrapCodeStore()
    code = s.mint()
    assert s.consume(code) is True
    # Second consume of the same code refuses — one-shot semantics.
    assert s.consume(code) is False
    assert s.is_consumed() is True


def test_mint_refused_after_consume() -> None:
    s = InMemoryBootstrapCodeStore()
    code = s.mint()
    s.consume(code)
    with pytest.raises(RuntimeError, match="already consumed"):
        s.mint()


def test_set_and_get_singleton_round_trip() -> None:
    fresh = InMemoryBootstrapCodeStore()
    set_bootstrap_code_store(fresh)
    assert get_bootstrap_code_store() is fresh


def test_protocol_is_a_protocol() -> None:
    # Cheap structural sanity — the store passes isinstance checks against
    # the Protocol when InMemory impl is wired through set_/get_.
    s = InMemoryBootstrapCodeStore()
    assert isinstance(s, BootstrapCodeStore)
