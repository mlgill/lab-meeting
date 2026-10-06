---
name: research-code-review
description: Review research, experiment, analysis, notebook-support, data-pipeline, or scientific code for serious maintainability risks without imposing production-grade architecture. Use for a pragmatic research-code quality review; do not use when the user asks for the stricter thermonuclear structural audit.
---

# Research Code Review

Protect research speed, reproducibility, and future modification without demanding production polish. Find debt that is already costly or likely to spread: duplicated behavior, tangled control flow, unclear ownership, fragile failure handling, and designs that make results hard to trust.

This is a review skill. Inspect and report when the user asks for review; do not edit code, post comments, or change external state unless the user also asks. Building a local code graph cache is allowed when needed and must not modify the repository.

## Establish the review boundary

1. Resolve the exact patch, commit range, branch comparison, pull request, or files requested. Do not silently audit the whole repository.
2. Read repository instructions and the closest source, tests, examples, and research-facing documentation that own the changed behavior.
3. Inspect nearby implementations before proposing a helper or abstraction. Distinguish new debt from old code the change did not worsen.
4. Identify the research workflow: inputs, outputs, expensive steps, partial artifacts, and what a failed run looks like.

For a non-trivial review, read [references/review-rubric.md](references/review-rubric.md). When graph tools are available, also read [../../references/codebase-memory-review.md](../../references/codebase-memory-review.md) and use its research-review effort level.

## Review standard

- Put correctness, data loss, misleading outputs, reproducibility, and unsafe partial results first.
- Flag repeated or near-duplicate functions and parallel pipelines when one maintained path could serve the same contract.
- Flag spaghetti code when nested branching, shared mutable state, hidden stage ordering, or unclear ownership makes the workflow hard to follow or change safely.
- Treat piles of exception handling as serious. Scrutinize nested `try`/`except`, exception handling inside loops, repeated broad catches, swallowed failures, fallback chains, and unbounded retries. One clear boundary around unreliable I/O is normal; exception-driven control flow is not.
- Flag very large mixed-purpose functions or files when a responsibility boundary would materially clarify experimentation, testing, or failure recovery. Do not enforce arbitrary line limits.
- Prefer a direct, readable pipeline over machinery built for hypothetical reuse. An abstraction must reduce duplication or clarify a real boundary.
- Accept bounded exploratory shortcuts when they are local, obvious, and cheap to replace. Do not excuse shortcuts that silently become shared infrastructure or affect scientific results.

## Python and uv projects

- Run Python checks through the repository's existing `uv` environment when present. Do not create a competing environment or install packages with ad hoc `pip` commands.
- Follow PEP 8 import placement: imports belong near the top after the module docstring and any `__future__` imports, grouped as standard library, third party, and local imports.
- Flag repeated or deeply nested local imports. Allow a local import for a concrete reason such as an optional dependency, proven import cycle, platform-specific behavior, or measured startup cost.

## Demand evidence

A major finding needs a concrete location, an observed cost or failure mode, and a simpler in-scope direction. Do not report stylistic preferences, speculative scaling concerns, or rewrites whose cost exceeds the research problem.

Try to disprove each finding against call sites, tests, actual data flow, and repository history when available. A graph similarity result, file size, complexity score, or exception count is a prompt to inspect code, not a finding by itself.

## Output

Lead with a short human summary, then findings ordered by impact. For each finding provide the smallest useful location, the concrete cost, the simpler fix, and whether it is a blocker, major concern, or follow-up.

Prefer a few high-conviction findings over a cleanup list. Group symptoms that share one cause. If no serious issue survives the evidence bar, say so directly.
