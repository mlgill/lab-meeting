# lab-meeting

[![tests](https://github.com/mlgill/lab-meeting/actions/workflows/tests.yml/badge.svg)](https://github.com/mlgill/lab-meeting/actions/workflows/tests.yml)

A plugin for Claude Code and Codex with five code review personas and a scripted review cycle. A persona is a skill that reviews a diff or a repository for one kind of problem and reports its findings in a fixed JSON shape. The review cycle runs the personas over the repositories named in one configuration file, by hand or on a schedule, files what they find as GitHub issues, and repairs a bounded number of those issues through pull requests.

## Why "lab-meeting"

At a lab meeting, several people question your work, and each looks for a different kind of problem: one asks about the controls, another about the statistics, a third whether anyone could reproduce the result. You go away, fix what they found, and the group meets again the next week. The personas are the people around the table. The review cycle is the standing meeting: it reconvenes on a schedule, remembers what was left open last time, and limits how much gets fixed between meetings.

## Requirements

| Tool | Version | Used for |
| --- | --- | --- |
| Claude Code or Codex | Claude Code [2.1.292 or later](https://code.claude.com/docs/en/discover-plugins#add-and-install-from-your-shell) for the install command below | The host application that runs the skills. |
| Python | 3.11 or later, as `python3` on `PATH` | Every script. They use only the standard library. |
| [uv](https://docs.astral.sh/uv/) | | Runs each script with `uv run --no-project`; nothing is installed into your Python. |
| Git | 2.29 or later | Checkout verification, and the review cycle's isolated worktrees (`git fetch --no-write-fetch-head` first appeared in 2.29). |
| [GitHub CLI](https://cli.github.com/) (`gh`), signed in | | The review cycle only. The launcher reads repositories, issues, pull requests and check status with `gh api`; the agent uses `gh` to file issues and to open, ready and merge pull requests. |
| Node.js | The author tested with 26.15.0; CI uses the Node that the Ubuntu runner ships and pins no version | Development tests only: `node --test` runs the evaluation harness test. Not needed to use the plugin. |
| `uvx` (installed with uv) | | Optional code graph. The plugin registers an MCP server that runs `codebase-memory-mcp==0.11.0` from the Python package index. Without it, reviews fall back to repository search and state the coverage limit. |

Supported platforms are macOS and Linux; Windows is not supported. The scripts take POSIX file locks through `fcntl`, and the graph launcher refuses any other platform. Nothing in the plugin requires macOS. The plugin is developed and fully tested on macOS. CI runs the test suite on Linux (Ubuntu), where the plugin should run but has had no use beyond the tests.

The plugin depends on no other repository. The scripts declare no third-party Python packages, and the only package fetched at run time is the pinned graph server.

## Install

Claude Code, from your shell:

```sh
claude plugin install lab-meeting --marketplace mlgill/lab-meeting
```

This adds the marketplace defined in [`.claude-plugin/marketplace.json`](.claude-plugin/marketplace.json) and installs the plugin at user scope. Without an SSH key registered with GitHub, Claude Code prints `SSH clone failed, retrying with HTTPS` when it adds a marketplace; this is expected, and the install continues over HTTPS.

Codex:

```sh
codex plugin marketplace add mlgill/lab-meeting
codex plugin add lab-meeting@lab-meeting
```

The first command adds the marketplace defined in [`.agents/plugins/marketplace.json`](.agents/plugins/marketplace.json); the second installs plugin `lab-meeting` from the marketplace of the same name.

Start a new session afterward: both hosts load the skills and the graph server when a session opens. Installing starts no review and activates no schedule.

## Quick start: one persona on a branch

No configuration is needed. In a repository with a feature branch checked out, start a session and ask:

> Use research-code-review to review this branch.

The persona picks the comparison (a range you name, uncommitted changes, the branch's open pull request, or the merge base with the default branch, in that order), tries to disprove each candidate finding, and ends with findings ordered by impact and a JSON block in the diff-review shape defined in the persona's [`SKILL.md`](plugins/lab-meeting/skills/research-code-review/SKILL.md#output). The values below are illustrative:

```json
{"review": "research-code-review",
 "comparison": {"method": "merge-base", "range": "3f2a91c..8b0d4e7"},
 "graph": "current",
 "findings": [{"file": "pipeline/split.py", "line": 42, "severity": "major", "summary": "Test rows are normalized with statistics computed on the full dataset"}]}
```

An empty `findings` list is the expected result for a clean change. A whole-repository audit, which you ask for explicitly, uses the separate [discovery report](plugins/lab-meeting/references/discovery-report.md) shape, which adds `schema_version`, `report_type` and per-finding evidence. A persona reads and reports; it edits nothing unless you also ask for a fix.

`structural-review` is marked for explicit invocation only: name it in your request, or in Claude Code type `/lab-meeting:structural-review`.

## Quick start: a review cycle

The cycle needs a configuration file, an existing clone of each repository whose `origin` is its GitHub URL, and a signed-in `gh`. Save this file at any path you choose; the examples below use `~/.config/lab-meeting/review.toml`. It defines one repository and one job that reviews it and may file up to three issues. `state_dir` and `path` must be absolute: the launcher does not expand `~`. The paths below are Linux examples; on macOS they would start with `/Users/example/`.

```toml
schema_version = 1
machine = "your-hostname"                       # exactly what Python's platform.node() returns
state_dir = "/home/example/.local/state/lab-meeting"

[repositories.demo]
path = "/home/example/code/demo"                 # an existing clone; never created or updated for you
remote = "https://github.com/example/demo.git"  # must equal origin's fetch and push URLs
personas = ["research-code-review", "testing-integration-review"]

[jobs.weekly]
repository = "demo"
scope = "correctness and maintainability of the whole repository"
delivery = "review"
max_filed_issues = 3
selection = "changed-or-pending"
refresh = "remote-default"
```

`selection = "changed-or-pending"` skips the repository on later runs when its source, issues, pull requests, settings and pending work have not changed; `"all"` reviews it every time. `refresh = "remote-default"` reviews the remote's default branch, not your local checkout.

To find the value for `machine`, run:

```sh
python3 -c 'import platform; print(platform.node())'
```

`validate` accepts any string there, but `resolve` fails with "configured identity does not match this host" unless it equals this output.

From a clone of this repository, check the file without running a review:

```sh
uv run --no-project plugins/lab-meeting/scripts/review-run.py validate --config ~/.config/lab-meeting/review.toml
uv run --no-project plugins/lab-meeting/scripts/review-run.py resolve --config ~/.config/lab-meeting/review.toml --job weekly
```

`validate` checks the schema and rejects unknown keys. `resolve` also checks that the path is a Git checkout root, that `machine` matches this computer and that `origin` has exactly the configured URL, then prints the effective settings, each with the configuration key it came from. Neither contacts GitHub.

Then ask the agent:

> Use repository-review-cycle to run job `weekly` from `~/.config/lab-meeting/review.toml` in manual mode.

The agent starts the launcher, `review-cycle.py manual`, which prints a JSON work packet and exits. The packet names the run, the next operation and the reports each repository needs:

```json
{"run_id": "b24c47c3cdaf4bf6a58f323103ff8524", "status": "active", "phase": "review", "next": {"op": "select"},
 "repositories": [{"id": "demo", "selected": true,
                   "required_reports": ["research-code-review", "testing-integration-review"], "...": "..."}],
 "...": "..."}
```

With `gh` signed in, each repository entry also reports `"preparation": "ready"` and the path of a fresh worktree of the remote default branch. Without credentials it reports `"preparation": "deferred"` with the `gh` error, and the run can record only deferred coverage.

The agent then runs each persona in that worktree, files at most three issues after checking for duplicates, and sends each step to the launcher as one `review-cycle.py op` command. It ends with `finish`, which checks that every selected repository has a recorded outcome, and reports the findings, the issues filed and any coverage limits. `review-cycle.py status --config FILE --job weekly` lists unfinished runs and the operation each one needs next.

To run the job on a schedule, add `[jobs.weekly.schedule]` with `enabled = true` and create a scheduled task in your host application whose prompt names the job and scheduled mode. The launcher refuses scheduled mode for a job whose `enabled` is not `true`. The [configuration reference](plugins/lab-meeting/references/review-configuration.md) lists every key.

## The personas

| Persona | Looks for | Use it for |
| --- | --- | --- |
| [`structural-review`](plugins/lab-meeting/skills/structural-review/SKILL.md) | A simpler design that preserves behavior: a change of ownership, state or data flow that removes branches, wrappers, modes or duplicate paths. Strict; runs only when named. | A deep audit of a branch or module you want simplified. |
| [`research-code-review`](plugins/lab-meeting/skills/research-code-review/SKILL.md) | Maintainability risks that are already costly in research code: duplicated pipelines, tangled control flow, piles of exception handling, results that are hard to trust. Does not ask for production polish. | Everyday review of experiment, analysis and data-pipeline code. |
| [`testing-integration-review`](plugins/lab-meeting/skills/testing-integration-review/SKILL.md) | Behavior that can break while the tests pass: installed packages, configuration, CLI and file contracts, interruption and recovery. Also reports tests that pin internals and could be deleted. | Changes to packaging, entry points, configuration, stored state, or the test suite. |
| [`scientific-validity-review`](plugins/lab-meeting/skills/scientific-validity-review/SKILL.md) | Whether the computation supports the stated claim: leakage across the unit of generalization, denominators and exclusions, units, uncertainty, reproducibility. Provisional: not yet calibrated on real scientific repositories. | Code that produces a reported scientific result. |
| [`operational-outcome-review`](plugins/lab-meeting/skills/operational-outcome-review/SKILL.md) | Starts from the records of scheduled runs, not a diff. Groups why runs stopped, failed or asked for a person, traces each cause to code, and asks whether the cause justified the interruption. | Automation that stops or asks for you more than it should. Needs `outcome_sources` in the configuration. |

`structural-review` grades findings as `blocker`, `strong-improvement` or `judgment-call`; the others use `blocker`, `major` or `follow-up`. All five rank by the same [proportion rules](plugins/lab-meeting/references/proportion.md): structural causes of repeated failure first, then defects on paths that run in normal use, then defects that have occurred, and hypothetical edge cases only when their consequence would be serious and irreversible.

Three workflow skills compose the personas:

- [`repository-improvement`](plugins/lab-meeting/skills/repository-improvement/SKILL.md) selects findings to fix within the allowances you give, implements and tests the fixes, and delivers them as far as you authorize: a local patch, a commit, a pull request or a merge.
- [`repository-review-cycle`](plugins/lab-meeting/skills/repository-review-cycle/SKILL.md) runs a configured job through the launcher. The personas review, `repository-improvement` repairs, and the launcher prepares checkouts and records outcomes across runs.
- [`operational-issue-intake`](plugins/lab-meeting/skills/operational-issue-intake/SKILL.md) is called by another automated job that observed a defect. It investigates, checks open issues and pull requests for duplicates, and files an issue with a repair plan. It never repairs.

A persona alone gives findings. A persona with `repository-improvement` gives fixes, with no configuration file. The review cycle combines both over several repositories and keeps state between runs.

## How the review cycle stays bounded

**Allowances** are ceilings, never quotas, and apply once per run across every repository in the job:

| Key | Limits |
| --- | --- |
| `max_issues` | Newly found issues the run may fix. Required for any delivery other than `review`; `0` disables all repair. Repairs of verified issues that were already open when the run started are counted separately. |
| `max_prs` | Distinct pull requests the run may work on, new or existing. Optional; absent means no separate limit. |
| `max_filed_issues` | New issues the run may file. Optional, separate from `max_issues`. |

**Delivery** sets the furthest the run may go: `review` (findings only), `fix` (local changes), `commit`, `pr` or `merge`. The cycle accepts `review`, `pr` and `merge`; `fix` and `commit` are for direct use of `repository-improvement`. `merge` also requires `final_review = true`.

**Isolated checkouts.** The launcher fetches the remote default branch into a ref unique to the run and creates a detached worktree from it under `state_dir`, with Git hooks and submodule recursion turned off. The fetch adds one run-specific ref to your clone; its working tree and branches are not changed. The run also pins a copy of the plugin's instructions, so a release mid-run does not change them.

**One repairer per repository.** Any number of runs may review and file issues at once. Before changing code, a run must acquire repair ownership of the repositories it will change; if another unfinished run holds one, the reply is `busy` and this run finishes as review and issues only.

**Merge only what was reviewed.** A pull request is merged only after an independent reviewer approves its exact head commit and the tests ran on that commit. The launcher's `merge-check` compares the live head, base, mergeability and required checks with that evidence and, when they match, prints `gh pr merge N --repo OWNER/NAME --squash --delete-branch --match-head-commit SHA`, which GitHub refuses if the branch moved. The launcher itself never writes to GitHub; the agent runs the commands it prints.

A run without `finish` is incomplete, never a success. Details: [cycle protocol](plugins/lab-meeting/references/review-cycle.md), [configuration](plugins/lab-meeting/references/review-configuration.md), [issue closure](plugins/lab-meeting/references/issue-closure.md), [delivery contract](plugins/lab-meeting/references/delivery-contract.md).

## Development

Run the checks that CI runs from the repository root:

```sh
uvx ruff@0.17.7 check .
uvx ruff@0.17.7 format --check .
uv run --no-project --python 3.11 python -m unittest discover -s plugins/lab-meeting/tests -v
node --test plugins/lab-meeting/evals/behavior/runner.test.mjs
```

The first two commands lint and check formatting; the last two run the Python and Node test suites. The same commands run on macOS and on Linux.

To run one module, add a pattern to the same command (`-p test_review_run.py`) or run `python -m unittest tests.test_review_run` from `plugins/lab-meeting`.

The Python suite needs Python 3.11, uv and Git 2.29 or later. It builds temporary home directories and local Git repositories, substitutes fake `gh` and `uvx` executables, ignores your global Git configuration, and contacts no provider. The Node test needs Node.js with its built-in test runner; it checks the behavioral evaluation harness against fixed fixtures and runs no model. Evaluations that run real agents are described in [`plugins/lab-meeting/evals/README.md`](plugins/lab-meeting/evals/README.md).

A release changes `version` in both [`.claude-plugin/plugin.json`](plugins/lab-meeting/.claude-plugin/plugin.json) and [`.codex-plugin/plugin.json`](plugins/lab-meeting/.codex-plugin/plugin.json), which a test requires to agree. A pull request that changes files under `plugins/lab-meeting/` adds its user-visible changes under `## Unreleased` at the top of [`CHANGELOG.md`](CHANGELOG.md), and the release bump moves the Unreleased entries under the new version number in the same commit.

## License and origin

This repository is source-available under [CC BY-NC-SA 4.0](LICENSE): you may use, adapt and share it for noncommercial purposes, with attribution, under the same license. It is not open source, because the license forbids commercial use.

The `structural-review` persona and its rubric are adapted from Cursor's MIT-licensed [Thermo-Nuclear Code Quality Review](https://github.com/cursor/plugins/tree/main/cursor-team-kit/skills/thermo-nuclear-code-quality-review) skill; [`THIRD_PARTY_NOTICES.md`](plugins/lab-meeting/THIRD_PARTY_NOTICES.md) reproduces its copyright and permission notice. Until version 0.14.0 the plugin was named `thermonuclear-code-review`, after that persona; the [changelog](CHANGELOG.md) describes the rename.
