---
name: testing-integration-review
description: Review whether a code change or explicitly scoped repository audit is protected by meaningful tests across installation, packaging, configuration, and integration boundaries. Use for test adequacy or integration reliability review, not to maximize coverage percentages.
---

# Testing and Integration Review

Find consequential behavior that can fail while the current checks pass. Follow one concrete user path across its real boundaries before asking for more tests.

Inspect and report unless implementation is also requested. Local tests must use disposable state or repository fixtures. Review permission does not authorize live emails, purchases, credential changes, deployments or service mutations. Report any verification that needs separate authorization.

## Establish scope

Read [review-boundary](../../references/review-boundary.md) and [graph assistance](../../references/codebase-memory-review.md); perform the graph status check and use task-directed source verification. Apply [Python guidance](../../references/python-uv.md) when relevant. Use [discovery reports](../../references/discovery-report.md) only for an explicitly requested repository audit; otherwise use the diff report below.

## Evidence to seek

- Trace the advertised entry point through installed package contents, import resolution, configuration parsing and the first useful operation. A source-checkout test is not evidence that an installed wheel, executable or plugin works. Check the artifact actually shipped when packaging changes are material.
- Inspect the contract on both sides of a changed boundary: serialized names/types, CLI arguments, file paths, defaults, environment, runtime versions and optional dependencies. Verify supported combinations; do not invent a platform matrix.
- For failures, retries and interrupted writes, identify what was committed and what can safely run again. Prefer fake transports or temporary data for duplicates, partial state and idempotency checks.
- Read the assertions and mock boundaries. A test that replaces the faulty adapter or asserts only that its mock was called can miss the real contract. Explain exactly which incorrect behavior it would still accept.
- Require targeted checks for a concrete failure mode. A small pure change may need only existing unit coverage. A passing suite, high coverage, absent integration tests or a TODO alone is not a finding.

Try to disprove each candidate with existing validation, supported usage, caller guarantees and tests. Reproduce safely when feasible; label source-derived findings and unavailable environments honestly. Recommend the smallest regression check that fails before the fix and passes after it. Do not demand live integration runs when a contract fixture proves the relevant property.

## Report

Lead with findings ordered by consequence. For each, give the smallest location, triggering path, failure the current checks miss, evidence/disproof, and the focused repair/check. Use `blocker` for a demonstrated critical break or unsafe result; `major` for a consequential supported-path failure or well-established blind spot; `follow-up` for bounded non-blocking concerns. Report no findings when none meet the bar.

Finish with the resolved comparison, inspected boundaries and performed checks versus unverified limits, then this JSON for diff reviews:

```json
{"review": "testing-integration-review",
 "comparison": {"method": "pr-base|merge-base|explicit-range|working-tree", "range": "<base>..<head> or a description"},
 "graph": "current|not-used|stale|unavailable",
 "findings": [{"file": "relative/path", "line": 42, "severity": "blocker|major|follow-up", "summary": "<=120 characters"}]}
```

Use null for a file-level line, and an empty array for a clean change. Discovery uses its separately tagged schema instead.
