# Changelog

Newest first. Entries before 0.14.0 were moved here from the README; versions without an entry have no written release notes.

## 0.14.16

- Methods Expert now checks the expected outcome independently for consequential, ambiguous changes, tests whether setup actually drives the assertion, and asks which failures a shorter suite still catches.

- Job-wide `review-cycle.py status` now lists only unended current-format runs, omitting finished, explicitly aborted, unstarted, and retired-format receipts; `status --run-id` continues to inspect any specific receipt with its `resumable` state and `not_resumable` reason.

## 0.14.15

- Report retained, lost and newly detected failures, signed changes in test work and paired timing. Add a separate optional Python mutation audit.

- Add the Python `eval` extra and `python -m lab_meeting.eval`, isolated JavaScript and Python source metrics and static JavaScript dependency graphs to the optional evaluation CLI.

- Extend optional synthetic evaluations to test simplification, fault-family reliability and simulated flat versus on-demand reference delivery.

- Aggregate trusted behavior, owner, coverage, seeded fault and reliability evidence with the offline assess command.

- Add an opt-in, dependency-free Node evaluation controller under `tools/eval` for synthetic model-only trials, sealed forecasts and separate offline evidence reports.

- Reviewers now flag business rules that are hard to test in isolation and check which failures would go undetected before recommending that tests or fixtures be removed or combined.

## 0.14.14

- Correct verified pending issue locators after repository recuts without changing completed receipts or held work.
- Distribute the complete plugin on PyPI (`lab-meeting`, zero runtime dependencies, no CLI) with native Claude Code, Codex, and Antigravity installation routes and verification-gated publishing on stable `vX.Y.Z` GitHub releases.
- Decode the plugin root URL with `fileURLToPath` in the behavioral evaluation harness test (`plugins/lab-meeting/evals/behavior/runner.test.mjs`) so it runs from installation paths containing spaces.

## 0.14.13

- Skip repeating persona reviews and declared checks for repositories unchanged since their last complete review: `finish` advances the reviewed fingerprint even when carrying pending findings or backlog forward, unchanged carryover stays selected as `pending-work-only` without persona or check requirements, held (`consideration`/`blocked`) backlog no longer keeps an unchanged repository pending, and `lab-technician` now runs only when a repository is selected for review instead of forcing a sweep on every unchanged run.
- Implementation lines such as `Refs`, `Fixes`, or `Depends on` that name a pull request no longer hold selection, `repair-check`, `ready-check`, or `merge-check`; explicit selected issue numbers, GitHub closing links, and held or unclassified issues still bind.

## 0.14.12

- Review jobs can share approved model profiles across hosts and pin the configured provider, model and effort through resume. Existing literal model policies still work without a registry.

## 0.14.11
- Architecture rotation `finish` now credits verified boundary snapshots and coverage even when group members carry forward unselected open backlog, newly filed issues, or remaining reconciliation work, while still deferring on missing snapshots or reports, head drift, failed declared checks, finish-time provider errors, or failed filing reservations.

## 0.14.10
- The Computational Scientist can check library behavior against the scientific claim, with linked examples for chemistry, protein structure and ML, genomics and expression analyses.

## 0.14.9
- Rotate related repositories through full-source architecture reviews with evidence in the shared ledger and separate filing and repair limits.

- Support `antigravity` as a host application identifier (`--host-application antigravity`, `REVIEW_CYCLE_HOST_APPLICATION=antigravity`, and `model_policy.hosts.antigravity`) and document Antigravity in `references/assistant-adapters.md` and the configuration, cycle, graph, and README guides.

## 0.14.8

- Keep upstream issue numbers in dependency release notes separate from local repair requests.

## 0.14.7

- Scheduled reviews check GitHub issue status before repair and PR delivery. Only `ready` work is eligible. Jobs leave `consideration` and `blocked` issues alone and report missing or conflicting status labels. Intake verifies the status of new filings.

## 0.14.6

