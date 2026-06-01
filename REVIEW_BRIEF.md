# Review brief — for an independent agent

You are reviewing a design-stage repo. **No code has been written yet.** Your job is to read [`DESIGN.md`](./DESIGN.md) end-to-end, cross-reference its claims against [`REFERENCES.md`](./REFERENCES.md), and produce a written critique that the design author can act on before implementation begins.

The author is biased — they've been deep in this for half a session and have already shipped a single-user precursor. You are the second opinion.

---

## What to read, in this order

1. [`README.md`](./README.md) — 1 minute. Context only.
2. [`DESIGN.md`](./DESIGN.md) — the comprehensive design. Allow ~20 minutes. Read every section. Don't skim §13 (Milestones), §14 (Out of scope), §15 (Open decisions), or §16 (Risks) — those are the most actionable bits.
3. [`REFERENCES.md`](./REFERENCES.md) — the cited sources. Spot-check whenever DESIGN.md asserts something specific (a path, an env var, an event name).

The Anthropic docs themselves are public; if you have internet access, fetch them directly:

- https://code.claude.com/docs/en/monitoring-usage
- https://code.claude.com/docs/en/settings
- https://github.com/anthropics/claude-code-monitoring-guide

---

## What to evaluate, in priority order

### Tier 1 — must-flag findings

These are the failure modes that would derail the project. Look hard for them.

1. **Factual errors against Anthropic's docs.** Has the author misquoted an env var, mistyped a managed-settings path, or invented an event name? Quote the source vs. the design's claim.
2. **Architectural decisions that contradict Anthropic's stated patterns.** Does the design fight the platform? Specifically: is the "catch-all + filter on resource attributes" model consistent with what Anthropic prescribes for multi-team orgs? (See REFERENCES §1 → "Multi-team org support".)
3. **Single points of failure that aren't called out as risks** in §16.
4. **Privacy / security defaults that diverge from Anthropic's defaults.** The design claims to align with Anthropic's defaults (prompt text off, tool args off, etc.). Verify.
5. **Roles / authz model that lets a non-admin see another user's data.** The design says "WHERE user_email = ctx.email" as the single authz gate. Is there a hole?

### Tier 2 — should-flag findings

6. **Milestone ordering.** §13 lists 10 milestones; does the dependency order in §13's "Critical path" hold? Is anything missing? Anything mis-sized? (M5 Skills governance is 4 days — does that feel right?)
7. **The open decisions in §15.** For each, do you have a strong opinion that the design's stated default is wrong? Argue with the design.
8. **Scope of v1 (§14).** Anything deliberately deferred that the reviewer thinks is actually critical-path? Anything included that should be deferred?
9. **`cc-agent` necessity.** The design treats `cc-agent` as optional and primarily a backfill mechanism. Does that hold up when you actually trace through the user flows (especially skill reconciliation in §7)? Or is the agent secretly load-bearing?
10. **Cost / token volume assumptions.** §16 says "10 events/user/min, ClickHouse handles 10⁶/s." Sanity-check that math against a 500-user org.

### Tier 3 — nice-to-flag findings

11. **Naming.** The repo is called `claude-cowork-observability`. Does the name match the design (which observes more than Cowork)? Suggest alternatives if you have a better one.
12. **Doc structure.** Anything in DESIGN.md that should be split out? Anything in the other docs that should be promoted into DESIGN?
13. **Diagrams.** §3's mermaid diagram is the load-bearing visual. Is it clear? Anything missing?
14. **Wording.** Anything passive, hedged, or unclear that would confuse an implementer?

---

## What NOT to do

- **Don't rewrite the design.** Critique what's there; suggest changes; don't replace.
- **Don't expand scope.** The design is deliberately scoped to one org, no multi-tenancy, no SaaS. Don't argue for adding tenants back.
- **Don't push for SAML / LDAP / on-prem-only patterns.** Those are explicitly out of v1 (§14). If you think v1 is wrong about that, flag it once and move on — don't relitigate.
- **Don't pad the review.** If a section has nothing wrong, say "§7 looks correct, no findings." Don't manufacture criticism.

---

## Output format

Produce a single markdown document. Suggested structure:

```markdown
# Review of claude-cowork-observability/DESIGN.md

## Verdict
[One paragraph: would you greenlight this for build? What's the headline concern, if any?]

## Tier 1 — must-fix findings
- [DESIGN §N.M] Finding text. **Evidence:** quote from REFERENCES or external doc. **Suggested action:** …
- …

## Tier 2 — should-fix findings
- …

## Tier 3 — nice-to-fix findings
- …

## Open decisions: my read
- §15 #1 (Scale target): [agree / disagree + reasoning]
- §15 #2 (Identity provider): …
- … (cover every open decision in §15)

## Things the design got right
[Brief; don't pad. But call out anything that's worth preserving against future scope creep.]
```

---

## Time budget

Aim for **30–45 minutes total**. If you find yourself going deeper than that, you're rewriting the design — stop and submit what you have.

---

## A note on tone

The author wants a real critique, not a sycophantic one. Disagree where you disagree. Be specific. Quote the design and quote the sources. Don't say "consider X" — say "X is wrong because Y; do Z instead."

If the design is fundamentally sound and only needs minor tweaks, say so. False findings burn the author's time.
