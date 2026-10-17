# Scripted review lifecycle

Use the [cycle skill](../skills/repository-review-cycle/SKILL.md) for a named job. Keep repositories, personas, scope, shared allowances, state directory and schedule intent in the [central configuration](review-configuration.md). The app scheduler only starts the skill; this launcher does not register schedules or run a model.

## Start and inspect

```sh
uv run --no-project /absolute/plugin/root/scripts/review-cycle.py manual --config /absolute/repository-review.toml --job weekly
```

Use `scheduled` only on a scheduler-fired turn with that job explicitly enabled. Keep the process's stdin open. The first response identifies the run directory, receipt, pinned instruction paths, resolved settings and selected repository worktrees. Read the issue-context and PR-context artifacts for the repository being reviewed rather than dumping every PR body into the conversation.

With Codex terminal tools, start `exec_command` with `tty: true` and retain its returned session ID. Use `write_stdin` to collect the initial response and send each newline-terminated JSON request. A short output-yield interval is not an execution timeout. A client that cannot maintain interactive stdin cannot run this resident workflow; report that capability gap rather than substituting disconnected invocations. Direct reviewer skills remain usable independently.

Before its initial response, the launcher switches terminal stdin to noncanonical, non-echoing machine input so long JSON records bypass terminal keyboard-editing limits. It preserves terminal signal handling and restores the original settings on normal exit, abort, EOF, setup failure or interruption. Terminal setup failure ends the run with an error; it never falls back to a size-limited input mode. Pipe stdin receives no terminal changes.

The launcher verifies all local machine, checkout and fetch/push identities before any network access. It resolves each remote's advertised default branch and exact commit, fetches into a unique run ref, obtains open PRs and open issue descriptions/comments, and prepares a detached worktree only when review is needed. It preserves the source branch, index, tracked edits and untracked files. Checkout hooks and recursive submodule setup are disabled for preparation. Repository installation and tests remain deliberate agent actions under that repository's instructions.

The private state directory cannot overlap a configured source checkout. One OS lock prevents overlapping cycles using that directory. Instruction/configuration snapshots and hashes make the receipt reproducible. Completed baselines compare source, configured review policy, plugin revision, PR identities and issue content; failed or interrupted runs cannot establish a clean baseline. Deferred work remains eligible. PRs awaiting human review do not force repeated review while unchanged.

## Resident protocol

Send one JSON object per stdin line and inspect each reply. Requests may span multiple writes, including UTF-8 character boundaries, but each complete request must end with a newline. An unterminated tail at EOF is rejected before dispatch, even if it contains valid JSON; EOF or interruption leaves the run incomplete. Preserve full report artifacts and wait for the record and finish acknowledgments before reporting success. The operation key is `op`.

| Operation | Purpose |
| --- | --- |
| `{"op":"summary"}` | Inspect the compact work packet and current outcomes. |
| `{"op":"refresh-prs","repository":"REPO"}` | Refresh PR and issue provider context before implementation or publication. |
| `{"op":"select","issues":[{"id":"REPO:issue","repository":"REPO","summary":"Concrete failure"}]}` | Freeze one combined selection before implementation; the issue ceiling is global. |
| `{"op":"record",...}` | Record one repository's reviewed/deferred outcome, reports, issue dispositions and PR evidence. |
| `{"op":"finish"}` | Verify completeness, persist eligible baselines, record the outcome and release the lock. |
| `{"op":"abort"}` | Preserve incomplete-run evidence and release the lock. |

Use an explicit empty selection when no implementation is warranted. Review-only delivery allows no implementation selection and needs no fix allowance. A rejected operation returns an error and keeps the resident run available for a corrected request; it does not silently accept a partial result.

A repository record identifies:

- `repository` and `status` (`no-op`, `deferred`, or `pr-open`). Deferred coverage or delivery needs a concrete `reason`.
- `reviewed_head`, exactly matching the prepared source, and `reports`, mapping every configured persona to its nonempty report file inside this run directory. Missing reports can be recorded only as deferred coverage. The launcher hashes those files and checks them again at finish.
- `issues`, accounting for every selected issue in that repository. Use `{"id":"REPO:issue","status":"pr-open"}` for a verified delivery or `{"id":"REPO:issue","status":"deferred"}` for pending work. A candidate disproved during implementation uses `{"id":"REPO:issue","status":"not-actionable","reason":"Concrete disproof"}` rather than a manufactured fix.
- `issue_backlog`, one entry for every open issue in the reviewed snapshot: `{number, status, reason}` with status `pending` or `not-actionable`, or `{number, status: "covered", reason, pr_number}` for a currently open PR whose patch covers the issue. Every reason must explain source evidence or the concrete blocker. Non-pending dispositions require the exact reviewed source and all persona reports. Pending backlog keeps unchanged HEAD eligible; covered/disproved issues need not repeat while source/provider state is unchanged. These dispositions never close provider issues. Read relevant comments and revalidate against source; matching titles or a PR link alone do not prove coverage.
- `prs`, each with `number`, `expected_head` and selected `issue_ids`. When final review is explicitly required, include `final_review` with the approved `head`, `approved: true` and report path. The agent remains responsible for real independent review; the runtime verifies the artifact and matching provider head, not the quality or independence of its author.
- `pending`, listing prior pending IDs still unresolved, and `pending_resolutions`, containing `{id, reason}` for each resolved prior item. These must account for all earlier pending work. Coverage failures cannot declare it resolved.
- `deferred_findings`, containing `{id, summary}` for additional worthwhile findings not selected within this run's allowance. Use globally unique IDs. These do not consume implementation slots merely by being reported, and must not disappear when another finding in the same repository produced a PR.

