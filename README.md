# Thermonuclear code review

Private source repository for the `thermonuclear-code-review` plugin for Codex and Claude Code. It provides five review personas, bounded implementation instructions, operational issue intake, and scripted repository review cycles.

The source package remains at [`plugins/thermonuclear-code-review/`](plugins/thermonuclear-code-review/) so native marketplace `git-subdir` installs use the same layout in both hosts. The [distribution catalog](https://github.com/mlgill/mlgill-agent-plugins) owns the catalog and the existing `thermonuclear-code-review@mlgill-agent-plugins` installation identity; this repository owns the plugin source and releases. Authenticated Git access must reach both private repositories.

## Install

Use a host version that supports `git-subdir` marketplace sources:

```sh
codex plugin marketplace add mlgill/mlgill-agent-plugins --ref main
codex plugin add thermonuclear-code-review@mlgill-agent-plugins

claude plugin marketplace add mlgill/mlgill-agent-plugins
claude plugin install thermonuclear-code-review@mlgill-agent-plugins
```

Marketplace releases pin an exact source commit. Building or testing this checkout does not update installed plugins or a running MCP process. Updating an installation and configuring a schedule are separate, explicit operations.

## Workflows

### Review personas under development

The five review personas are implemented, with three newer areas still being developed and calibrated:

| Persona | Focus | Development status |
| --- | --- | --- |
| [`testing-integration-review`](plugins/thermonuclear-code-review/skills/testing-integration-review/SKILL.md) | Test coverage across repository boundaries, durable state, interruption/recovery and supported entrypoints. | Lifecycle guidance and the evaluation harness are implemented. Initial synthetic trials passed; broader real-repository calibration remains open. |
| [`scientific-validity-review`](plugins/thermonuclear-code-review/skills/scientific-validity-review/SKILL.md) | Whether data selection, splits, metrics, uncertainty and experimental design support the stated scientific claims. | Provisional. Calibration on real scientific repositories with appropriate domain review is still pending. |
| [`operational-outcome-review`](plugins/thermonuclear-code-review/skills/operational-outcome-review/SKILL.md) | Why scheduled automation stops, fails or needs a person, starting from declared run records and read-only audit commands instead of a diff. | Instructions, configuration schema and one synthetic fixture are implemented. No model trial has been executed. |

`research-code-review` and `thermonuclear-code-review` provide the existing pragmatic and strict structural review perspectives. See the [calibration protocol](plugins/thermonuclear-code-review/evals/calibration-protocol.md) and [executed trial results](plugins/thermonuclear-code-review/evals/behavior/results-2026-10-25.md) for what has been evaluated and what remains unverified.

### Available workflows

- [`research-code-review`](plugins/thermonuclear-code-review/skills/research-code-review/SKILL.md): pragmatic maintainability review for research and experiment code.
- [`thermonuclear-code-review`](plugins/thermonuclear-code-review/skills/thermonuclear-code-review/SKILL.md): strict structural review, invoked explicitly by name or slash command.
- [`testing-integration-review`](plugins/thermonuclear-code-review/skills/testing-integration-review/SKILL.md): meaningful test protection across installed artifacts, configuration, transport and recovery.
- [`scientific-validity-review`](plugins/thermonuclear-code-review/skills/scientific-validity-review/SKILL.md): claim scope, data selection, splitting, metrics and uncertainty. Scientific calibration remains provisional.
- [`operational-outcome-review`](plugins/thermonuclear-code-review/skills/operational-outcome-review/SKILL.md): recurring stops and requests for a person, judged against a configured priorities document.
- [`repository-improvement`](plugins/thermonuclear-code-review/skills/repository-improvement/SKILL.md): select, implement, test and deliver authorized findings within supplied allowances.
- [`repository-review-cycle`](plugins/thermonuclear-code-review/skills/repository-review-cycle/SKILL.md): named jobs with pinned instructions, isolated worktrees and recorded delivery outcomes.
- [`operational-issue-intake`](plugins/thermonuclear-code-review/skills/operational-issue-intake/SKILL.md): investigate, deduplicate and file sanitized issues with repair plans. Intake remains report-only, including with stale repair-enabled settings.

Review-only requests stop at findings. Implementation, provider changes, PRs, merges and deployment require the corresponding authorization. Merges require independent review and exact-head verification. Schedules name configured jobs; installation does not activate a schedule.

Both hosts use one explicitly selected [review configuration](plugins/thermonuclear-code-review/references/review-configuration.md), conventionally `~/.config/mlgill-agent-plugins/repository-review.toml`. Existing configuration and state paths are unchanged. The package ships no personal repository targets, active schedules or example allowances as defaults. See the [cycle protocol](plugins/thermonuclear-code-review/references/review-cycle.md), [run records](plugins/thermonuclear-code-review/references/review-run-record.md) and [composition scenarios](plugins/thermonuclear-code-review/evals/composition-scenarios.md).

Review and investigation can proceed concurrently; repairs require exclusive ownership of their explicitly requested repositories. Repairs of disjoint repositories run concurrently. Busy repair requests become issue-only runs. A repair ends with one frozen, source-backed issue reconciliation pass, and partial work stays open. Multi-repository jobs share one new-finding allowance; verified startup backlog repairs are counted separately. Model/effort policy records per-field provenance, and issue filing has a separate ceiling. Explicit invocation overrides affect that run only. Manual and scheduled invocations reuse the same unchanged-review baseline; symptom-only intake remains separate from full review. Disabled scheduled jobs remain inactive; a manual test does not establish a completed scheduled run.

The [comparison boundary](plugins/thermonuclear-code-review/references/review-boundary.md) resolves an explicit range, working tree, PR base or merge base in that order. Reviewers inspect neighboring code, distinguish existing debt from regressions, and budget effort on large changes. [Python and uv guidance](plugins/thermonuclear-code-review/references/python-uv.md) applies to Python projects. Diff reviews emit a machine-readable findings block with the comparison, graph coverage and located findings. Research, testing and scientific severities are `blocker`, `major` and `follow-up`; structural severities are `blocker`, `strong-improvement` and `judgment-call`. Clean reviews produce an empty findings list. Explicit repository discovery uses a separate [snapshot report](plugins/thermonuclear-code-review/references/discovery-report.md).

The shared [code graph launcher](plugins/thermonuclear-code-review/scripts/code-graph.py) pins `codebase-memory-mcp==0.11.0` and uses the read-only `analysis` profile for both host frontends. Python 3.9+ and `uvx` are required for the graph launcher on macOS or Linux; configuration and cycle scripts require Python 3.11+. The graph runtime stays at `HOME/.local/state/cbm`. Read the [runtime policy](plugins/thermonuclear-code-review/references/graph-runtime.md) before migrating an older runtime. Reviews can use repository search when the graph is unavailable and must disclose the coverage limit.

The graph supports caller, impact and near-duplicate investigation; indexing writes to the local codebase-memory cache. See the [graph-assisted review procedure](plugins/thermonuclear-code-review/references/codebase-memory-review.md). Resident cycles require newline-framed records, full report artifacts and explicit record/finish acknowledgments. EOF or interruption remains incomplete.

## Development and verification

The [versioned delivery contract](plugins/thermonuclear-code-review/references/delivery-contract.md) exports hash-bound resident evidence and required companion relationships for downstream release consumers. Source merge, installed verification and active-runtime verification remain separate.

Version 0.11.3 rejects reuse of finalized delivery labels for a different PR before
recording and finish. An explicit hash-bound label correction can recover an
already finalized recurrence collision while preserving both original receipts,
PR identities, approval evidence and separate downstream obligations.

Version 0.11.4 adds opt-in declared setup/check execution. The resident runs the
authorized repository commands in its isolated checkout and retains structured,
hash-bound outcomes. Recording and finish reject missing or stale check evidence;
the summary distinguishes failed setup, failed tests and evidenced prohibitions.
Consumer configuration owns command choices and setup authority.

Version 0.13.0 adds the `operational-outcome-review` persona, which starts from
declared run records and judges recurring stops against a priorities document,
records the host application of each run, and accepts per-host model assignments.

Version 0.12.0 makes interrupted review cycles resumable and records graph
availability. Each receipt carries the run's phase and next operation; `status`
reports unfinished runs and `resume` continues one by run id in a new process
([status and resume](plugins/thermonuclear-code-review/references/review-cycle.md#interrupted-runs-status-and-resume)).
Every run probes the code graph through the launcher's `launcher-preflight` and
records the result per repository; an unavailable graph marks the run degraded
([graph state](plugins/thermonuclear-code-review/references/review-cycle.md#graph-state)).
The launcher names leftover runtime records of a dead daemon and an unwritable
runtime directory. The review fingerprint no longer includes the plugin
revision, so a release alone does not reselect unchanged repositories.

Version 0.11.1 adds a shared [bounded closure contract](plugins/thermonuclear-code-review/references/issue-closure.md):
verified repairs receive a finite provider disposition after required delivery,
while ordinary future monitoring remains nonblocking. Concrete unfinished work
and immutable source assessments retain their existing protections. The
[decision cases](plugins/thermonuclear-code-review/evals/closure-decisions.md)
exercise that distinction independently of runtime fixture tests.

Version 0.10.0 extends the existing testing/integration reviewer with proportional analysis of durable transitions, interruption, recovery and supported entrypoint authority. It adds the delivery handoff contract, a generic cross-repository intake fixture using the real resolver/provider parser/resident with controlled external transport, and a runnable behavioral calibration harness. Consumer-owned integration tests keep private composition outside this source package.

The [October 25 calibration results](plugins/thermonuclear-code-review/evals/behavior/results-2026-10-25.md) record twelve independently adjudicated trials across six matched cases. Both baseline and candidate passed every included case; this small synthetic sample establishes no effectiveness uplift or unattended reliability. Deterministic tests, source merges, installation and active-runtime verification remain separate evidence.

From the repository root, run the complete dependency-free suite with Python 3.11+:

```sh
uv run --no-project --python 3.11 python -m unittest discover -s plugins/thermonuclear-code-review/tests -v
uv run --no-project --python 3.11 python -m unittest discover -s tests -v
```

The plugin suite uses temporary homes, local Git fixtures and substituted provider/`uvx` executables. It checks launcher stdio, host configuration, package-local paths, configuration resolution, concurrency, resident framing and lifecycle outcomes without contacting a provider or starting the real graph daemon. It also runs from a relocated copy containing only the plugin directory. The separate repository suite checks the source README links. No package installation into the system interpreter is required.

`scripts/test-intake-boundary.py --handoffs ABS_PACKET_JSON --review-root ABS_PLUGIN_ROOT`
is the generic version-1 consumer test interface. A packet explicitly supplies
`interface_version: 1` and `handoffs`, each with `entrypoint`, `job`, `repository`,
`remote` and actual instruction `policy`. Consumer tests own extraction and negative
controls for their real instruction/configuration bindings. The fixture runs the
selected package's real resolver, provider parser and resident report-only lifecycle
using temporary Git repositories. Only outbound Git transport and GitHub responses
are substituted. It checks known-issue disposition, independent closeout and
repair/schema/remote/route rejection; it does not establish agent adherence or
authorize operational effects. Explicit package roots allow one harness to test
released and candidate revisions without claiming support for every historical release.

Safe CLI checks only display help:

```sh
uv run --no-project plugins/thermonuclear-code-review/scripts/review-run.py --help
uv run --no-project plugins/thermonuclear-code-review/scripts/review-cycle.py --help
```

The [eval guide](plugins/thermonuclear-code-review/evals/README.md) covers behavioral evaluations. Those run agents and may index disposable fixtures; they are separate from the unit suite. The [calibration protocol](plugins/thermonuclear-code-review/evals/calibration-protocol.md) and [2026-10-17 pilot](plugins/thermonuclear-code-review/evals/pilot-2026-10-17.md) retain their historical provenance and limitations.

For a release, update both `.codex-plugin/plugin.json` and `.claude-plugin/plugin.json`, run the suite, review the exact source head, then update both marketplace pins to the same immutable commit. Validate installation in isolated host homes before any explicitly authorized live upgrade. Review-routing configuration, service deployment and scheduling remain separate operations.

## Source history

Version 0.9.2 extracts this package from `a private archive repository` at source commit `5348a39893f136baa4065c7ce7285760d33321d7`, preserving the relevant Git history under its original `plugins/thermonuclear-code-review/` path. The filtered baseline is `56c5a55878a3546da84fc0b833e536b82daab2ae`; filtering rewrites commit IDs. Runtime behavior, the graph package pin, configuration names and state locations are unchanged. Historical evaluation links and commit IDs still identify their original repositories.
