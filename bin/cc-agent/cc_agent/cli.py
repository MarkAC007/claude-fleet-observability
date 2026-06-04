"""cc-agent CLI — argparse with subcommands.

Subcommands:
- connect    one-time OTC claim → write bearer to disk and exit.
- run        single reconcile cycle and exit.
- daemon     loop: poll-reconcile every --interval seconds.
- update     check + apply latest signed release (cosign-verified).
- backfill   ingest ~/.claude/projects/*/*.jsonl to OTLP.

The CLI is the only public surface; every subcommand is a separate module to
keep the daemon's hot path importing only what it needs.
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional

from cc_agent import __version__


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cc-agent",
        description="claude-fleet-observability cc-agent daemon.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--check-self",
        action="store_true",
        help="Bootstrap self-check used by `update` — exit 0 if the binary boots cleanly.",
    )

    sub = parser.add_subparsers(dest="cmd")

    # connect
    p_connect = sub.add_parser(
        "connect", help="Claim an OTC and write the bearer to disk."
    )
    p_connect.add_argument("--api-url", required=True)
    p_connect.add_argument("--code", required=True)
    p_connect.add_argument(
        "--name", default=None, help="Optional machine name (display only)."
    )

    # run
    p_run = sub.add_parser("run", help="Run one reconcile cycle and exit.")
    p_run.add_argument("--api-url", default=None)
    p_run.add_argument("--skills-dir", default=None)

    # daemon
    p_daemon = sub.add_parser(
        "daemon", help="Run the reconcile loop forever (default)."
    )
    p_daemon.add_argument("--api-url", default=None)
    p_daemon.add_argument("--skills-dir", default=None)
    p_daemon.add_argument("--interval", type=float, default=300.0)

    # update
    p_update = sub.add_parser("update", help="Apply the latest signed release.")
    p_update.add_argument("--api-url", default=None)
    p_update.add_argument("--dry-run", action="store_true")

    # backfill
    p_backfill = sub.add_parser(
        "backfill", help="Ship local Claude Code JSONL to OTLP."
    )
    p_backfill.add_argument("--otlp-url", default="http://localhost:4318/v1/logs")
    p_backfill.add_argument("--otlp-token", default=None)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    ns = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if ns.check_self:
        return 0
    if ns.cmd is None:
        parser.print_help()
        return 2

    if ns.cmd == "connect":
        from cc_agent.connect import run as run_connect

        return run_connect(api_url=ns.api_url, code=ns.code, machine_name=ns.name)
    if ns.cmd == "run":
        from cc_agent.run import run as run_once

        return run_once(api_url=ns.api_url, skills_dir=ns.skills_dir)
    if ns.cmd == "daemon":
        from cc_agent.daemon import run as run_daemon

        return run_daemon(
            api_url=ns.api_url,
            skills_dir=ns.skills_dir,
            interval=ns.interval,
        )
    if ns.cmd == "update":
        from cc_agent.update import run as run_update

        return run_update(api_url=ns.api_url, dry_run=ns.dry_run)
    if ns.cmd == "backfill":
        from cc_agent.backfill import run as run_backfill

        return run_backfill(otlp_url=ns.otlp_url, otlp_token=ns.otlp_token)

    parser.print_help()
    return 2