- Meet the six reviewers. The new Lab Technician follows design decisions across revisions and checks for conflicting implementations and obsolete paths. Existing skill names still work.
- The Research Scientist can ask an independent reader to explain code without its comments. The Principal Investigator can use Python source analysis to find dense expressions and groups of methods that work on separate state.
- A job can choose reviewers for individual repositories without changing other jobs that review the same code.

## 0.14.5

- A declared check whose directory or identity file no longer exists no longer blocks the whole review cycle. The affected repository is recorded as deferred and retried next time, and the other repositories finish normally.

## 0.14.4

- Reviews can reconcile inherited deliveries completed by another owner with `settle-deliveries`. The launcher checks the external completion report and current merged PR, retires only fully verified obligations from active retries, and preserves separate external evidence in exports without rewriting history or inventing merge approval.

## 0.14.3

- Antigravity support: the plugin carries `.antigravity-plugin/plugin.json` and `mcp_config.json`, so `agy plugin install` on a checkout of `plugins/lab-meeting` loads the skills and the graph server without conversion. `mcp_config.json` starts the same launcher with the same tool profile as `.mcp.json`, with `${PLUGIN_ROOT}` in place of `${CLAUDE_PLUGIN_ROOT}`; tests require the three hosts' manifests and launch commands to agree. Antigravity limits a tool name to 64 characters including the prefix `mcp_lab-meeting_codebase-memory-mcp_`, which leaves 28 for the tool's own name; the longest current name has 20.
- The source repository has `tools/graph-pin-check.py`, which checks a candidate graph package pin against the launcher before the pin changes: it starts the candidate under a temporary HOME, apart from any daemon that sessions share, and requires the MCP handshake, the analysis-profile tools, the runtime file layout and refusal text the launcher assumes, and an index and query of a small repository. The launcher tests read the pin from the launcher instead of repeating the version. The runtime reference records that a client does not start while a daemon of a different version is running.
- The graph server pin moves from codebase-memory-mcp 0.11.0 to 0.13.0. A session started after the update has no graph until every session that still uses the older daemon has closed, because a client does not start beside a daemon of another version.

## 0.14.2

- A review that has finished its work no longer aborts when the operating system refuses to stop the leftover graph probe at the end of the run. The run finishes with its recorded outcome, and the graph state is recorded as `unavailable` with the refusal message in the error field. Before, `finish` ended with an error although every repository had a recorded outcome.

## 0.14.1

These changes were first listed under 0.14.0; they landed after the 0.14.0 version bump.

- The launcher refuses a request that lacks a field its operation requires or gives one the wrong JSON type, and the error names every such field (for example `record request is missing: reports, issues`). Before, a missing field answered with a bare key name such as `'repository'`, and a wrongly typed field answered with a Python error message. A malformed entry inside an array also answers with a JSON error instead of a traceback.
- After an unfinished run, the repositories whose baseline that run wrote are reviewed again on the next start without the launcher editing the ledger it read. A clean run that follows an aborted run that recorded a PR now finishes `completed` and leaves no retry mark; before, it finished `completed-with-deferrals` and marked the repository for retry.
- Documentation fixes from a first manual run of the review cycle: the cycle skill maps the invocation mode to the start command, says where to read the final graph state and which model pair to verify, and what to do when the host cannot run it; the record reference says `no-op` excludes deferred findings and what a deferred record without reports contains; the README shows how to run one test module; the test modules load by file path and by `python -m unittest tests.MODULE`.
- Documentation fixes from a third manual run: the cycle skill names the source of each command placeholder, says that a cycle's persona report uses the discovery shape (the four diff-review persona skills now agree), how to verify a model and effort pair (the host establishes it; a pair the host does not show is recorded as unconfirmed, not deferred), and how a review-only run handles tests (declared checks, installation authority, reporting tests not run); the graph reference says where indexing writes its cache.
- `status` for a job whose state directory does not exist yet, as on its first run, prints an empty run list and exits 0, as it does for an empty state directory. Before, it exited 2 with `state_dir has no recorded runs`. `status --run-id` still fails when the job has no recorded runs, and a state directory with the wrong owner or mode is still refused.
- The background graph probe starts in its own session, so it still reports under a host that kills a tool command's whole process group when the command returns. Before, such a host killed the probe and the run was recorded as degraded with the graph unavailable. At the end of a run, a probe that has not exited is stopped together with the client processes it started.
- The configuration reference says the launcher requires `state_dir` to be owned by the user with mode 0700, and the graph reference adds two locations that graph work writes to: the pinned client's runtime cache and uv's data directory.
- The review-cycle instructions say where the pinned reference files sit: beside the pinned skills that the run packet lists, where the skills' relative links reach them.
- Instruction wording written for the author's own setup (a configuration path, job names, a model name, a workflow the plugin does not ship) is rewritten to hold for any user. Rules, steps, commands and field names are unchanged.

