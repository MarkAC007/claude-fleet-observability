# Contributing to claude-fleet-observability

This repo was built end-to-end by a personal autonomous harness called
**rig** (Plan → Do → Check → Act over Claude Code workers, with structural
"anti-cheating" tests gating every milestone). That same loop is the
recommended contribution shape — small, structurally verified diffs with a
test-first habit.

## Quickstart for contributors

```bash
git clone git@github.com:MarkAC007/claude-fleet-observability.git
cd claude-fleet-observability
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -r web/requirements.txt   # only needed for live web-side work
pytest -q
ruff check .
ruff format --check .
```

The full integration stack runs through Docker Compose — see
[`docs/ADMIN.md`](./ADMIN.md) for how to bring it up. You do **not** need
the stack up to run the test suite; tests speak to service containers in
CI and to fixtures locally.

## How to file work

1. **Open an issue first** for anything larger than a one-line fix. The
   issue is where scope gets pinned down; the PR is where it gets
   executed.
2. **Branch naming.** Feature work: `feat/<short-slug>`. Bugfix:
   `fix/<short-slug>`. Docs-only: `docs/<short-slug>`. Harness-generated
   branches use the `rig/<slug>` namespace.
3. **One PR, one concern.** Unrelated refactors live in their own PRs.

## The PDCA pattern (Plan → Do → Check → Act)

Every change goes through four phases:

* **Plan.** Write the test (or the design note) before the implementation.
  A new feature is described in [`DESIGN.md`](../DESIGN.md) or a tracked
  issue with concrete success criteria.
* **Do.** Implement, keep the diff narrow, run `ruff format` and
  `pytest -q` locally.
* **Check.** Open the PR with the test plan filled in. CI runs the
  workflows under `.github/workflows/`. The structural anti-cheating tests
  (`tests/test_documentation_open_source_antis.py`,
  `tests/test_workflows_valid.py`, the per-milestone anti aggregators) are
  the gate that catches the regressions humans miss in review.
* **Act.** Address review feedback. Merge happens after at least one
  approving review and a green CI run.

## Structural tests ("anti-cheating")

Most milestones land an anti-cheating aggregator file:
`tests/test_<milestone>_antis.py`. Each function checks one invariant —
file existence, content shape, YAML structure, a forbidden import, an
ordering constraint, etc. — and fires in under a second. They are not a
substitute for behavioural tests; they are the load-bearing layer that
makes review tractable.

If you add a new structural rule a future maintainer should not violate,
add it here.

## Coding conventions

* Python target is 3.12+. Use modern syntax (`type | None`, PEP 695
  generics where applicable, `match` over chained `if`).
* Formatting and lint are enforced by `ruff` (`ruff format .` is
  authoritative).
* No new runtime dependency on `web/requirements.txt` from a docs-only or
  config-only PR. The anti aggregator pins byte-equality from `main`.
* Workflow YAMLs pin `actions/*@vN` and declare a top-level minimum
  `permissions:` block (`contents: read`) plus a `concurrency` block.
  `tests/test_workflows_valid.py` enforces this.

## Reporting defects

If a defect could expose data or compromise an installation, please follow
[`SECURITY.md`](../SECURITY.md) and report privately. Anything else goes
in a public issue using the bug-report template.
