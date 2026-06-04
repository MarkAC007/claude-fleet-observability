"""cc-agent daemon — long-running polled reconcile loop.

Default interval 300s. Each cycle is wrapped in try/except; a single bad
cycle does NOT exit. Persistent 401 (three consecutive cycles) exits 4 with
a `revoked` message — the admin will see it in the dashboard's
`/admin/agents` page where the row's revoked_at column is populated.

Cycle errors are logged to `~/.config/cc-agent/cc-agent.log` (rotated at
10 MB ×3 via stdlib RotatingFileHandler).
"""

from __future__ import annotations

import logging
import logging.handlers
import time
from typing import Optional

from cc_agent import reconcile
from cc_agent.config import log_path
from cc_agent.run import _load_ctx


_LOG_BYTES = 10 * 1024 * 1024
_LOG_BACKUPS = 3
_MAX_401_STREAK = 3


def _make_logger() -> logging.Logger:
    log = logging.getLogger("cc_agent.daemon")
    # Replace any pre-existing file handler — the daemon is one-per-process
    # but the log path may change across runs (config_dir() reads env vars
    # at call time, which is the right behaviour for `cc-agent connect`
    # under a different XDG_CONFIG_HOME).
    for h in list(log.handlers):
        log.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass
    log.setLevel(logging.INFO)
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        path,
        maxBytes=_LOG_BYTES,
        backupCount=_LOG_BACKUPS,
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s"),
    )
    log.addHandler(handler)
    return log


def run(*, api_url: Optional[str], skills_dir: Optional[str], interval: float) -> int:
    log = _make_logger()
    consecutive_401 = 0
    try:
        ctx = _load_ctx(api_url, skills_dir)
    except FileNotFoundError as exc:
        log.error("daemon abort — %s", exc)
        return 4

    log.info("daemon started api_url=%s interval=%.1f", ctx.api_url, interval)
    while True:
        try:
            result = reconcile.run_once(ctx)
            consecutive_401 = 0
            for line in result.log:
                log.info(line)
            log.info(
                "reconciled changes=%d removed=%d",
                result.changes_count,
                len(result.removed),
            )
        except reconcile.ReconcileUnauthorised:
            consecutive_401 += 1
            log.warning(
                "401 from manifest endpoint (streak=%d/%d)",
                consecutive_401,
                _MAX_401_STREAK,
            )
            if consecutive_401 >= _MAX_401_STREAK:
                log.error("daemon exiting — bearer revoked or invalid")
                return 4
        except SystemExit as exc:
            return int(exc.code or 0)
        except Exception as exc:  # noqa: BLE001 — cycle-level guard
            log.warning("transient cycle error: %s", exc)
            consecutive_401 = 0

        time.sleep(interval)
