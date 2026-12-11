# Changelog

Newest first. Entries before 0.14.0 were moved here from the README; versions without an entry have no written release notes.

## Unreleased

Documentation fixes from a first manual run of the review cycle:

- The cycle skill maps the invocation mode to the start command (`manual` runs a job whose schedule is disabled), says to read personas from `pinned_skill_paths`, states what to do when the host cannot run an assigned model and effort pair (defer the repository unless a replacement is authorized), and says to follow `summary`'s `next` operation after a run that did not repair.
- The record reference says `no-op` means no worthwhile finding at all; a repository with unselected findings records `deferred` with a `reason`. The `record-template` `fill` notes the same. The launcher's validation is unchanged.
- The graph-assisted review reference says the persona's graph state is its own judgment, separate from the launcher's `graph` probe.
- The README Development section shows how to run one test module.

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
