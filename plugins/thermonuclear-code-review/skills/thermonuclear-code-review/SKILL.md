---
name: thermonuclear-code-review
description: Conduct an unusually strict structural maintainability audit of a branch, commit, diff, pull request, or code change. Use for a thermonuclear review, deep code-quality audit, harsh maintainability review, or ambitious structural-simplification review; do not use for an ordinary correctness-only review.
---

# Thermonuclear Code Review

Find the smallest, clearest design that preserves the requested behavior. Look beyond local cleanup for changes to ownership, state, data flow, or module boundaries that remove whole branches, wrappers, modes, or duplicate paths.

This is a review skill. Inspect and report when the user asks for review; do not edit code, post comments, or change external state unless the user also asks for those actions. If implementation is requested, keep behavior stable and verify in proportion to the change.

## Establish the review boundary

1. Resolve the exact comparison: supplied patch, current working changes, commit range, or source branch against its real target. Do not silently review the whole repository.
2. Read repository instructions and the nearest code, tests, and documentation that own the changed behavior.
3. Inspect the implementation before judging its shape. Find existing helpers, abstractions, and neighboring workflows that could absorb the change.
4. Measure material growth: changed files, before/after line counts, new branches or flags, duplicated flows, and newly widened public interfaces.
5. Separate defects in the change from pre-existing debt. Flag old debt only when the change materially worsens it or a small in-scope restructuring removes it.

For a non-trivial change, read [references/review-rubric.md](references/review-rubric.md) before forming conclusions. When graph tools are available, also read [../../references/codebase-memory-review.md](../../references/codebase-memory-review.md) and use its thermonuclear audit effort level.

## Review standard

- Search for a structural simplification before proposing helper extraction. Prefer deleting concepts over redistributing the same complexity.
- Treat scattered feature checks, repeated mode branches, parallel implementations, unclear ownership, and partial-update flows as design problems when a concrete simpler structure exists.
- Require abstractions to reduce the number of concepts a reader must hold. Thin wrappers, generic machinery around one shape, cast-heavy contracts, and optional parameters that hide invariants do not earn their keep.
- Prefer extending the canonical layer over adding a near-duplicate path. Verify the canonical layer first; do not infer duplication from names alone.
- Treat a file crossing roughly 1,000 lines, or growing far beyond local norms, as a strong prompt to inspect decomposition. It is evidence, not an automatic defect; generated files, cohesive tables, and unavoidable protocol definitions can justify size.
- Flag avoidable sequential work and non-atomic updates when they make control flow or failure recovery materially harder. Do not turn this into a micro-optimization exercise.
- Report correctness, safety, security, or data-loss issues discovered during the audit ahead of maintainability findings, even though structural quality is the primary focus.

## Python and uv projects

- Run Python checks through the repository's existing `uv` environment when present. Do not create a competing environment or install packages with ad hoc `pip` commands.
- Follow PEP 8 import placement: imports belong near the top after the module docstring and any `__future__` imports, grouped as standard library, third party, and local imports.
- Treat repeated or nested local imports as a design smell. Allow them for a concrete reason such as an optional dependency, proven import cycle, platform-specific behavior, or measured startup cost.

## Demand evidence

A high-severity finding needs all three:

1. a concrete location and observed design cost;
2. an explanation of how the change makes future work or reasoning harder;
3. a plausible simpler design that preserves required behavior.

Do not block on taste, vocabulary, hypothetical future requirements, or a rewrite that is merely different. Validate important claims against tests, call sites, repository history, or runnable checks when available.

## Output

Lead with findings, ordered by impact. For each finding provide:

- the file and smallest useful location;
- the concrete structural or operational consequence;
- the simpler ownership, state model, or flow you recommend;
- whether it is a blocker, a strong improvement, or a judgment call.

Prefer a few high-conviction findings over a catalog of nits. Group symptoms that share one root cause. Keep naming, formatting, and minor cleanup out of the main findings unless they hide a real contract problem.

After the findings, briefly note what was inspected and any verification limits. If no substantial issue survives the evidence bar, say so directly; do not invent criticism to satisfy the skill's tone.

## Tone

Be direct and serious without being theatrical or rude. Explain why the structure is costly and what would make it simpler. Do not use harshness as a substitute for evidence.

## Origin

Generalized for Codex and Claude Code from Cursor's MIT-licensed [Thermo-Nuclear Code Quality Review](https://github.com/cursor/plugins/tree/main/cursor-team-kit/skills/thermo-nuclear-code-quality-review), reviewed at source commit `fd878692de15a3069c21c8f429eb0b9f2fe178fa`.
