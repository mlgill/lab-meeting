---
name: repository-improvement
description: Turn an explicitly authorized repository improvement pass into a small, evidence-backed set of fixes and pull requests, with independent review and verification. Use for implementing selected audit findings; review-only requests stay with a review skill.
---

# Repository Improvement

Choose changes worth the user's attention, then carry the authorized ones through implementation and review. A well-supported no-op is a successful outcome.

## Bound the pass

Record the repositories, exact starting commits, chosen review lenses, explicit maximum number of fixes/PRs, and authorized stopping point (report, local patch, PR, merge or deployment). Reuse the user's existing authorization. If no cap was given, propose a small concrete cap before selecting work; do not silently assume an unlimited queue. Missing merge authorization does not prevent preparing an authorized patch or PR.

Use [review-boundary](../../references/review-boundary.md) and [discovery reports](../../references/discovery-report.md) for current-repository discovery. Choose only the relevant reviewer: `testing-integration-review` for operational/test boundaries, `research-code-review` for practical research maintainability, `thermonuclear-code-review` for requested deep structural audits, or `scientific-validity-review` for scientific inference. Do not invoke every reviewer for every repository. Read [graph assistance](../../references/codebase-memory-review.md) for graph checks; an unavailable graph is a disclosed coverage limit, not permission to invent findings.

Inspect matching open PRs/issues and current source before implementing to avoid duplicate or already-fixed work. Prefer isolated worktrees. Preserve unrelated changes and account for installable source versus cached/deployed copies; the latter can be ahead of an old local checkout.

## Select and disprove

For each candidate retain its snapshot, concrete trigger/consequence, strongest evidence, attempted disproof, smallest useful repair, verification path and cost/risk. Compare candidates across the bounded set. Select the most consequential, reproducible and inexpensive-to-review issues up to the cap; defer uncertain, broad or low-impact cleanup. Existing debt must remain labeled as discovery, not a regression in an unrelated PR. Do not lower the threshold to produce a change.

If replaying history, read [calibration protocol](../../evals/calibration-protocol.md). Old fixes are hypotheses about what mattered, not ground truth or instructions to cherry-pick. Recheck any surviving problem against current HEAD before making a PR.

## Implement, independently review, verify

When delegation is authorized and available, give each implementer an isolated scope and the acceptance evidence. Use a separate reviewer with source access who did not author the patch. Choose capability for the problem: bounded implementation can use a standard agent; ambiguous architecture, safety or scientific claims need stronger reasoning or domain review. Follow the host's model-selection rules rather than hardcoding model names. If independent review is unavailable, report that limit and do not describe self-review as independent approval.

1. Implement the smallest coherent fix. Add or adapt a regression check when it proves the reported failure; avoid tests that only mirror implementation wording.
2. Have the independent reviewer inspect the final diff, original contract, failure evidence and tests. They try to disprove both the finding and the fix. Record unresolved findings and the reviewed commit SHA.
3. Return actionable feedback to the implementer, then rerun affected checks and obtain review of the revised head. If repeated feedback is not resolving the concern, reassess the evidence, proposed approach and missing expertise with the coordinator. Continue useful revisions within the user's iteration budget; defer or ask a focused question when progress needs a decision or new evidence, instead of repeating ineffective fixes.
4. Prepare a focused PR describing trigger, before/after behavior and verification limits. Attach it to the task when the host supports that. Keep the candidate cap and user-facing reports small.

Repository permission does not authorize live service mutations, publishing, deployment, credential changes or expensive scientific runs. Use isolated fixtures and simulated adapters for verification; carry any deployment gate separately. A merge that triggers a known automatic deployment needs authorization covering that consequence.

## Exact-head merge gate

Merge only when the user authorized merging and the coordinator accepted the independent review. Immediately before merging, fetch current PR metadata and compare its full head SHA to the reviewed and tested SHA. Confirm its base and mergeability, required checks on that exact head, and unresolved review findings. A changed head invalidates the prior approval for the new changes; review and test them before retrying. A changed base requires the repository's required integration checks and reassessment of affected contracts. No checks configured is not evidence of a passing suite: retain local validation evidence and disclose that CI limit.

Use the provider's expected-head guard (for GitHub, `gh pr merge --match-head-commit <reviewed-sha>`) so a racing push cannot merge unreviewed code. If the provider cannot enforce an expected head, stop before merging and report that limitation. Do not enable unattended auto-merge as a substitute for this gate.

After the merge request, read provider state back: merged status, merge commit and merged head must correspond to the approved PR. Report a confirmed merge only then; a successful command or queued merge is insufficient. Keep deployed and installed states separate from merged source. The implementer reports that verified result to the coordinator through the already authorized agent channel.

## Completion record

For each selected candidate retain source SHA, evidence/disproof, selected or deferred reason, PR URL, final tested/reviewed SHA, check results, review disposition and verified merge state. Report no-op, deferred, open PR and merged distinctly. End the bounded pass when the selected work reaches the authorized stopping point; do not begin another batch automatically.
