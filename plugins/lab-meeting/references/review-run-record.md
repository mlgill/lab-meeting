# Compact review run record

Use one Markdown record for a combined review or improvement pass. A direct review-only response can remain its record. Store output in the task's artifact location; this is evidence, not another configuration source. Link existing persona reports rather than copying their complete prose or changing their report schemas.

For a scripted [review cycle](../skills/repository-review-cycle/SKILL.md), the launcher receipt owns configuration, snapshot, selection and delivery bookkeeping. Link that receipt and persona reports from any human summary instead of maintaining a second copy of those fields. The Markdown reports still contain the source evidence and judgment that a mechanical receipt cannot establish.

Record only what the run uses:

- **Run:** repository and starting SHA/dirty-patch identity, scope and exclusions, requested personas, delivery authority, resolved settings/overrides and source configuration path when used. Keep the helper's JSON preview as an artifact or link; no credentials.
- **Findings:** one local ID per underlying issue, originating persona/report, corroborating or challenging evidence from other personas, trigger/consequence, disproof and verification limits. Preserve distinct contributions when several personas find the same cause; agreement does not increase severity by itself.
- **Selection:** selected, covered by an existing PR, deferred or rejected, with a brief reason. Link matching PRs and inspected heads. Record any missing persona report or inaccessible provider as a coverage limit. State new-finding and distinct-PR allowance usage, selected existing-backlog/new-finding counts, new filing count and any explicit total-work bound (otherwise none). Retain verified repository startup issue numbers for exempt candidates; reporting a covered issue without changing its PR consumes no implementation allowance.
- **Delivery:** issue IDs grouped into each coherent patch/PR, its one owner, contributors, checks with tested revisions, required independent review with reviewed revision/disposition, and approval when merging. Uncommitted work uses an exact diff artifact identity instead of claiming that HEAD identifies the patch.
- **Acceptance:** original source criteria, evidence or unresolved blocker/alternatives/next condition, exact reviewed heads and the same independent reviewer's whole-issue decision where required. Link the [resident assessment](review-cycle.md#issue-acceptance-contract-v1); keep source completion and outside-authority operational acceptance separate from PR delivery.
- **Outcome:** no-op, deferred, local patch, committed, open PR or confirmed merged. For an open PR distinguish `ready-awaiting-release` with provider non-draft readback from `deferred-draft` with its reason and remaining work. Preserve legacy entries without readiness evidence as unverified until refreshed; do not infer completion or promote historical drafts from an old receipt. A merge record includes provider read-back, approved head and merge commit. Installation, deployment and scheduled-run evidence are separate outcomes.

A small table is enough for finding provenance:

| Issue | Origin / contributions | Evidence and disproof | Decision and reason | Patch / PR / owner |
| --- | --- | --- | --- | --- |
| local ID | Report links, corroboration or challenge | Source/check links and limits | selected / covered / deferred / rejected | Link or not applicable |

Keep feedback tied to evidence: useful finding, false positive, missed consequence, or ineffective repair, with a concrete example. Do not infer persona quality from PR count or automatically rewrite reviewer instructions. No separate review database or mandatory scorecard is needed.

For concurrent cycles, include the receipt's explicit repair decision (authorized, busy or not requested) and whether delivery finished before the finite reconciliation pass. Link the frozen context, agent report and verified remaining/redundant/deferred dispositions; distinguish unknown or failed issue writes from confirmed provider state. No new repair batch follows reconciliation.
