---
name: pr-template
description: Apply the org's standard PR description template (test plan, rollout, risk).
---

# pr-template

Use this skill to write the PR description body. Every PR landing in the
org's monorepo follows the same three-section structure so reviewers can
scan a list of PRs and pattern-match the risk profile without opening each
one.

## Sections

### Summary

Two sentences. What changed and why. No bullet list — paragraphs only. The
reviewer should know the *intent* before reading any code.

### Test plan

Bulleted markdown checklist. Each item is a verifiable thing the reviewer
(or CI) can confirm. Use `[x]` for items already verified locally; `[ ]`
for items the reviewer should re-run.

### Rollout & risk

One paragraph. How this gets enabled / disabled in production. Feature flag
name (if any). Blast radius if reverted. SLO surface that should be watched
in the first hour post-deploy.

## Anti-patterns

- Do not include a "Why" section that just restates the title.
- Do not bullet-list the summary.
- Do not omit the rollout section. "no-op" is acceptable but must be stated.
