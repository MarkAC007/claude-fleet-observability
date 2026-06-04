# Contributing

Thanks for the interest. A few quick notes before opening a PR.

## File an issue first

For anything bigger than a typo, please open an issue describing the
behaviour you'd change and the rationale before you cut a branch. It
saves both of us a round-trip if the answer is "this conflicts with
[design choice X]" — better to find out before the implementation.

Security-relevant issues belong in [SECURITY.md](./SECURITY.md), not
in the public issue tracker.

## Branch + PR conventions

- Branch off `main` with a descriptive name (e.g. `fix/sessions-event-count`,
  `feat/team-filter`).
- Conventional-commit message: `fix:`, `feat:`, `chore:`, `docs:` etc.
- One change per PR. If a refactor surfaces a separate bug, ship the
  bug fix in its own PR.
- Reference the issue you're closing with `Closes #N` in the PR body.

## CI must be green

Every PR runs the following gates — all must pass:

- `tests` — pytest unit + integration suite (`.github/workflows/tests.yml`)
- `lint` — `ruff check` + `ruff format --check`
- `build-web` — Docker image builds cleanly
- `security` — bandit, pip-audit, trivy
- `secret-scan` — gitleaks
- `codeql` — Python + JS/TS analysis

Run them locally before pushing — `.venv-dev/bin/pytest tests/` and
`.venv-dev/bin/ruff check .` cover the two that fail most often.

## Local dev

The full stack is a single Docker Compose up:

```sh
cp .env.example .env
docker compose up -d
```

Dashboard at <http://localhost:7780>. The bootstrap admin email +
password live in `.env`.

## Test discipline

- New features land with tests. Don't ship code without a test that
  fails before the change and passes after.
- For UI changes, capture a screenshot in `docs/screenshots/` so a
  reviewer can see the visual impact in the PR.
- Don't mock the database in integration tests — the suite hits a real
  ClickHouse/Postgres via `compose.yaml`.

## Code style

- Python: `ruff format` is authoritative.
- TypeScript: `tsc --noEmit` must pass; no `any` without justification.
- No dead code or commented-out branches in committed diffs.

## What gets reviewed

Reviewers (currently @MarkAC007) focus on:

1. Does it solve the issue as stated?
2. Are tests covering the failure mode the issue described?
3. Any drift from the existing design docs (`docs/DESIGN.md`)?
4. Security regressions in the auth / scope / OTLP-ingest paths.

Drive-by refactors in PRs that aren't about refactoring will be asked
to split out. Keep PRs small.
