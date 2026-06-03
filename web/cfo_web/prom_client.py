"""Prometheus read-client wrapper.

Two impls:
  - `InMemoryPromClient` — canned responses, used by panel unit tests.
  - `HttpPromClient` — thin httpx wrapper over Prometheus' HTTP API
    (`/api/v1/query_range`). Used in production.

Protocol surface: `query_range(promql, start, end, step)` → a list of
`{"metric": {...labels}, "values": [(ts, value), ...]}`.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Protocol


class PromClient(Protocol):
    def query_range(
        self,
        promql: str,
        *,
        start: datetime,
        end: datetime,
        step: int,
    ) -> list[dict]:
        ...


class InMemoryPromClient:
    def __init__(
        self,
        *,
        seed: list[dict] | None = None,
        responses: list[tuple[Any, list[dict]]] | None = None,
    ) -> None:
        self.seed = list(seed or [])
        self.responses = list(responses or [])
        self.queries: list[tuple[str, datetime, datetime, int]] = []

    def query_range(
        self,
        promql: str,
        *,
        start: datetime,
        end: datetime,
        step: int,
    ) -> list[dict]:
        self.queries.append((promql, start, end, step))
        for pred, rows in self.responses:
            if callable(pred):
                if pred(promql):
                    return list(rows)
            elif isinstance(pred, str):
                if pred in promql:
                    return list(rows)
        return list(self.seed)

    def instant(self, promql: str) -> list[dict]:
        for pred, rows in self.responses:
            if callable(pred):
                if pred(promql):
                    return list(rows)
            elif isinstance(pred, str):
                if pred in promql:
                    return list(rows)
        return list(self.seed)

    def label_values(self, label: str) -> list[str]:
        for pred, rows in self.responses:
            if callable(pred):
                if pred(f"label:{label}"):
                    return [str(r) for r in rows]
            elif isinstance(pred, str):
                if pred == f"label:{label}":
                    return [str(r) for r in rows]
        return []


class HttpPromClient:
    def __init__(self, *, base_url: str | None = None) -> None:
        self.base_url = base_url or os.environ.get(
            "CFO_PROM_URL", "http://prometheus:9090"
        )

    def query_range(
        self,
        promql: str,
        *,
        start: datetime,
        end: datetime,
        step: int,
    ) -> list[dict]:
        import httpx

        params = {
            "query": promql,
            "start": str(start.timestamp()),
            "end": str(end.timestamp()),
            "step": str(step),
        }
        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"{self.base_url}/api/v1/query_range", params=params)
            r.raise_for_status()
            payload = r.json()
            if payload.get("status") != "success":
                return []
            return list(payload["data"].get("result", []))

    def instant(self, promql: str) -> list[dict]:
        """Single-point evaluation — wraps Prometheus /api/v1/query.
        Returns each series as {metric: {labels}, value: [ts, str_value]}.
        Used by the admin metrics explorer; not on the panel hot path."""
        import httpx

        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"{self.base_url}/api/v1/query", params={"query": promql})
            r.raise_for_status()
            payload = r.json()
            if payload.get("status") != "success":
                return []
            return list(payload["data"].get("result", []))

    def label_values(self, label: str) -> list[str]:
        """List all observed values for a Prometheus label. Used by the
        host-filter dropdown (label='host_name')."""
        import httpx

        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"{self.base_url}/api/v1/label/{label}/values")
            r.raise_for_status()
            payload = r.json()
            if payload.get("status") != "success":
                return []
            return list(payload.get("data") or [])