## 0.14.0

Breaking changes:

- The plugin is renamed from `thermonuclear-code-review` to `lab-meeting`, and its source moved from `plugins/thermonuclear-code-review/` to `plugins/lab-meeting/`. Remove the old installation and install `lab-meeting` as the [README](README.md#install) describes.
- The persona value `thermonuclear-code-review` in review configuration is now `structural-review`. Configuration that still names the old value fails validation; change it in every `personas` list and every `model_policy` `personas` table.

Other changes:

- The display name shown by both hosts changes from `Code Quality Reviews` to `Lab Meeting`.
- The repository is licensed under CC BY-NC-SA 4.0, and the plugin directory carries its own copy of the license.
- `plugins/lab-meeting/THIRD_PARTY_NOTICES.md` reproduces the MIT notice of the Cursor skill that `structural-review` is adapted from.
- The plugin installs from this repository's own marketplace manifests, `.claude-plugin/marketplace.json` and `.agents/plugins/marketplace.json`, instead of a separate catalog.
- Release notes moved from the README to this file.

## 0.13.0

Adds the `operational-outcome-review` persona, which starts from declared run records and judges recurring stops against a priorities document, records the host application of each run, and accepts per-host model assignments.

## 0.12.0

Makes interrupted review cycles resumable and records graph availability. Each receipt carries the run's phase and next operation; `status` reports unfinished runs and one can be continued by run id in a new process ([status](plugins/lab-meeting/references/review-cycle.md#unfinished-runs-status)). Every run probes the code graph through the launcher's `launcher-preflight` and records the result per repository; an unavailable graph marks the run degraded ([graph state](plugins/lab-meeting/references/review-cycle.md#graph-state)). The launcher names leftover runtime records of a dead daemon and an unwritable runtime directory. The review fingerprint no longer includes the plugin revision, so a release alone does not reselect unchanged repositories.

## 0.11.4

Adds opt-in declared setup/check execution. The launcher runs the authorized repository commands in its isolated checkout and retains structured, hash-bound outcomes. Recording and finish reject missing or stale check evidence; the summary distinguishes failed setup, failed tests and evidenced prohibitions. Consumer configuration owns command choices and setup authority.

## 0.11.3

Rejects reuse of finalized delivery labels for a different PR before recording and finish. An explicit hash-bound label correction can recover an already finalized recurrence collision while preserving both original receipts, PR identities, approval evidence and separate downstream obligations.

## 0.11.1

Adds a shared [bounded closure contract](plugins/lab-meeting/references/issue-closure.md): verified repairs receive a finite provider disposition after required delivery, while ordinary future monitoring remains nonblocking. Concrete unfinished work and immutable source assessments retain their existing protections. The [decision cases](plugins/lab-meeting/evals/closure-decisions.md) exercise that distinction independently of runtime fixture tests.

## 0.10.0

Extends the testing/integration reviewer with proportional analysis of durable transitions, interruption, recovery and supported entrypoint authority. Adds the delivery handoff contract, a generic cross-repository intake fixture using the real resolver, provider parser and resident with controlled external transport, and a runnable behavioral calibration harness. Consumer-owned integration tests keep private composition outside this source package.

## 0.9.2

The plugin's source moved into this repository with its relevant Git history. Runtime behavior, the graph package pin, configuration names and state locations did not change.
