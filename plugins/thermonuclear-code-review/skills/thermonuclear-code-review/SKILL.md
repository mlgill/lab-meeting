---
name: thermonuclear-code-review
description: Conduct an unusually strict structural maintainability audit of a branch, commit, diff, pull request, code change, or explicitly scoped repository. Use for a thermonuclear review, deep code-quality audit, harsh maintainability review, or ambitious structural-simplification review; do not use for an ordinary correctness-only review.
disable-model-invocation: true
---

# Thermonuclear Code Review

Find the smallest, clearest design that preserves the requested behavior. Look beyond local cleanup for changes to ownership, state, data flow, or module boundaries that remove whole branches, wrappers, modes, or duplicate paths.

This is a review skill. Inspect and report when the user asks for review; do not edit code, post comments, or change external state unless the user also asks for those actions. If implementation is requested, keep behavior stable and verify in proportion to the change.

When acting as the required independent repair reviewer, assess every original
source acceptance criterion and any blocker/alternatives alongside the patch using
the [shared acceptance contract](../../references/review-cycle.md#issue-acceptance-contract-v1).
Approval of a bounded patch alone cannot establish whole-issue completion.

## Establish the review boundary

Read [../../references/review-boundary.md](../../references/review-boundary.md) before forming conclusions, and apply the thermonuclear audit effort level named there. When the change touches Python, apply [../../references/python-uv.md](../../references/python-uv.md).

For a non-trivial change, read [references/review-rubric.md](references/review-rubric.md) before forming conclusions. Also read [../../references/codebase-memory-review.md](../../references/codebase-memory-review.md) and run its start-of-review graph check in every review, even when the session lists the graph server as `pending`; use its thermonuclear audit effort level.

## Review standard

- Search for a structural simplification before proposing helper extraction. Prefer deleting concepts over redistributing the same complexity.
- Treat scattered feature checks, repeated mode branches, parallel implementations, unclear ownership, and partial-update flows as design problems when a concrete simpler structure exists.
- Require abstractions to reduce the number of concepts a reader must hold. Thin wrappers, generic machinery around one shape, cast-heavy contracts, and optional parameters that hide invariants do not earn their keep.
- Prefer extending the canonical layer over adding a near-duplicate path. Verify the canonical layer first; do not infer duplication from names alone.
- Inspect configuration and policy ownership across code, entrypoints and documentation. Look for coordinated edits or divergent copies that could be replaced by a small, coherent set of authoritative sources; apply the rubric's configuration criteria rather than treating fewer files as an end in itself.
- Treat a file crossing roughly 1,000 lines, or growing far beyond local norms, as a strong prompt to inspect decomposition. It is evidence, not an automatic defect; generated files, cohesive tables, and unavoidable protocol definitions can justify size.
- Flag avoidable sequential work and non-atomic updates when they make control flow or failure recovery materially harder. Do not turn this into a micro-optimization exercise.
- Report correctness, safety, security, or data-loss issues discovered during the audit ahead of maintainability findings, even though structural quality is the primary focus.

## Demand evidence

A high-severity finding needs all three:

1. a concrete location and observed design cost;
2. an explanation of how the change makes future work or reasoning harder;
3. a plausible simpler design that preserves required behavior.

Do not block on taste, vocabulary, hypothetical future requirements, or a rewrite that is merely different. Validate important claims against tests, call sites, repository history, or runnable checks when available.

## Output

For explicitly requested whole-repository discovery, use the separately tagged [discovery report](../../references/discovery-report.md) and the severity vocabulary below. The existing JSON shape below is unchanged and applies only to diff reviews.

Lead with findings, ordered by impact. For each finding provide:

- the file and smallest useful location;
- the concrete structural or operational consequence;
- the simpler ownership, state model, or flow you recommend;
- whether it is a blocker, a strong improvement, or a judgment call.

Prefer a few high-conviction findings over a catalog of nits. Group symptoms that share one root cause. Keep naming, formatting, and minor cleanup out of the main findings unless they hide a real contract problem.

After the findings, briefly note the resolved comparison method and range, what was inspected, and any verification limits. If no substantial issue survives the evidence bar, say so directly; do not invent criticism to satisfy the skill's tone.

After the prose, emit a fenced `json` block with exactly this shape. The block is for tooling and graders; the prose is for the reader.

```json
{"review": "thermonuclear-code-review",
 "comparison": {"method": "pr-base|merge-base|explicit-range|working-tree", "range": "<base>..<head> or a description"},
 "graph": "current|not-used|stale|unavailable",
 "findings": [{"file": "relative/path.py", "line": 42, "severity": "blocker|strong-improvement|judgment-call", "summary": "<=120 characters"}]}
```

Set `line` to `null` for a file-level finding. Set `graph` to the graph state defined in [../../references/codebase-memory-review.md](../../references/codebase-memory-review.md): `current`, `not-used` (current but needed only for the status check), `stale`, or `unavailable`. An empty `findings` array is the expected output for a clean change.

## Tone

Be direct and serious without being theatrical or rude. Explain why the structure is costly and what would make it simpler. Do not use harshness as a substitute for evidence.

## Origin

Generalized for Codex and Claude Code from Cursor's MIT-licensed [Thermo-Nuclear Code Quality Review](https://github.com/cursor/plugins/tree/main/cursor-team-kit/skills/thermo-nuclear-code-quality-review), reviewed at source commit `fd878692de15a3069c21c8f429eb0b9f2fe178fa`.
