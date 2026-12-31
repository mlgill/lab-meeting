# Scripted review lifecycle

Use the [cycle skill](../skills/repository-review-cycle/SKILL.md) for a named job. Keep repositories, personas, scope, shared allowances, state directory and schedule intent in the [central configuration](review-configuration.md). The app scheduler only starts the skill; this launcher does not register schedules or run a model.

## Start and inspect

```sh
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py manual --config /absolute/repository-review.toml --job weekly
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py op --config /absolute/repository-review.toml --job weekly --run-id RUN_ID '{"op":"summary"}'
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py op --config /absolute/repository-review.toml --job weekly --run-id RUN_ID --request-file /absolute/request.json
```

Use `scheduled` only on a scheduler-fired turn with that job explicitly enabled. The start command prints the work packet and exits: the `run_id`, run directory, receipt, pinned instruction paths, resolved settings and selected repository worktrees. Read the issue-context and PR-context artifacts for the repository being reviewed rather than dumping every PR body into the conversation.

Every later step is one `op` command with that `run_id`. It loads the run from its receipt, performs the one request, saves, prints one JSON reply and exits; no process stays open between steps. Give the request inline, or in a file with `--request-file` for a long one such as `record`. Exit status 0 means the request was accepted, 2 that the reply is `{"status":"error"}`, and 75 that it is `{"status":"busy"}` because another command is working on that run. Direct reviewer skills remain usable independently.

Checkout hooks and submodule setup do not run in prepared worktrees; repository installation and tests remain deliberate agent actions under that repository's instructions.

