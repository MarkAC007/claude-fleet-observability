---
name: commit-helper
description: Suggest conventional-commit-style commit messages from the staged diff.
---

# commit-helper

Optional skill that proposes a Conventional-Commits-style message from your
staged diff. Opt in via the dashboard's Skill Catalog if you'd like it.

## Output shape

```
<type>[(<scope>)]: <description>

[body]

[footer(s)]
```

`<type>` is one of: `feat`, `fix`, `chore`, `refactor`, `test`, `docs`,
`perf`, `build`, `ci`.

`<scope>` is the affected component (e.g., `auth`, `dashboard`, `collector`).

The body explains *why*, not what. The diff already shows what.

## Footers (when applicable)

- `Refs:` followed by a ticket id or PR number.
- `BREAKING CHANGE:` followed by a description, when the change is not
  backward-compatible.