`issue_backlog` and `filed_issues` are always explicit, including empty arrays. The backlog list must account for the complete reviewed snapshot. If provider preparation failed, only deferred coverage with no issue/filing claims is allowed; the receipt stores `issue_snapshot: null` to preserve unknown state separately from a verified empty list. A provider read failure is deferred preparation, never an empty snapshot. Issue changes during a pass make it eligible again; closed issues disappear from the next snapshot rather than becoming invented local pending items.

Always include the list/map fields that apply, including explicit empty arrays. For a clean reviewed repository without prior pending work:

```json
{"op":"record","repository":"REPO","status":"no-op","reviewed_head":"FULL_SOURCE_SHA","reports":{"testing-integration-review":"reports/REPO-integration.md"},"issues":[],"prs":[],"pending":[],"pending_resolutions":[],"deferred_findings":[],"issue_backlog":[],"filed_issues":[]}
```

Use the actual configured persona set, not the illustrative one above. PR delivery verifies that each PR is open in the configured provider repository, has the declared head and targets the prepared default branch. Before external writes, the agent must still refresh provider context, verify the push destination, and honor branch ownership. No runtime operation pushes, opens a PR, merges, deploys or changes a schedule.

## Finish and recovery

Every selected repository requires an outcome before `finish`. Missing reports, changed PR heads and unaccounted pending items prevent a clean completion. Unexpected PR changes during review remain eligible for another pass; the launcher may account for its own verified deliveries without treating unrelated provider changes as reviewed.

`completed` and `completed-with-deferrals` are distinct receipts. Open PRs are delivered for human review, not merged changes. Report coverage gaps and retained pending work honestly. EOF, interruption and `abort` retain an incomplete receipt and release the run lock. A subsequent run obtains fresh provider/source state and must reconcile any PRs created before an interruption rather than blindly repeating writes.

When the packet includes `previous_incomplete_cycle`, inspect that receipt before selecting new work. Its recorded claims are recovery evidence, not proof of completed provider effects. Affected repositories are reevaluated; the previous incomplete run does not establish a clean baseline.

Run artifacts, unique fetch refs and selected worktrees are retained in this version. Inspect them for recovery; do not delete active or modified worktrees as routine cleanup. The repository source checkout remains separate from this retained evidence.

## Minimal scheduled prompt

> Use `$repository-review-cycle` to run job `weekly` from `/absolute/repository-review.toml` in scheduled mode. Report the verified outcome.

The scheduler stores cadence through its native scheduling tool. The central file records the intended cadence/time zone and gates scheduled execution; editing that metadata does not itself register or change an app schedule. Validate the job, register/update the app schedule when authorized, and read its returned state back. Installation, a manual preparation check and a completed scheduled review are separate evidence boundaries.

## Targeted operational intake

`review-cycle.py intake --config CONFIG --job JOB --repository OWNER_ID` uses
this same resident protocol, lock, pinned instructions/source, provider snapshots,
selection limits, PR readback and ledger. `OWNER_ID` must be an explicit member
of the resolved job; all job identities are verified first. Only that owner is
prepared; other repository baselines/pending work are preserved. This mode is
for an authorized source operation invoking the
[intake skill](../skills/operational-issue-intake/SKILL.md), not an independent
scheduler invocation. It does not activate the intake job's schedule.

The packet's `required_reports` is `["investigator"]` in intake mode and the
configured personas in manual/scheduled review mode. The report uses the resolved
investigator role and targets the observed defect; configured personas do not
force a whole-repository audit. PR delivery requires explicit independent final
review and reviewer/implementer roles. Both modes keep the same issue/PR caps.

Acquire the cycle lock before final investigation or filing. Refresh provider
context immediately before a write and again afterward. `issue_backlog` accounts
for the latest refreshed snapshot when present, otherwise startup. Record
`filed_issues: [NUMBER]` (explicit empty list for no filings in either entry path); each
claimed new issue must appear in the read-back snapshot and not have existed at
startup. The combined `max_filed_issues` ceiling applies. The launcher never
writes issues; the agent still enforces semantic deduplication, privacy and
ambiguous-create recovery from [shared issue preparation](issue-preparation.md).

Pending unrelated provider issues can be deferred without investigation. A
selected clear defect can reach an independently reviewed repair PR. Record and
finish before the source invocation closes out; intake never changes its active
runtime, replays its operations, merges, deploys or closes provider issues.