Reviews and filing proceed concurrently, including same-job runs. [Repair ownership](#repair-ownership) excludes only repairs; a busy request makes that run issue-only.

### Architecture rotation

When the packet contains `architecture`, run this protocol before freezing selection. Other jobs retain their existing limits. The cycle still selects changed and pending work across the whole job. Members marked `architecture_group` additionally get all configured reviews even when unchanged. A member chosen by both paths has one worktree and one set of reports.

1. Follow the group's focus at **each full refreshed HEAD**. Use the oldest-first `prior.coverage` index and its run references to choose an unexamined or overdue caller or subsystem. Use [Lab Technician](../skills/lab-technician/SKILL.md) history, earlier decisions and competing implementations alongside the configured reviewer reports and permitted outcome evidence. Trace a request or artifact from entrypoint through caller, peer contract, failure and recovery. Cite the older decision or invariant, competing owners and evidence for the canonical owner. Report gaps explicitly. Mark snapshot discoveries separately in the report. Attribute a regression to a diff only with evidence against the earlier revision.
2. Submit one `architecture-review` operation. Its `members` object maps every chosen ID to a record like the one below. The peer links must connect the group. Include top-level `impact` and `unsettled` with concrete observed consequences and unresolved ownership evidence, respectively, or explicit JSON null for each when absent. The launcher checks each source path at its recorded head. The reviewer verifies the substance. A changed repair head invalidates the snapshot. Review again before using architecture slots. If evidence is missing, defer the affected coverage and continue independent regular work.
3. Deduplicate by underlying cause across both lanes, pending items, existing tickets and all repositories. Preserve a single stable `id`, owner and `lane` (`regular` or `architecture`) through filing, selection, companion work and `deferred_findings`. Use regular for overlapping incremental work. Only independent full-snapshot discoveries within this boundary qualify for architecture. The launcher checks IDs and provider links. Reviewers must also detect semantic duplicates, respect holds and avoid relabeling.
4. Immediately before each authorized issue creation, require a successful `{"op":"reserve-filing","repository":"source","id":"retry-replay","lane":"architecture"}`. Inspect prior reservations on resume. A reservation consumes one filing slot without granting write or repair authority. Reconcile ambiguous writes with the provider before continuing. Refresh via `refresh-prs` after filing. Pass `filing_numbers` on `select` mapping every reserved ID to its new provider number, including unselected filings. Use null only for confirmed failed writes and retain those roots as pending. Include `new_issue_numbers` on each selected filing. Record each actual filing in its owner's `filed_issues`.
5. Select once across both lanes. For rotating jobs every selected repair root, including startup backlog, consumes one of its lane's global `max_issues` slots. Existing PR review alone remains separate. Each lane has its own global `max_filed_issues`. Neither ceiling transfers. Leave unused slots empty. Retain unselected provider work in the backlog and excess discoveries in `deferred_findings` with `id`, `summary` and `lane`. Retain previous unresolved IDs in `pending`. For previously filed work reuse its original ID, lane, group and now-startup provider number in `existing_issue_numbers`. Unselected pending filings carry their identifying details automatically. The regular eligibility, ownership, independent review and delivery checks still apply.
6. Only a verified `finish` credits the group's evidence. Deferred attempts retain the prior successful review. Inspect `architecture.result` and report incomplete coverage and outstanding roots.

Example member within `members` (replace the head and references with source evidence):

```json
{
  "head": "FULL_COMMIT_ID", "subsystem": "queue recovery", "entrypoint": "src/retry.py",
  "callers": "worker.consume invokes retry after a send failure", "peer": "consumer",
  "contract": "consumer accepts one receipt per key", "invariant": "ADR 6 requires reusing the original key",
  "implementations": "driver retry and worker retry both resubmit the message",
  "canonical_owner": "worker persists the key before sending"
}
```

### Outcome-only and pending-only selection

Under `selection = "changed-or-pending"`, once a repository completes a full review of its reviewed HEAD (all required reports present and no check, provider, delivery or completion deferral), `finish` records that reviewed fingerprint even when the repository carries pending findings or actionable pending backlog forward. On a later run whose fingerprint is unchanged:

- When source, PRs, issues or policy changed, or the prior run requires retry (coverage, check, provider, delivery, completion or reconciliation deferral, or an interrupted code review), `selection_reason` is `review-required` and `required_reports` lists every configured persona.
- Outside `review-required`, an `architecture_group` member still receives every configured persona and declared check (`selection_reason` is `architecture-snapshot`).
- Outside the architecture group, when only carried pending findings or actionable pending backlog select the repository, `selection_reason` is `pending-work-only`, declared checks are not required, and `required_reports` is `[]` (or `["operational-outcome-review"]` when configured). Held `consideration` and `blocked` backlog entries do not keep an unchanged repository selected.
- Outside the architecture group, a repository configuring [`operational-outcome-review`](../skills/operational-outcome-review/SKILL.md) with no carried pending work is selected as `outcome-review-only` with `required_reports` equal to `["operational-outcome-review"]` and no declared check requirement.

An `outcome-review-only` or `pending-work-only` run preserves the code review baseline's `fingerprint` and `last_run`, updating only carried pending work and awaiting PRs (and setting `retry_required` on `pending-work-only` only if that run hits a coverage, provider, delivery or completion deferral). An interrupted outcome-only or pending-only run does not force a code review on the next run. Whatever such a run changes on the provider (a filed issue, new PR or updated label) changes the fingerprint so the next run reviews with every configured persona. `selection = "all"` selects every repository with every persona.

### Host application

Start the launcher with `--host-application codex`, `--host-application claude`, or `--host-application antigravity`,
or set `REVIEW_CYCLE_HOST_APPLICATION`; the argument wins. A stated value selects
the matching
[`model_policy` host overrides](review-configuration.md#per-host-application-overrides).
Jobs using a [shared model registry](review-configuration.md#shared-model-registry)
require the host at startup and resolve that host's provider choices directly.
Later `op` commands take no host application. A resumed run retains its original
assignments, including when the registry has been updated for future runs.
The current configuration must still validate to locate the run. Compare the
pinned provider with the current host before continuing.

## Operations

Send each request as one `op` command and inspect its reply. Preserve full report artifacts and wait for the record and finish replies before reporting success. The operation key is `op`.

| Operation | Purpose |
| --- | --- |
| `{"op":"summary"}` | Inspect the compact work packet and current outcomes. |
| `{"op":"refresh-prs","repository":"REPO"}` | Refresh PR and issue provider context before implementation or publication. |
| `{"op":"acquire-repair","repositories":["source","consumer"]}` | Request repair ownership once, before selection; positive implementation allowance and PR or explicit merge delivery required. `busy` names the owning runs, is final unless the user asks for a take-over, and never blocks issue filing. |
| `{"op":"reconciliation-snapshot"}` | End recorded repair delivery, end repair ownership and freeze one fresh source/PR/issue context. |
| `{"op":"reconcile-template","repository":"REPO"}` | Print one frozen repository's `reconcile` request for the agent to complete. |
| `{"op":"reconcile",...}` | Record an agent report and verified dispositions for one frozen repository. |
| `{"op":"select","issues":[{"id":"REPO:issue","repository":"REPO","summary":"Concrete failure"}]}` | Freeze one combined selection before implementation; the new-finding issue ceiling is global. |
| `{"op":"record-template","repository":"REPO"}` | Print one repository's `record` request for the agent to complete. |
| `{"op":"record",...}` | Record one repository's reviewed/deferred outcome, reports, issue dispositions and PR evidence. |
| `{"op":"repair-check","repository":"REPO","issue_ids":["REPO:issue"]}` | Recheck the selected work before dispatch or a change. For an existing PR add `number` and `expected_head`. |
| `{"op":"ready-check","repository":"REPO","number":N,"expected_head":"FULL_SHA","issue_ids":["REPO:issue"]}` | Print the command that marks a draft PR ready, or what differs. |
| `{"op":"reconcile-check","repository":"REPO","number":N}` | Check a frozen issue before each reconciliation write. |
| `{"op":"merge-check",...}` | Print the [guarded merge command](#explicit-merge-delivery) for a PR, or what differs. |
| `{"op":"declare-deliveries","deliveries":[...]}` | Declare the complete required delivery set, including missing PRs, after selection and before reconciliation; see the [versioned delivery contract](delivery-contract.md). |
| `{"op":"settle-deliveries","deliveries":[...]}` | Reconcile inherited obligations completed by another delivery owner, using [external completion evidence](delivery-contract.md#externally-completed-deliveries). |
| `{"op":"finish"}` | Verify completeness, persist eligible baselines, record the outcome and end repair ownership. |
| `{"op":"abort"}` | Preserve incomplete-run evidence and end repair ownership. |

The `repositories` list is required and must name the prepared, selected repositories that this run intends to repair, including companion destinations. Do not claim every reviewed repository merely because it appears in the job. Acquisition is all-or-nothing for that explicit set. Ownership is keyed by provider host and numeric repository ID, so aliases and remote spellings share it. Disjoint sets can proceed concurrently. Selection, delivery declarations and PR outcomes cannot expand the owned set. If a necessary destination was omitted, record the remaining companion work for a subsequent bounded run rather than editing it without ownership.

Winning `acquire-repair` refreshes the owned repositories' current default source and open PR/issue context before selection. A changed default head gets a new isolated repair worktree. The compact packet exposes explicit repair permission and ownership, never infers authorization from configured PR delivery alone. A nonempty implementation selection and PR outcomes require granted ownership. Use an explicit empty selection when no implementation is warranted. Review-only delivery allows no implementation selection and needs no fix allowance. A rejected operation returns an error and leaves the run available for a corrected request; it does not silently accept a partial result.

### Issue checks

Use the run's pinned instructions and launcher for each operation. Inspect
`issue_status` in the summary or refresh response and all labels in the private
context. Apply [issue status](issue-preparation.md#issue-status) to every
duplicate and prior finding. Record held backlog as `not-actionable` for this
run with the status as reason, or `pending` when coverage is incomplete. Report
`classification-needed`. Never relabel existing issues during a job. A hold
seen at startup, acquisition, refresh or a live check lasts through this run,
including resumption. A later run can use the owner's new classification.

Before delegating implementation, editing, pushing or publishing a PR, require
a fresh `repair-check` reply of `go`. Use `ready-check` and `merge-check` at
their respective transitions. Supply all canonical selected IDs as `issue_ids`
to each check, including companions. [Declare](delivery-contract.md) each
companion destination before editing, then bind its PR number before further
changes, promotion or merge. Only a verified startup PR at its original
head can use an empty array. Include every implementation issue on the PR
as `Refs owner/repo#N`, including newly filed issues. Explicitly separate
incidental references on a `Context only:` line. GitHub closing and manual
links and explicit implementation lines such as `Refs #7` remain binding
even if the issue closes. Check any additional repair records under the job's
policy. For reconciliation require `reconcile-check` immediately before
each write to the frozen issue. An error, hold, stale head or incomplete
provider result stops that work. Defer it with evidence and continue independent
work. A positive check confers no additional permission.

### Repair ownership

Repair ownership lasts across commands and ends when the owning run sends `reconciliation-snapshot`, `finish` or `abort`. While another unfinished run, of any job, owns one of the requested repositories, `acquire-repair` replies `busy` with those run ids in `held_by`.

An owner that never returns keeps its repositories until someone ends it; no deadline does. Abort an abandoned owner with `op --run-id OWNER_RUN_ID '{"op":"abort"}'`, or add `--take-over` to this run's `acquire-repair` command, also after a `busy` reply. Take-over writes `permission: "taken-over"` and `taken_over_by` into each owning run's receipt and makes this run the owner. It reports `busy` (exit 75) and changes nothing while an owning run has a command in progress. A run whose ownership was taken can no longer select, declare or record PR deliveries; it records its remaining work as deferred and finishes without a reconciliation pass. Use `--take-over` only when the user asked for it or this session started the owning run. Never edit another run's receipt by hand.

Selection entries require `id`, `repository` and `summary`; `acceptance_criteria`
is optional and [described below](#issue-acceptance-contract-v1). A verified external
backlog candidate must additionally include `existing_issue_numbers: [7]` with
one or more positive provider issue numbers from that repository's original
startup issue snapshot. The launcher validates every reference against that
snapshot, even after repair acquisition or `refresh-prs` sees newer issues.
References must be unique within an entry and across entries in the same
repository. The same number in another repository has a separate identity.
For issues arriving later, refresh first and include `new_issue_numbers: [9]`.
A finding with any such reference counts as new. Omit both fields only for
independent findings without an issue. A late duplicate after selection still
requires fresh issue and PR checks. Defer if the frozen scope no longer fits.

The agent must verify that referenced reports describe the same underlying cause
and retain all origin/contribution evidence in its report and candidate summary.
Runtime identity validation cannot prove semantic equivalence. Ownership and
review-only gates apply to both origins.

`select` replies and `summary` expose `selection_counts` with `total`,
`existing_backlog` and `new_findings`. Repository records store the same counts
for their selection. `summary` exposes the run's `filed_issue_count`, and each
record stores its own. Filing counts cover only new issues filed by this run;
`max_filed_issues` remains independent of repair selection and excludes startup
issues. Counts describe selected work; issue outcomes separately show delivery
or deferral, so selection is never proof of a completed repair.

Choosing what to file under `max_filed_issues` and what to repair under
`max_issues` follows [proportion](proportion.md), as
[Repository Improvement](../skills/repository-improvement/SKILL.md) applies it.

After selection, `{"op":"record-template","repository":"REPO"}` prints a repository's `record` request and saves it as `request_file`; complete that file and send it back with `--request-file`. Every entry the repository requires is already present. Each `null` is a judgment, `fill` names the accepted values, and a `null` left in place is rejected. The values mean:

- `status`: `no-op`, `deferred`, `pr-open` or `merged`. `no-op` means no worthwhile finding at all: every issue is `not-actionable` and `deferred_findings` is empty. A repository with findings left unselected, as in every review-only run that found something, records `deferred` with a `reason` and lists them in `deferred_findings`. Deferred coverage or delivery needs a concrete `reason`.
- `reports`: each persona's nonempty report file inside this run directory. Missing reports can be recorded only as deferred coverage: with none, send `"reports": {}` (or leave the key out), and drop the `null` entries. The launcher hashes those files and checks them again at finish.
- `issues`: `pr-open` for a verified delivery or `deferred` for pending work. A candidate disproved during implementation is `not-actionable` with a concrete `reason` rather than a manufactured fix.
- `issue_backlog`: `pending`, `not-actionable`, or `covered` with the `pr_number` of a currently open PR whose patch covers the issue. Every reason must explain source evidence or the concrete blocker. Non-pending dispositions require the exact reviewed source and all required reports, so a record without them takes `pending` for every entry. Actionable pending backlog keeps an unchanged HEAD selected for repair (`pending-work-only`) without repeating persona reviews or declared checks; held (`consideration` or `blocked`) and covered/disproved issues do not re-select an unchanged repository. These discovery dispositions do not authorize provider issue closure; only the explicit final reconciliation pass may close verified fully redundant issues. Read relevant comments and revalidate against source; matching titles or a PR link alone do not prove coverage.
- `prs`, each with `number`, `expected_head` and selected `issue_ids`. Completed deliveries require fresh provider `draft: false` and are recorded as `delivery_state: "ready-awaiting-release"`. A completed temporary draft is first marked ready with the `command` a `ready-check` reply of `go` prints; `stop` lists what `differs` instead, and `draft` alone means it is already ready. Missing merge authority does not defer this handoff. When final review is explicitly required, include `final_review` with the approved `head`, `approved: true` and report path. The agent remains responsible for real independent review and required test evidence; the runtime verifies the artifact and matching provider head, not the quality or independence of its author.
- A separately reviewed source or consumer companion uses `companion_issue_ids` instead of `issue_ids`, referencing one or more canonical IDs in the globally frozen selection. The fields are mutually exclusive and nonempty. Companions may share canonical IDs, including multiple PRs in one destination, without adding findings or destination-local issue outcomes. The destination must belong to the resolved job and be selected and prepared; its configured persona reports, repair ownership, positive repair allowance, provider repository identity, exact head/base and required final review all remain mandatory. Every primary and companion PR counts toward the global PR ceiling. Record order is independent: finish requires each referenced canonical finding to have a verified primary PR in its origin repository. A companion alone cannot establish delivery or revive a disproved finding.
- To retain an unfinished open PR, use repository `status: "pr-open"` with PR `delivery_state: "deferred-draft"`, a concrete `reason`, and only `deferred` issue outcomes for its `issue_ids`. Provider readback must confirm it is draft. Such entries count against any PR allowance, remain in `awaiting_prs` with their reasons, retain selected findings in `pending`, and finish with deferrals/retry eligibility. Required final approval is not claimed for unfinished drafts. A repository can contain ready and deferred draft PRs, with each selected finding assigned at most once. The launcher never promotes PRs itself.
- A deferred draft companion carries its own `reason` and verified draft state. It retains the canonical finding in its origin repository's pending ledger and marks both origin and destination for retry; it creates no fictitious local finding. Ready and deferred companions remain in their destination's `awaiting_prs` with their canonical relation, exact head, readiness and independent review evidence. Finish rechecks every PR and review artifact. Incomplete runs and legacy entries with unverified readiness require fresh provider/accounting review before completion; prior receipts are recovery evidence.
- If a ready primary is merged while its companion remains unfinished, a later run may record that primary with `delivery_state: "merged-primary"`, `issue_ids`, `number`, `expected_head`, and the usual current-run `final_review` when required. This is historical verification, not a merge performed by this run. Canonical IDs must be a nonempty unique subset of the original primary IDs, with exact head/number matching origin ledger provenance from an earlier ready or verified merged primary; a new read-only individual PR request must prove the configured repository/base, closed and merged state, unchanged head and actual merge commit. Finish repeats that readback and checks the merge commit and review artifact. Missing, closed-unmerged, foreign or changed evidence cannot substitute for a primary. Historical entries require a current companion, count toward the PR ceiling, and remain explicit in the receipt while being excluded from `awaiting_prs`. Repeated companion deferrals preserve the original ready primary provenance on canonical pending work; completing the companion clears that pending item through normal explicit pending accounting.
- `pending_resolutions` starts with every earlier pending ID: give each resolved item its `reason` and move the ID of work still unresolved into `pending`. Coverage failures cannot declare it resolved.
- `deferred_findings` (rejected with `no-op`), containing `{id, summary}` for additional worthwhile findings not selected within this run's allowance. Use globally unique IDs. These do not consume implementation slots merely by being reported, and must not disappear when another finding in the same repository produced a PR.

If provider preparation failed, only deferred coverage with no issue/filing claims is allowed; the receipt stores `issue_snapshot: null` to preserve unknown state separately from a verified empty list. A provider read failure is deferred preparation, never an empty snapshot. Issue changes during a pass make it eligible again; closed issues disappear from the next snapshot rather than becoming invented local pending items.

### Explicit merge delivery

Only a resolved `delivery = "merge"` with `final_review = true` permits the agent
to merge during repair. `pr`, `review` and operational intake retain their existing
boundaries. Acquire repair ownership before any merge, even with an empty finding
selection; positive `max_issues` and any `max_prs` ceiling still apply. A zero new
finding count does not disable delivery of eligible existing PRs, and does not
justify inventing findings. Zero `max_issues` disables repair and merging.

For a selected repair, the PR entry names the pull request and two files in the
run directory:

```json
{"number":12,"expected_head":"FULL_REVIEWED_HEAD","issue_ids":["REPO:issue"],"delivery_state":"merged",
 "test_evidence":"tests.md","final_review":{"head":"FULL_REVIEWED_HEAD","approved":true,"report":"review.md"}}
```

`test_evidence` holds the checks run on that head, their results, and the
current-base and dependency decisions. A companion uses `companion_issue_ids`.
Primary issue outcomes use `status: "merged"`; the repository uses `merged` when
every listed delivery merged, or `pr-open` for a mix of merged and deferred open
deliveries.

Before merging, obtain independent approval of the exact head, run required tests
and verify dependency order. Then send `merge-check` and run only the `command`
of a `go` reply:

```json
{"op":"merge-check","repository":"REPO","number":12,"expected_head":"FULL_REVIEWED_HEAD","issue_ids":["REPO:issue"],"test_evidence":"tests.md","review":"review.md"}
```

`stop` lists what `differs`; a failing or pending required check appears as
`mergeable_state: "blocked"`. Other checks that have not passed are listed in
`verified.checks_not_passed` and do not stop. With an optional `tested_base`, the
default-branch commit the tests ran against, a `go` reply carries a `note` when
that branch has since moved. `record` and finish read the merged PR back and hash
both files.

A completed pre-existing PR from the verified startup open-PR snapshot can use
`delivery_state: "merged-existing"` with the same `final_review`, `test_evidence`
and provider readback, but no issue relation fields. Startup head/base and
repository identity must match. Startup draft state
establishes no readiness requirement: an owned draft can complete the readiness
handoff and merge with the same gates. This path spends the PR allowance, not the new-finding allowance,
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
writes: the checks print a command and the agent runs it. Merge authority does not authorize live deployment, configuration changes
or service operations; the release workflow deploys already merged source under
its own authorization.

PR delivery verifies that each PR is open in the configured provider repository, has the declared head and targets the prepared default branch. Before external writes, the agent must still refresh provider context, verify the push destination, and honor branch ownership. No runtime operation pushes, opens a PR, merges, deploys or changes a schedule.

## Finish and recovery

Every selected repository requires an outcome before `finish`. Missing reports, changed PR heads and unaccounted pending items prevent a clean completion. Unexpected PR changes during review remain eligible for another pass; the launcher may account for its own verified deliveries without treating unrelated provider changes as reviewed.

`completed` and `completed-with-deferrals` are distinct receipts. Open PRs remain open deliveries; only provider-verified merged entries establish merged source. Report coverage gaps and retained pending work honestly. `abort` retains an incomplete receipt and ends its repair ownership. A run left without `finish` or `abort` stays unfinished and keeps its repair ownership. A subsequent new run obtains fresh provider/source state and must reconcile any PRs an unfinished run created rather than blindly repeating writes.

### Graph state

`summary` carries `graph`, the launcher's own check of the code graph client:

- `{"state": "available"}`: the client answered.
- `{"state": "unavailable", "error": "..."}`: the launcher's or client's own error text, with `condition` when the launcher identified a specific cause.
- `{"state": "checking"}`: the probe process has not exited yet. This value never reaches a finished receipt.

A check still running when a repository is recorded counts as `unavailable` for that repository. `summary` reports `graph` per repository, `degraded` and `degraded_reasons`. A degraded run keeps its `completed` or `completed-with-deferrals` status: the mark states that graph-backed evidence was not available. This launcher fact is separate from the reviewer's own `current`/`not-used`/`stale`/`unavailable` judgment in [graph-assisted review](codebase-memory-review.md).

### Unfinished runs: status

The receipt is rewritten after every accepted operation and carries `progress`: the run's `phase` (`review`, `delivery`, `reconciliation` or `finish`) and the one `next` operation it requires, computed only from recorded state. `summary` returns the same two fields.

```sh
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py status --config CONFIG --job JOB [--run-id RUN_ID]
```

`status` reads only. It prints one JSON object and exits: without `--run-id`, every unended current-format run of the job (omitting finished, explicitly aborted, unstarted and retired-format receipts); with `--run-id`, that specific receipt, including finished, aborted, unstarted or retired-format runs. Each current-format entry reports `phase`, `next`, `resumable`, `updated_at` (when its receipt was last written), `state_format`, the `plugin_version` that started the run, repair permission and ownership, declared `deliveries` and recorded `prs`. Any session continues a `resumable` run by sending its `next` operation with `op --run-id`; the run keeps its original selection, records, pinned instructions and observed ledger baseline. A finished run, an explicitly aborted run, a run that never completed startup and a retired-format receipt are not resumable. Nothing records whether another session is still working on an unfinished run: commands from two sessions to one run are serialized, not coordinated.

A later command does not refresh provider state. Use `refresh-prs` and re-verify recorded PR heads before acting on them; `record` and `finish` repeat provider readback as usual. A `reconciliation-snapshot` interrupted before writing its context is the reported `next` operation and completes the same freeze without reacquiring repair ownership.

When the packet includes `previous_incomplete_cycle`, the most recently started run ended without finishing; inspect that receipt before selecting new work. Its recorded claims are recovery evidence, not proof of completed provider effects. Affected repositories are reevaluated; the previous incomplete run does not establish a clean baseline.

Run artifacts, unique fetch refs and selected worktrees are retained in this version. Inspect them for recovery; do not delete active or modified worktrees as routine cleanup. The repository source checkout remains separate from this retained evidence.

## Minimal scheduled prompt

> Use `$repository-review-cycle` to run job `weekly` from `/absolute/repository-review.toml` in scheduled mode. Report the verified outcome.

The scheduler stores cadence through its native scheduling tool. The central file records the intended cadence/time zone and gates scheduled execution; editing that metadata does not itself register or change an app schedule. Validate the job, register/update the app schedule when authorized, and read its returned state back. Installation, a manual preparation check and a completed scheduled review are separate evidence boundaries.

## Targeted operational intake

`review-cycle.py intake --config CONFIG --job JOB --repository OWNER_ID` uses
these same commands, pinned instructions/source, provider snapshots,
filing limits, issue readback and ledger. `OWNER_ID` must be an explicit member
of the resolved job; all job identities are verified first. Only that owner is
prepared; other repository baselines/pending work are preserved. This mode is
for an authorized source operation invoking the
[intake skill](../skills/operational-issue-intake/SKILL.md), not an independent
scheduler invocation. It does not activate the intake job's schedule.

The packet's `required_reports` is `["investigator"]` in intake mode and the
configured personas in manual/scheduled review mode, or the reduced list for an
[outcome-only or pending-only selection](#outcome-only-and-pending-only-selection). The report uses the resolved
investigator role and targets the observed defect; configured personas do not
force a whole-repository audit. The intake packet reports `repair_allowed: false`
and repair permission `report-only`; resolved settings remain visible as
configuration provenance.

Start the run before final investigation or filing; neither waits for repair ownership. Refresh provider
context immediately before a write and again afterward; ask for the record
template after that refresh, since `issue_backlog` accounts for the latest
refreshed snapshot when present, otherwise startup. Record
`filed_issues: [NUMBER]`; each claimed new issue must appear in the read-back snapshot and not have existed at
startup. The combined `max_filed_issues` ceiling applies. The launcher never
writes issues; the agent still enforces semantic deduplication, privacy and
ambiguous-create recovery from [shared issue preparation](issue-preparation.md).

Pending unrelated provider issues can be deferred without investigation. Freeze
an empty implementation selection, retain repair plans as pending/deferred, and
record issue readback plus the investigator report before finishing.


## One post-repair pass

After all repository outcomes are recorded, a repair owner calls `reconciliation-snapshot`.
This ends repair execution and its ownership before provider refresh;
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

For each repository, `{"op":"reconcile-template","repository":"REPO"}` prints and
saves its `reconcile` request with one decision per frozen issue; complete that
file and send it back with `--request-file`. The report must explain current source
and relevant open PR evidence, attempted disproof, partial fixes, useful implementation
improvements, and what remains. Semantic judgments belong to the agent. `body_file`
and `comment_file` are the run-directory files passed to `gh issue edit --body-file`
and `gh issue comment --body-file`. The runtime checks the finite set, report hashes,
current default head/open PR context, and provider readback: state, body and one
comment equal to those files, ignoring surrounding whitespace.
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

- `remaining`: keep the issue open and update its repair plan with the
  implemented/covered portions and the concrete remainder.
- `redundant`: a fully redundant issue, closed with an explanatory comment. The
  canonical issue of a duplicate must be open and its provider URL present in the
  comment. For a fully implemented issue, the current default commit must disprove
  all remaining work. An unmerged proposed PR alone cannot close canonical work.
  Partial overlap never warrants closure.
- `deferred`: preserve unrelated/worthwhile future work or an uncertain write without
  success claims, with a concrete `reason`. Unknown writes require provider inspection before any future
  retry, never blind replay. These dispositions need no new provider write. If source
  or PR context changed, defer affected decisions within the original frozen set;
  do not refreeze or loop. The template of a failed snapshot is already
  `status: "deferred"` with no decisions; supply its `reason` and report. Provider failures may prevent final PR-head
  verification; abort honestly rather than claim verified delivery. Runs with no
  delivered PR can finish with explicit provider-error deferrals and retain retry
  eligibility; they never establish a clean baseline from unknown state.

A `deferred` request status and remaining/deferred decisions keep the repository
eligible and produce deferrals.
Reports and frozen context are rehashed at finish. The successful readback records
capture publication evidence at the inspected context; later issues do not enlarge
this pass. No second repair selection is allowed.

## Issue acceptance contract v1

A selected issue may include
`acceptance_criteria`: objects with `description` and `scope` (`source` or
`outside-authority`), at least one of them `source`. When omitted, the launcher
records the issue `summary` as the single source criterion. A criterion without
an `id` gets its position (`"1"`, `"2"`); the `select` reply returns every
issue's criteria. Derive criteria from the original problem, before choosing a
partial patch.

The record template carries one `completion_assessments` entry per selected
finding, with one criterion entry per criterion ID. An assessment holds the
agent's judgments and file paths relative to the run directory.

The launcher hashes each named file and computes the stored `context`,
`source_status` and `operational_status`; a request that states any of them is
rejected. `review.report` is the primary PR's `final_review` report; give a path
only when no recorded PR carries one. Evidence names the actual
implementation/test or investigation artifacts; narrative reports carry the
criterion-to-evidence reasoning.

Source is complete only when every source
criterion is satisfied. Every unresolved criterion needs evidence, concrete
blocker, alternatives/results, why stopping is justified, and next enabling
condition. The `blocker_kind` label alone proves nothing. Remaining
authorized implementation/debugging/tests or repairable dependency setup requires
continued work, not relabeling as a blocker. `outside-authority` criteria remain
unresolved.

Where final independent review is required, the same patch reviewer approves all
criteria and blocker judgments. The runtime checks identity, coverage and file
hashes, not truth of prose or reviewer independence. PR delivery state never
implies issue completion or closure.

Missing/contradictory/stale assessments reject record. Assessments and current PR
heads/readiness are checked again before reconciliation releases ownership, and
at finish. Rejected requests leave the same selected repair available for correction
before freeze; selection cannot reopen. Blocked source retains pending/retry state
even when a PR was delivered. Outside-authority operational acceptance is recorded
as a separate deferral; it alone does not retry source repair. Document withdrawal
or forbidden operations as unresolved, never passed, and require fresh authority
before considering them again. Abort and
interruption stay incomplete; busy/empty-selection paths require no assessments.

## Correct a pending issue locator

For an owner-supplied or explicitly owner-approved archive-to-current mapping, use `review-cycle.py reconcile-locator --config CONFIG --job JOB --request-file FILE`. Scheduled and unattended runs must not invent or derive mappings. The request contains `repository` (configured alias), `root`, fully qualified `from_url` and `to_url`, current numeric `repository_id`, and `evidence` explaining the mapping.

The command verifies the current repository identity and open/ready issue. It refuses roots carrying `primary_delivery` and target numbers retained by another pending root. It corrects only that root's locator in the current ledger and retains the mapping in `locator_history`; repeating the exact request returns `already-reconciled` without rewriting it. Completed receipts, delivery records, other roots and issue statuses stay unchanged.

This corrects bookkeeping; it does not select, complete or authorize a repair, or reopen an ended run. Verify the corrected root through ordinary selection and issue checks. A subsequent selection uses the current startup issue under `existing_issue_numbers` (for example, `[30]`), even when the ledger retains its historical `new_issue_numbers` field. Resolve verified locator bookkeeping rather than leaving an otherwise authorized repair deferred.
