---
name: security-review
description: Review the current diff for security regressions before merge.
---

# security-review

Use this skill before merging any PR that touches authentication, authorisation,
session handling, or external request paths. The goal is to catch the kinds of
regressions code review skips because they look "safe."

## When to invoke

- After your tests pass and before you push.
- When opening a PR that adds a new endpoint or modifies an existing one.
- When changing how secrets are read (env vars, vault calls, KMS).

## Checklist

1. Confirm no new endpoint bypasses the existing auth surface. Caddy ForwardAuth
   must apply to every non-`/healthz` route.
2. Search the diff for any new third-party CDN reference, Google Fonts link, or
   external script tag in HTML / JS bundles. These are forbidden by org policy.
3. Confirm no row of personally identifying information is being logged at
   level >= INFO. PII goes to ClickHouse via OTEL with the redaction processors,
   never to stdout/stderr.
4. Confirm no `OTEL_LOG_RAW_API_BODIES` flag is being toggled at runtime — that
   flag is compile-time-gated by org policy.
5. Confirm no docker-engine socket is being bind-mounted into a web service.

If any check fails, fix the diff before requesting review.
