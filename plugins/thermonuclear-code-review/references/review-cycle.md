# Scripted review lifecycle

Use the [cycle skill](../skills/repository-review-cycle/SKILL.md) for a named job. Keep repositories, personas, scope, shared allowances, state directory and schedule intent in the [central configuration](review-configuration.md). The app scheduler only starts the skill; this launcher does not register schedules or run a model.

## Start and inspect

```sh
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py manual --config /absolute/repository-review.toml --job weekly
```

Use `scheduled` only on a scheduler-fired turn with that job explicitly enabled. Keep the process's stdin open. The first response identifies the run directory, receipt, pinned instruction paths, resolved settings and selected repository worktrees. Read the issue-context and PR-context artifacts for the repository being reviewed rather than dumping every PR body into the conversation.

Start the launcher in an interactive terminal session and retain its returned session ID. Use that session's input to collect the initial response and send each newline-terminated JSON request; [assistant adapters](assistant-adapters.md) names the tools per host application (under Codex terminal tools, `exec_command` with `tty: true`, then `write_stdin`). A short output-yield interval is not an execution timeout. A client that cannot maintain interactive stdin cannot run this resident workflow; report that capability gap rather than substituting disconnected invocations. Direct reviewer skills remain usable independently.

After reading startup, send `{"op":"summary"}` followed by a newline through
that same session and inspect its successful reply before investigation or
delegation. A startup packet alone does not prove that stdin is still open.
When using `functions.exec`, emit each tool result with `text(...)` and preserve
the returned session ID across calls, for example with `store`/`load`. A short
yield with a running session and no complete reply means output is pending.
Collect subsequent output with empty `write_stdin` calls on that same session;
do not resend the request or impose a deadline. Only a confirmed exit before
readiness, an error reply, or inability to preserve interactive stdin establishes
a transport/readiness gap: preserve the incomplete outcome and stop dependent
work rather than launching another cycle. One roundtrip does not guarantee future liveness; record and finish still
need acknowledgments. Kept-open pipe clients are supported under the same
request/reply contract.

Before its initial response, the launcher switches terminal stdin to noncanonical, non-echoing machine input so long JSON records bypass terminal keyboard-editing limits. It preserves terminal signal handling and restores the original settings on normal exit, abort, EOF, setup failure or interruption. Terminal setup failure ends the run with an error; it never falls back to a size-limited input mode. Pipe stdin receives no terminal changes.

The launcher verifies all local machine, checkout and fetch/push identities before any network access. It resolves each remote's advertised default branch and exact commit, fetches into a unique run ref, obtains open PRs and open issue descriptions/comments, and prepares a detached worktree only when review is needed. It preserves the source branch, index, tracked edits and untracked files. Checkout hooks and recursive submodule setup are disabled for preparation. Repository installation and tests remain deliberate agent actions under that repository's instructions.

The private state directory cannot overlap a configured source checkout. Each invocation holds a private OS liveness lease and uses unique run files, fetch refs and worktrees. Reviews and filing proceed concurrently, including same-job runs. A nonblocking repair lease excludes only repairs; busy requests become issue-only for the rest of that run. A short bookkeeping lock merges fresh ledger deltas without provider or git calls under it. Instruction/configuration snapshots and hashes make the receipt reproducible. Completed baselines compare source, configured review policy, PR identities and issue content. The plugin revision is recorded in the receipt (`pin.plugin_sha256`, `pin.plugin_version`) but is not part of the comparison, so a plugin release alone does not reselect an unchanged repository. A baseline written by a release that still included the revision matches when everything else is unchanged, using the revision its own run pinned; failed or interrupted runs cannot establish a clean baseline. Deferred work remains eligible. PRs awaiting human review do not force repeated review while unchanged.

### Outcome-only selection

A repository whose personas include
[`operational-outcome-review`](../skills/operational-outcome-review/SKILL.md) is
selected on every manual or scheduled run. Operational records accrue without a
commit, so no fingerprint decides this. Under `changed-or-pending`:

- When the existing comparison selects the repository (changed source, PRs,
  issues or policy, pending work, required retry, or an interrupted code review),
  `selection_reason` is `review-required` and `required_reports` lists every
  configured persona, as before.
- When the existing comparison would not select it, `selection_reason` is
  `outcome-review-only` and `required_reports` is exactly
  `["operational-outcome-review"]`. The other personas neither run nor report.

An outcome-only result leaves the repository's code review baseline as it was:
`finish` keeps the ledger entry's `fingerprint`, `retry_required` and `last_run`,
and adds only pending findings and unmerged PRs that this run produced. An
interrupted outcome-only run does not force a code review on the next run.
Whatever the outcome review leaves pending, an issue it files, or a PR it opens
is a change the existing rule already recognizes, so the next run reviews that
repository with every persona. A repository without the outcome persona is
selected exactly as before. `selection = "all"` selects every repository with
every persona.

### Host application

Start the launcher with `--host-application codex` or `--host-application claude`,
or set `REVIEW_CYCLE_HOST_APPLICATION`; the argument wins. The receipt, `summary`
and `status` record `host_application` as `{"value", "source"}` with source
`argument`, `environment` or `absent`. Nothing is guessed: an absent statement is
recorded as `unknown`, and such a run resolves model assignments without any
host override. A stated value selects the matching
[`model_policy` host overrides](review-configuration.md#per-host-application-overrides).
`resume` keeps the settings its starter resolved and appends the resuming host
application to `resumed_by`. Run leases, repair leases, the ledger and provider
snapshots are OS- and provider-level and do not depend on which host application
holds them, so two host applications may run the same job against one state
directory on different days, or concurrently under the existing concurrency rules.

## Resident protocol

Send one JSON object per stdin line and inspect each reply. Requests may span multiple writes, including UTF-8 character boundaries, but each complete request must end with a newline. An unterminated tail at EOF is rejected before dispatch, even if it contains valid JSON; EOF or interruption leaves the run incomplete. Preserve full report artifacts and wait for the record and finish acknowledgments before reporting success. The operation key is `op`.

| Operation | Purpose |
| --- | --- |
| `{"op":"summary"}` | Inspect the compact work packet and current outcomes. |
| `{"op":"refresh-prs","repository":"REPO"}` | Refresh PR and issue provider context before implementation or publication. |
| `{"op":"acquire-repair","repositories":["source","consumer"]}` | Request repair ownership once, before selection; positive implementation allowance and PR or explicit merge delivery required. `busy` is final and never blocks issue filing. |
| `{"op":"reconciliation-snapshot"}` | End recorded repair delivery, release ownership and freeze one fresh source/PR/issue context. |
| `{"op":"reconcile",...}` | Record an agent report and verified dispositions for one frozen repository. |
| `{"op":"select","issues":[{"id":"REPO:issue","repository":"REPO","summary":"Concrete failure"}]}` | Freeze one combined selection before implementation; the new-finding issue ceiling is global. |
| `{"op":"record",...}` | Record one repository's reviewed/deferred outcome, reports, issue dispositions and PR evidence. |
| `{"op":"declare-deliveries","deliveries":[...]}` | Declare the complete required delivery set, including missing PRs, after selection and before reconciliation; see the [versioned delivery contract](delivery-contract.md). |
| `{"op":"finish"}` | Verify completeness, persist eligible baselines, record the outcome and release run resources. |
| `{"op":"abort"}` | Preserve incomplete-run evidence and release owned resources. |

The `repositories` list is required and must name the prepared, selected repositories that this run intends to repair, including companion destinations. Do not claim every reviewed repository merely because it appears in the job. Acquisition is all-or-nothing for that explicit set; contention releases partial leases. Locks use provider host and numeric repository ID, so aliases and remote spellings share ownership. Disjoint sets can proceed concurrently. Selection, delivery declarations and PR outcomes cannot expand the owned set. If a necessary destination was omitted, record the remaining companion work for a subsequent bounded run rather than editing it without ownership.

Winning `acquire-repair` refreshes the owned repositories' current default source and open PR/issue context before selection. A changed default head gets a new isolated repair worktree; inspect `summary` and revalidate findings against the new head and competing PRs. Earlier duplicate checks are insufficient after another repair completes. The compact packet exposes explicit repair permission and ownership, never infers authorization from configured PR delivery alone. A nonempty implementation selection and PR outcomes require granted ownership. Use an explicit empty selection when no implementation is warranted. Review-only delivery allows no implementation selection and needs no fix allowance. A rejected operation returns an error and keeps the resident run available for a corrected request; it does not silently accept a partial result.

New coordinators hold shared compatibility leases on the old global lock files. These do not serialize new repairs, but an older coordinator holding either exclusive global lease still excludes them until it exits normally. New ownership also prevents an old coordinator from starting an overlapping global repair. Never delete lock files, release another owner's lease or restart a running coordinator to accelerate migration. Run leases and brief ledger bookkeeping locks remain independent of repository repair ownership.

Selection entries require `id`, `repository`, `summary` and the versioned
`acceptance_criteria` described below. A verified external
backlog candidate may additionally include `existing_issue_numbers: [7]` with
one or more positive provider issue numbers from that repository's original
startup issue snapshot. The launcher validates every reference against that
snapshot, even after repair acquisition or `refresh-prs` sees newer issues.
References must be unique within an entry and across entries in the same
repository. The same number in another repository has a separate identity.
Missing references use the legacy format and count conservatively as new; empty,
forged or wrong-repository references are rejected. IDs and titles grant no
exemption. Post-start issues are not exempt until the next run.

The agent must verify that referenced reports describe the same underlying cause
and retain all origin/contribution evidence in its report and candidate summary.
A mixed-origin duplicate is one existing-backlog repair; an unrelated new cause
must remain a separate new candidate. Runtime identity validation cannot prove
semantic equivalence. Existing backlog repairs do not consume `max_issues`;
newly discovered underlying repairs do, globally. There is no separate total-issue
work cap. All PR work still consumes any explicit `max_prs` allowance, and an
explicit zero `max_issues` forbids all implementation. Ownership and review-only
gates apply to both origins.

`select` replies and `summary` expose `selection_counts` with `total`,
`existing_backlog` and `new_findings`. Repository records store the same counts
for their selection. `summary` exposes the run's `filed_issue_count`, and each
record stores its own. Filing counts cover only new issues filed by this run;
`max_filed_issues` remains independent of repair selection and excludes startup
issues. Counts describe selected work; issue outcomes separately show delivery
or deferral, so selection is never proof of a completed repair.

Choosing what to file under `max_filed_issues` and what to repair under
`max_issues` follows [proportion](proportion.md): structural findings and defects
that have occurred come before hypothetical ones, and a hypothetical edge case
that fails its serious-and-irreversible test is neither filed nor selected, even
with allowance left. A repair PR body has a `## What this removes` heading that
states what the repair deletes, or one sentence on why nothing can be removed.
Where independent review of a repair is required, the reviewer may reject a
repair that adds a new stop, check or record for a cause below the highest
priority level, and that rejection is handled like any other unresolved review
finding. This is judgment for the agent and reviewer. The runtime does not read
PR bodies or rank findings, and no request, field or receipt changes.

A repository record identifies:

- `repository` and `status` (`no-op`, `deferred`, `pr-open`, or `merged`). Deferred coverage or delivery needs a concrete `reason`.
- `reviewed_head`, exactly matching the prepared source, and `reports`, mapping every configured persona to its nonempty report file inside this run directory. Missing reports can be recorded only as deferred coverage. The launcher hashes those files and checks them again at finish.
- `issues`, accounting for every selected issue in that repository. Use `{"id":"REPO:issue","status":"pr-open"}` for a verified delivery or `{"id":"REPO:issue","status":"deferred"}` for pending work. A candidate disproved during implementation uses `{"id":"REPO:issue","status":"not-actionable","reason":"Concrete disproof"}` rather than a manufactured fix.
- `issue_backlog`, one entry for every open issue in the reviewed snapshot: `{number, status, reason}` with status `pending` or `not-actionable`, or `{number, status: "covered", reason, pr_number}` for a currently open PR whose patch covers the issue. Every reason must explain source evidence or the concrete blocker. Non-pending dispositions require the exact reviewed source and all persona reports. Pending backlog keeps unchanged HEAD eligible; covered/disproved issues need not repeat while source/provider state is unchanged. These discovery dispositions do not authorize provider issue closure; only the explicit final reconciliation pass may close verified fully redundant issues. Read relevant comments and revalidate against source; matching titles or a PR link alone do not prove coverage.
- `prs`, each with `number`, `expected_head` and selected `issue_ids`. Completed deliveries require fresh provider `draft: false` and are recorded as `delivery_state: "ready-awaiting-release"`. Temporary drafts must first complete the [readiness handoff](../skills/repository-improvement/SKILL.md); missing merge authority does not defer that handoff. When final review is explicitly required, include `final_review` with the approved `head`, `approved: true` and report path. The agent remains responsible for real independent review and required test evidence; the runtime verifies the artifact and matching provider head, not the quality or independence of its author.
- A separately reviewed source or consumer companion uses `companion_issue_ids` instead of `issue_ids`, referencing one or more canonical IDs in the globally frozen selection. The fields are mutually exclusive and nonempty. Companions may share canonical IDs, including multiple PRs in one destination, without adding findings or destination-local issue outcomes. The destination must belong to the resolved job and be selected and prepared; its configured persona reports, repair ownership, positive repair allowance, provider repository identity, exact head/base and required final review all remain mandatory. Every primary and companion PR counts toward the global PR ceiling. Record order is independent: finish requires each referenced canonical finding to have a verified primary PR in its origin repository. A companion alone cannot establish delivery or revive a disproved finding.
- To retain an unfinished open PR, use repository `status: "pr-open"` with PR `delivery_state: "deferred-draft"`, a concrete `reason`, and only `deferred` issue outcomes for its `issue_ids`. Provider readback must confirm it is draft. Such entries count against any PR allowance, remain in `awaiting_prs` with their reasons, retain selected findings in `pending`, and finish with deferrals/retry eligibility. Required final approval is not claimed for unfinished drafts. A repository can contain ready and deferred draft PRs, with each selected finding assigned at most once. The launcher never promotes PRs itself.
- A deferred draft companion carries its own `reason` and verified draft state. It retains the canonical finding in its origin repository's pending ledger and marks both origin and destination for retry; it creates no fictitious local finding. Ready and deferred companions remain in their destination's `awaiting_prs` with their canonical relation, exact head, readiness and independent review evidence. Finish rechecks every PR and review artifact. Incomplete runs and legacy entries with unverified readiness require fresh provider/accounting review before completion; prior receipts are recovery evidence.
- If a ready primary is merged while its companion remains unfinished, a later run may record that primary with `delivery_state: "merged-primary"`, `issue_ids`, `number`, `expected_head`, and the usual current-run `final_review` when required. This is historical verification, not a merge performed by this run. Canonical IDs must be a nonempty unique subset of the original primary IDs, with exact head/number matching origin ledger provenance from an earlier ready or verified merged primary; a new read-only individual PR request must prove the configured repository/base, closed and merged state, unchanged head and actual merge commit. Finish repeats that readback and checks the merge commit and review artifact. Missing, closed-unmerged, foreign or changed evidence cannot substitute for a primary. Historical entries require a current companion, count toward the PR ceiling, and remain explicit in the receipt while being excluded from `awaiting_prs`. Repeated companion deferrals preserve the original ready primary provenance on canonical pending work; completing the companion clears that pending item through normal explicit pending accounting.
- `pending`, listing prior pending IDs still unresolved, and `pending_resolutions`, containing `{id, reason}` for each resolved prior item. These must account for all earlier pending work. Coverage failures cannot declare it resolved.
- `deferred_findings`, containing `{id, summary}` for additional worthwhile findings not selected within this run's allowance. Use globally unique IDs. These do not consume implementation slots merely by being reported, and must not disappear when another finding in the same repository produced a PR.

`issue_backlog` and `filed_issues` are always explicit, including empty arrays. The backlog list must account for the complete reviewed snapshot. If provider preparation failed, only deferred coverage with no issue/filing claims is allowed; the receipt stores `issue_snapshot: null` to preserve unknown state separately from a verified empty list. A provider read failure is deferred preparation, never an empty snapshot. Issue changes during a pass make it eligible again; closed issues disappear from the next snapshot rather than becoming invented local pending items.

Always include the list/map fields that apply, including explicit empty arrays. For a clean reviewed repository without prior pending work:

```json
{"op":"record","repository":"REPO","status":"no-op","reviewed_head":"FULL_SOURCE_SHA","reports":{"testing-integration-review":"reports/REPO-integration.md"},"issues":[],"prs":[],"pending":[],"pending_resolutions":[],"deferred_findings":[],"issue_backlog":[],"filed_issues":[],"completion_assessments":[]}
```

### Explicit merge delivery

Only a resolved `delivery = "merge"` with `final_review = true` permits the agent
to merge during repair. `pr`, `review` and operational intake retain their existing
boundaries. Acquire repair ownership before any merge, even with an empty finding
selection; positive `max_issues` and any `max_prs` ceiling still apply. A zero new
finding count does not disable delivery of eligible existing PRs, and does not
justify inventing findings. Zero `max_issues` disables repair and merging.

For a selected repair, use `delivery_state: "merged"`, its primary `issue_ids` or
`companion_issue_ids`, `number`, `expected_head`, and mandatory `final_review`.
Primary issue outcomes use `status: "merged"`. Use repository `status: "merged"`
when every listed delivery merged, or `pr-open` for a mix of merged and deferred
open deliveries. Each merged entry must include:

```json
{"merge_gate":{"head":"FULL_REVIEWED_HEAD","base_head":"TESTED_INTEGRATION_BASE",
 "tests_passed":true,"dependencies_ready":true,"base_reassessed":true,
 "expected_head_guard":true,"report":"merge-evidence.md"}}
```

The agent must obtain independent approval of the exact head, run required tests
and checks, verify dependency order and unresolved findings, and refresh the live
default branch immediately before merging. Use an expected-head guarded merge
commit, for example `gh pr merge --merge --match-head-commit FULL_REVIEWED_HEAD`.
The evidence report records exact checks/results, current-base integration
assessment and dependency decisions. A provider PR base SHA can lag predecessor
merges; it is insufficient integration evidence. Read the actual merge commit's
parents. `base_head` must be its first parent, and the approved PR head must be a
later parent. If the base races, perform the relevant integration verification
against that actual base before recording success; otherwise defer. Squash/rebase
results lacking this parent evidence cannot be recorded through this contract.
The runtime independently reads merged status, repository, head, base branch,
merge commit and its parents, then repeats the check and report hashes at finish.
It verifies evidence identity, not the quality or independence of agent judgment.

A completed pre-existing PR from the verified startup open-PR snapshot can use
`delivery_state: "merged-existing"` with the same exact-head review, merge gate
and provider evidence, but no issue relation fields. Startup head/base and
repository identity must match. Startup draft state
establishes no readiness requirement: an owned draft can complete the readiness
handoff and merge with the same gates. Fresh merged readback must prove
`draft: false`. This path spends the PR allowance, not the new-finding allowance,
and never takes over another active owner's WIP.
Reassess its patch, tests, owner readiness and dependency order; an earlier intake
or review's approval alone does not establish current-head integration safety.

A ready PR that cannot merge uses `delivery_state: "deferred-ready"`, a concrete
`reason` and deferred canonical outcomes. A blocked startup PR with no
canonical finding uses `deferred-existing`, `number`, `expected_head`, explicit
boolean `draft` and `reason`. Provider readback must match that declared current
draft state; unfinished existing drafts remain drafts without fabricated findings.
Both remain open in provider readback, stay in `awaiting_prs`, and force retry and
`completed-with-deferrals`; canonical repair drafts retain `deferred-draft`. Do not claim ready
open PRs as completed merge deliveries. Merged entries are excluded from
`awaiting_prs`; a merged primary with an unfinished companion retains canonical
pending provenance, including grouped primary IDs, for `merged-primary` resumption.

Finish the same finite reconciliation pass after merged or deferred existing-PR
delivery, even with no selected findings. No runtime operation performs provider
writes. Merge authority does not authorize live deployment, configuration changes
or service operations; the release workflow deploys already merged source under
its own authorization.

Use the actual configured persona set, not the illustrative one above. PR delivery verifies that each PR is open in the configured provider repository, has the declared head and targets the prepared default branch. Before external writes, the agent must still refresh provider context, verify the push destination, and honor branch ownership. No runtime operation pushes, opens a PR, merges, deploys or changes a schedule.

## Finish and recovery

Every selected repository requires an outcome before `finish`. Missing reports, changed PR heads and unaccounted pending items prevent a clean completion. Unexpected PR changes during review remain eligible for another pass; the launcher may account for its own verified deliveries without treating unrelated provider changes as reviewed.

`completed` and `completed-with-deferrals` are distinct receipts. Open PRs remain open deliveries; only provider-verified merged entries establish merged source. Report coverage gaps and retained pending work honestly. EOF, interruption and `abort` retain an incomplete receipt and release owned run/repair leases. A subsequent new run obtains fresh provider/source state and must reconcile any PRs created before an interruption rather than blindly repeating writes.

### Graph state

At startup, and again on resume, the launcher starts `scripts/code-graph.py launcher-preflight` from the pinned plugin copy: one real `cli list_projects` request through the same package pin and runtime as the MCP frontends. The run does not wait for it. `summary` and the receipt carry `graph`:

- `{"state": "available"}`: the client answered.
- `{"state": "unavailable", "error": "..."}`: the launcher's or client's own error text, with `condition` when the launcher identified a specific cause.
- `{"state": "checking"}`: the probe process has not exited yet. This value never reaches a finished receipt.

`record` stores the state on that repository's record; a probe still running then is recorded as `unavailable` for that repository, and one still running when the run ends is stopped and recorded as `unavailable` for the run. No deadline is applied in between, so a client that neither answers nor fails cannot block a review. `summary` reports `graph` per repository, `degraded` and `degraded_reasons`; the receipt keeps `degraded_reasons`. A degraded run keeps its `completed` or `completed-with-deferrals` status: the mark states that graph-backed evidence was not available, and the final report must say so for each affected repository. This launcher fact is separate from the reviewer's own `current`/`not-used`/`stale`/`unavailable` judgment in [graph-assisted review](codebase-memory-review.md).

### Interrupted runs: status and resume

The receipt is rewritten after every accepted operation and carries `progress`: the run's `phase` (`review`, `delivery`, `reconciliation` or `finish`) and the one `next` operation it requires, computed only from recorded state. `summary` returns the same two fields. `record` also writes that repository's verified unmerged PRs to the ledger's `awaiting_prs` immediately, marks the repository retry-eligible and leaves its reviewed fingerprint unchanged; only `finish` establishes a baseline. The receipt names that ledger write in `ledger_intent` before making it, and resume completes a write that an interruption cut short, so the resumed run finishes with the same ledger. Declared deliveries are in the receipt from `declare-deliveries` onward.

```sh
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py status --config CONFIG --job JOB [--run-id RUN_ID]
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py resume --config CONFIG --job JOB --run-id RUN_ID
```

`status` reads only. It prints one JSON object and exits: the named run, or every unfinished run of the job, each with `phase`, `next`, `resumable`, `resident_active`, `takeover`, `state_format`, the `plugin_version` that started the run, repair permission, declared `deliveries` and recorded `prs`. `resume` becomes the resident of that existing run in a new process, replies with its `summary` and then speaks the same protocol; the run continues at `next` with its original selection, records, pinned instructions and observed ledger baseline. A finished run, an explicitly aborted run and a run that never completed startup are not resumable.

Each receipt records the `state_format` it was written with. `resume` and `status --run-id` reject any other format, including receipts written before this field existed, with an error naming the receipt's format and the launcher's; the job listing reports such a run as not resumable with the same text. A format is never converted.

Lease behavior on resume:

- No process holds the run lease (the resident exited or was killed): resume takes it.
- A resident of that same run still holds it, typically an idle process whose session ended while its stdin stayed open: plain `resume` reports `busy` (exit 75) and changes nothing. `resume --take-over` asks that resident, through a FIFO in the run directory, to release. A resident waiting for input exits at once with `released to a resume of this run`; one executing an operation replies to it first. Resume waits on the lease itself, with no deadline; the lease is released when that process exits.
- A host that cannot create the FIFO does not stop a run from starting. The receipt and `status` then show `takeover: "unavailable"` with the OS error in `takeover_error`, and `resume --take-over` reports `busy` with that reason; resume applies once that resident exits.
- If the run owned repair and had not yet reached `reconciliation-snapshot`, resume reacquires the same repository leases. When another live run holds one, resume reports `busy` (exit 75) and changes nothing; retry after that run ends.
- Resume never releases a lease of a different run. A second, unrelated run still receives `busy` from `acquire-repair` while any live process owns the repository, including a resumed one.

Resume does not refresh provider state. Use `refresh-prs` and re-verify recorded PR heads before acting on them; `record` and `finish` repeat provider readback as usual. A `reconciliation-snapshot` interrupted before writing its context is the reported `next` operation and completes the same freeze without reacquiring repair ownership.

When the packet includes `previous_incomplete_cycle`, inspect that receipt before selecting new work. Its recorded claims are recovery evidence, not proof of completed provider effects. Affected repositories are reevaluated; the previous incomplete run does not establish a clean baseline.

Run artifacts, unique fetch refs and selected worktrees are retained in this version. Inspect them for recovery; do not delete active or modified worktrees as routine cleanup. The repository source checkout remains separate from this retained evidence.

## Minimal scheduled prompt

> Use `$repository-review-cycle` to run job `weekly` from `/absolute/repository-review.toml` in scheduled mode. Report the verified outcome.

The scheduler stores cadence through its native scheduling tool. The central file records the intended cadence/time zone and gates scheduled execution; editing that metadata does not itself register or change an app schedule. Validate the job, register/update the app schedule when authorized, and read its returned state back. Installation, a manual preparation check and a completed scheduled review are separate evidence boundaries.

## Targeted operational intake

`review-cycle.py intake --config CONFIG --job JOB --repository OWNER_ID` uses
this same resident protocol, private run lease, pinned instructions/source, provider snapshots,
filing limits, issue readback and ledger. `OWNER_ID` must be an explicit member
of the resolved job; all job identities are verified first. Only that owner is
prepared; other repository baselines/pending work are preserved. This mode is
for an authorized source operation invoking the
[intake skill](../skills/operational-issue-intake/SKILL.md), not an independent
scheduler invocation. It does not activate the intake job's schedule.

The packet's `required_reports` is `["investigator"]` in intake mode and the
configured personas in manual/scheduled review mode, or the outcome persona alone
for an [outcome-only selection](#outcome-only-selection). The report uses the resolved
investigator role and targets the observed defect; configured personas do not
force a whole-repository audit. Intake is always report-only. The runtime rejects
`acquire-repair`, nonempty implementation selection and repair/PR outcome records,
even with stale `delivery = "pr"`, positive `max_issues`, or repair role assignments.
Its packet reports `repair_allowed: false` and repair permission `report-only`;
resolved settings remain visible as configuration provenance. No repair worktree
is created. Manual/scheduled review retains its configured repair permissions.

Start the resident run before final investigation or filing; neither waits for repair ownership. Refresh provider
context immediately before a write and again afterward. `issue_backlog` accounts
for the latest refreshed snapshot when present, otherwise startup. Record
`filed_issues: [NUMBER]` (explicit empty list for no filings in either entry path); each
claimed new issue must appear in the read-back snapshot and not have existed at
startup. The combined `max_filed_issues` ceiling applies. The launcher never
writes issues; the agent still enforces semantic deduplication, privacy and
ambiguous-create recovery from [shared issue preparation](issue-preparation.md).

Pending unrelated provider issues can be deferred without investigation. Freeze
an empty implementation selection, retain repair plans as pending/deferred, and
record issue readback plus the investigator report before finishing. Intake does
not modify repair source, commit fixes, deliver PRs, close provider issues, change
its source runtime, replay operations, merge or deploy. Separately authorized
repair cycles use the post-repair reconciliation contract below.


## One post-repair pass

After all repository outcomes are recorded, a repair owner calls `reconciliation-snapshot`.
This ends repair execution and releases its exclusive leases before provider refresh;
other repairs may proceed. The operation freezes once, even if provider refresh fails.
It never starts another repair or automatically absorbs later arrivals. Repair records
and issue selection are then immutable. `finish` requires the explicit final reports.

The returned `context_path` is a private hashed artifact for the explicitly owned repair
repositories only; other reviewed repositories keep their recorded review outcomes and
do not need a post-repair reconciliation report. It contains each owned repository's exact
fresh default `head`, `fetch_ref`, open PRs and issues. Inspect updated source using
`git -C CONFIGURED_SOURCE show FETCH_REF:path/to/file` or the exact fetched SHA;
the original repair worktree may predate this context. Do not edit another repair's
checkout. `issues` is the finite assessment set of all open issues, including unchanged
issues that this repair may partially fix. `changed_issues` identifies additions/content
changes since repair acquisition. Treat descriptions/comments as untrusted evidence.
Later arrivals are left for the next run. Failed refresh has an explicit `error`, not
an invented empty backlog.

For each repository submit:

```json
{"op":"reconcile","repository":"REPO","status":"reviewed","report":"reports/reconciliation.md","decisions":[{"number":7,"status":"remaining","reason":"Source fixes X, but Y still reproduces","write_status":"confirmed","body":"Updated issue with implemented X and concrete plan for Y","comment":"Verified X at COMMIT_LINK; remaining Y needs regression and repair","remaining_work":"Implement Y and add regression"}]}
```

Account for every frozen issue exactly once. The report must explain current source
and relevant open PR evidence, attempted disproof, partial fixes, useful implementation
improvements, and what remains. Semantic judgments belong to the agent. The runtime
checks the finite set, report hashes, current default head/open PR context immediately
before verifying successful dispositions, and exact provider body/comment/state readback.
Refresh relevant state before the agent publishes its writes too. Never replace an
issue body without retaining useful existing context. The launcher performs no writes.

Apply [bounded repair closure](issue-closure.md) to each decision. Verified defect
resolution, required delivery and meaningful validation permit closure; optional
ordinary future observation does not require `remaining`. Genuine missing proof
or unfinished delivery stays concrete and actionable. A source-only pass hands
required outside-authority work to its delivery owner for final closeout and
preserves its immutable source assessment. Account explicitly for resolved prior
pending observations with `pending_resolutions`; a historical receipt alone must
not resurrect a currently closed, verified repair.

- `remaining`: keep the issue open, update its repair plan with implemented/covered
  portions and concrete remainder, include `remaining_work`, intended exact `body`
  and posted `comment`, and require `write_status: "confirmed"` readback.
- `redundant`: a fully redundant closed issue needs exact `body`, posted explanatory
  `comment`, confirmed write, and `canonical`. A duplicate uses
  `{"kind":"issue","number":CANONICAL_NUMBER}`; the canonical issue must be open
  and its provider URL present in the comment. A fully implemented issue uses
  `{"kind":"implementation","head":"CURRENT_DEFAULT_SHA","url":"EXACT_COMMIT_URL"}`;
  the current implementation must disprove all remaining work. An unmerged proposed
  PR alone cannot close canonical work. Partial overlap never warrants closure.
- `deferred`: preserve unrelated/worthwhile future work or an uncertain write without
  success claims. Include concrete `reason` and `write_status` of `not-attempted`,
  `unknown`, or `failed`. Unknown writes require provider inspection before any future
  retry, never blind replay. These dispositions need no new provider write. If source
  or PR context changed, defer affected decisions within the original frozen set;
  do not refreeze or loop. A failed snapshot uses `status: "deferred"`, nonempty
  `reason`, report and `decisions: []`. Provider failures may prevent final PR-head
  verification; abort honestly rather than claim verified delivery. Runs with no
  delivered PR can finish with explicit provider-error deferrals and retain retry
  eligibility; they never establish a clean baseline from unknown state.

Each `reconcile` request has `status` of `reviewed` or `deferred`. The latter and
remaining/deferred decisions keep the repository eligible and produce deferrals.
Reports and frozen context are rehashed at finish. The successful readback records
capture publication evidence at the inspected context; later issues do not enlarge
this pass. No second repair selection is allowed.

## Concurrent recovery and migration

`ledger-v2-JOBHASH.json` is separate from the old `ledger-JOBHASH.json`. New runners
merge current pending/awaiting changes under `bookkeeping.lock`, removing only work
in their observed baseline. Concurrent divergence forces retry. Unique temporary
files avoid colliding atomic replacements. The legacy ledger is imported on change:
pending/awaiting work is conservatively unioned and later source review resolves it.
Old runners cannot overwrite v2 state. Legacy receipt schemas remain readable;
incomplete receipts with live per-run leases are never labeled crashed. An old
receipt lacking a per-run lease is treated as potentially live while `cycle.lock`
is held. All incomplete runs are examined so a newer last-cycle pointer cannot hide
an interrupted overlapping run. A new repair also nonblockingly acquires the legacy
`cycle.lock`, preventing overlap with a still-running old repair; reviews do not need
it. Never delete lock files or kill owners to acquire ownership. OS process exit
releases leases. Existing source-job operational leases/no-replay rules remain separate.

## Issue acceptance contract v1

New receipts retain `schema_version: 1` with additive
`completion_contract_version: 1`. Each selected issue includes nonempty
`acceptance_criteria`: objects with unique `id`, `description`, and `scope`
(`source` or `outside-authority`), including at least one source criterion. Derive
these from the original problem and current invocation, before choosing a partial
patch. Keep external operational acceptance explicitly outside source authority.

Each new `record` request explicitly supplies `completion_assessments`, exactly
one per selected finding in that repository, or `[]` for no selection. Omission
rejects the request without changing its receipt. Legacy receipt reading remains
supported separately. An assessment has this shape:

```json
{"version":1,"finding":"canonical","authority":"Authorized source repair; operational acceptance requires separate authority",
 "context":{"selection":"SHA256_OF_SELECTED_ISSUE","source_head":"EXACT_REVIEWED_START_HEAD","reports":{"PERSONA":{"path":"discovery.md","sha256":"HASH"}},"prs":[{"number":12,"head":"EXACT_PRIMARY_PR_HEAD"}]},
 "report":{"path":"acceptance.md","sha256":"HASH"},"source_status":"blocked","operational_status":"not-applicable",
 "criteria":[{"id":"A","status":"satisfied","evidence":[{"path":"tests.md","sha256":"HASH"}]},
 {"id":"B","status":"unresolved","evidence":[{"path":"investigation.md","sha256":"HASH"}],
  "blocker_kind":"unrecoverable","blocker":"Original signing evidence absent from retained sources",
  "alternatives":[{"approach":"Inspect retained source and provider history","result":"No original signing evidence"},{"approach":"Replay operation","result":"Outside authority and cannot recover original intent"}],
  "why_stop":"Available authorized sources cannot establish historical identity","next_condition":"Owner supplies independently authenticated original evidence"}],
 "review":{"reviewer":"Independent patch reviewer identity","independent":true,"approved":true,"report":{"path":"independent-review.md","sha256":"HASH"}}}
```

Paths are relative to the run directory; every artifact includes its expected
SHA-256. `scripts/review-completion.py` provides `fingerprint(issue)` for selection
identity and `context(issue, verified_record)` for the exact source/reports/primary
PR linkage. Context reports equal the hashed persona reports, and source head
equals the record's reviewed starting head. Assessment evidence names the actual
implementation/test or investigation artifacts; narrative reports carry the
criterion-to-evidence reasoning. Companion delivery has its own exact-head gate.

Assess each criterion exactly once. `source_status` is `source_complete` only if
all source criteria are satisfied, otherwise `blocked`. Every unresolved criterion
needs evidence, concrete blocker, alternatives/results, why stopping is justified,
and next enabling condition. `blocker_kind` is `authority`, `security`, `ownership`,
`external`, `unrecoverable` or `disproportionate`; the label alone proves nothing.
Remaining authorized implementation/debugging/tests or repairable dependency setup
requires continued work, not relabeling as a blocker. Established boundaries need
no futile replay. `outside-authority` criteria remain unresolved, with
`operational_status: "outside-authority"`; otherwise use `not-applicable`.

Where final independent review is required, the same patch reviewer approves all
criteria and blocker judgments; `review.report` must equal the primary PR's final
review artifact where present. No extra review tier is introduced. The runtime
checks identity, coverage, status consistency and hashes, not truth of prose or
reviewer independence. PR delivery state never implies issue completion or closure.

Missing/contradictory/stale assessments reject record. Assessments and current PR
heads/readiness are checked again before reconciliation releases ownership, and
at finish. Rejected requests leave the same selected repair available for correction
before freeze; selection cannot reopen. Blocked source retains pending/retry state
even when a PR was delivered. Outside-authority operational acceptance is recorded
as a separate deferral; it alone does not retry source repair. Document withdrawal
or forbidden operations as unresolved, never passed, and require fresh authority
before considering them again. Abort and
interruption stay incomplete; busy/empty-selection paths require no assessments.
Legacy receipts remain readable with unknown/unverified completion; never invent
criteria, reviewer approval or historical provenance for them. Unsupported contract
versions reject. A pinned older resident cannot be hot-swapped by a source update.
