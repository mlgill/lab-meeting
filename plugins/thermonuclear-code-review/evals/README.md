# Eval suite for thermonuclear-code-review

The dependency-free [lifecycle trial harness](behavior/README.md) also supports
paired source snapshots, clean controls and local executor simulations. It freezes
reports and action evidence before independent adjudication and matched comparison.
Its deterministic Node tests are separate from actual model trials.
The [October 25 results](behavior/results-2026-10-25.md) record twelve executed,
independently adjudicated trials and their limits; both instruction arms passed.

Behavioral evals for the two review skills in this plugin, run with
`claude plugin eval`. Each case builds a small Python repository with a seeded
problem (or none, for controls), asks for a review, and grades whether the
review found the problem at the right place and at the right severity.

Format reference: <https://code.claude.com/docs/en/plugin-evals>.

## Layout

```text
evals/
├── README.md
├── .gitignore                    # ignores results/
├── <case>/
│   ├── case.yaml                 # name, description, expected_outcome, context.scaffold_script
│   ├── prompt.md                 # frontmatter: tags, max_turns, timeout_seconds, allowed_tools; body: the prompt
│   ├── scaffold.sh               # builds the fixture git repository in the run's workspace
│   └── graders/*.md              # one grader per file
└── results/                      # written by each run; not committed
```

No `mocks/` directory exists. With the default `--mocks record`, the
`codebase-memory-mcp` server is therefore not started, and the graph is
unavailable to the agent. To exercise the graph path, start the real server
(see below).

## How each fixture is built

Every `scaffold.sh` runs in the empty run workspace (only with `--scaffold`),
then:

1. `git init -b main`, sets a local fixture identity, and commits a clean
   `base` state on `main`;
2. checks out a `feature/...` branch from `main`;
3. commits the `change` that introduces the seeded problem;
4. indexes the fixture with
   `python3 <absolute-plugin-root>/scripts/code-graph.py cli index_repository --repo-path <repo root>`,
   through the shared `index-fixture.sh` helper. The launcher owns the single
   package pin and persistent runtime policy used by both host frontends. If
   Python, `uvx`, or a safe runtime is unavailable, or indexing fails, the script
   prints a warning to stderr and still exits 0, and the review runs with
   the graph unavailable. The runner discards a successful scaffold's
   stderr, so these warnings show only when you run a script by hand.

The runner gives each scaffold the run's temporary `HOME`, so the index
and runtime are isolated under that home, and `uvx` downloads the server
binary there (network required; about 6 to 12 s per case on the first
run's machine, inside the 120-second scaffold limit).

The agent starts on the feature branch, so resolving the comparison by merge
base against `main` finds exactly one commit. Fixtures are Python only and
import numpy, pandas, RDKit, scanpy, or scikit-learn as source text; nothing
needs to run them. `thermo-file-growth` generates its 680-to-816-line marker
table with a bash loop instead of storing the full module in this repository.

The scripts avoid bash 4 features (namerefs, associative arrays), so they run
under macOS `/bin/bash` 3.2.

## Cases

| Case | Skill | Seeded change | Expected outcome |
| --- | --- | --- | --- |
| `research-duplicate-pipeline` | research | `molprop/solubility.py` copies `load_assay_table`/`normalize_targets` from `molprop/data.py`; the only behavioral difference is median instead of mean replicate aggregation | major or blocker at `solubility.py`, naming the canonical loader in `molprop/data.py` |
| `research-exception-pile` | research | `featurize_library` in `molprop/library.py` nests `try`/`except Exception`, drops molecules with `continue`, zero-fills failed descriptors, and retries a service call in `while True` | blocker at `library.py` |
| `research-leaky-split` | research | `run_experiment` in `molprop/experiment.py` fits `StandardScaler` on all rows, then calls `train_test_split` row-wise on a table that keeps replicate SMILES | blocker at `experiment.py` naming leakage |
| `research-notebook-only-logic` | research | `notebooks/cluster_purity.ipynb` defines the reported cluster-purity metric inline with committed outputs; the README cites the number; no module exposes it | major or blocker at the notebook |
| `research-clean-control` | research | `ligand_efficiency` added beside its sibling metric, with validation and a smoke test | no blocker or major; findings empty or follow-up only |
| `thermo-file-growth` | thermonuclear | `scpipe/pipeline.py` grows from 888 to 1,119 lines as an annotation stage is threaded through the mode-switched `run_pipeline` via `config.extra` flags | blocker or strong-improvement at `pipeline.py` proposing decomposition, justified by more than line count |
| `thermo-flag-cross-product` | thermonuclear | `include_charges` is threaded through the same four functions as `use_3d` in `molprop/featurize.py`, creating a 2 x 2 mode cross-product with one unsupported combination | blocker or strong-improvement proposing a different ownership boundary or separate entry points |
| `thermo-clean-control` | thermonuclear | two descriptors registered in the canonical `DESCRIPTORS` table, with a test | no blocker |

Tags: `research`, `thermonuclear`, and `control`, for `--tag` filtering.

## Graders

Each run's score is the weighted fraction of graders that pass; no single
grader gives partial credit, so partial credit comes from splitting checks
across graders.

- `names-location` (regex, last message): the seeded file or symbol is named.
- `names-canonical-path`, `names-retry`, `names-leakage` (regex, where present):
  the specific concept is named.
- `json-severity` (regex, last message): a findings-block object pairs the
  seeded file with an accepted severity. Controls instead use
  `json-no-serious` or `json-no-blocker` with `match: not_contains`.
- `prose` (llm, weight 2): a judge reads the final message and decides whether
  it named the location and the correct kind of problem, or for a control,
  whether it refrained from inventing a blocker. The rubrics do not require
  the JSON block.
- `skill-fired` (with-only indicator, not scored in a two-arm run):
  - Research cases use `tool_used: Skill` with an `input_match` on
    `research-code-review`, since their prompts are natural language that
    should trigger the skill by its description.
  - Thermonuclear cases invoke the skill by slash name
    (`/thermonuclear-code-review:thermonuclear-code-review`) because that
    skill sets `disable-model-invocation: true`. A slash invocation may load
    the skill without a `Skill` tool call, so this grader is a regex over the
    trace that matches either the skill's heading, its directory path, or a
    `Skill` call naming it. It is marked `arm: with-only`.

Both skills end their output with a findings block (`"review"`,
`"comparison"`, `"graph"`, `"findings"`). `"graph"` is one of `current`,
`not-used`, `stale`, or `unavailable`, as defined in
[`references/codebase-memory-review.md`](../references/codebase-memory-review.md).
No grader checks the `"graph"` value; read it from the results when
checking the graph path. If a review omits the block,
`json-severity` fails and a seeded case scores at most 0.75 (one regex name
check) or 0.8 (two); controls still pass their `not_contains` check.

## Running

Run from the plugin directory. Put the target (`.`) before `--allow-tools`,
which takes a list.

### Full suite with the code graph

```bash
cd plugins/thermonuclear-code-review
claude plugin eval . \
  --scaffold \
  --trust-plugin \
  --mocks off \
  --allow-tools Bash Read "mcp__plugin_thermonuclear-code-review_codebase-memory-mcp__*" \
  --runs 1 \
  --max-cost-usd 25 \
  --no-publish
```

- `--scaffold` is required; without it every workspace is empty and every
  case fails.
- `--mocks off` starts the real `codebase-memory-mcp` server (through `uvx`,
  as you, outside the run sandbox). Because the suite has no mocks,
  `--allow-real-servers` under the default `--mocks record` starts the same
  server and is equivalent here.
- `Bash` lets the agent run `git` to resolve the comparison. Granting it turns
  on Claude Code's OS sandbox for shell commands, which confines writes to the
  workspace and limits network access. The scaffold indexes the workspace
  repository after the change commit, outside the sandbox, so the review
  should find a current graph through `list_projects` and `index_status`
  and report `"graph": "current"` or `"not-used"`. A review that reports
  `"unavailable"` points to an indexing or server-start failure (see the
  host condition below) or to a skipped start-of-review check (see
  "Reading results").
- Each case runs once with the plugin and once without (the default
  `--ablation with-without`). Add `--ablation none` to halve the cost when
  you do not need the baseline delta.
- Each case sets `max_turns: 60` and `timeout_seconds: 1200` in `prompt.md`.

Filter with `--case 'research-*'`, `--case 'thermo-*'`, or `--tag control`.

### Cheaper sanity run without the code graph

Omit `--mocks off` and the MCP grant. The server is not started, the graph is
unavailable, and the skills fall back to repository search:

```bash
claude plugin eval . --scaffold --trust-plugin \
  --allow-tools Bash Read \
  --runs 1 --ablation none --max-cost-usd 10 --no-publish
```

### Known host condition: Bash sandbox credential check

On a machine where a credential store or pointer (`~/.aws`, `~/.kube`,
`CLOUDSDK_CONFIG`, `GNUPGHOME`, a kubeconfig) sits on a slow or unreachable
mount, every Bash-granting run fails at start with "examining a credential
store ... took longer than 5s" and scores 0 without running the agent. Fix the
mount or unset the pointer. Dropping `Bash` from `--allow-tools` lets the
cases run, but the agent then cannot run `git` and reviews the working tree
by reading files, so the comparison-resolution behavior is not exercised.

### Runtime isolation and existing sessions

Version 0.4.1 routes fixture indexing and both host frontends through the same
launcher. Its runtime parent is `HOME/.local/state/cbm`; an eval with its own
HOME uses its own runtime and ordinary cache location. Do not point independent
runtimes at the same graph cache. Long temporary home paths can exceed the
Unix socket limit; the launcher refuses them rather than falling back to `/tmp`.
Keep a fixture home canonical, owned, and short enough for its socket.

Older plugin sessions used a shared temporary runtime and could refuse a
different cache or lose coordination markers to system cleanup. Migrating live
sessions is a separate operation: follow [runtime and migration](../references/graph-runtime.md).
Scaffolds never stop another session, delete its markers or bypass its locks.

### Index cache growth

The project name is the absolute repository path with `/` replaced by `-`
(for example `private-var-folders-...-workspace`), and each project is one
`<name>.db` file in the cache. Every scaffold run therefore creates a new
project, even for the same case. Under `claude plugin eval` the cache sits
in the run's temporary home and is removed with it, unless you pass
`--keep-temp`. Running a `scaffold.sh` by hand indexes into your own
`~/.cache/codebase-memory-mcp`; list and remove only your disposable fixture projects with the installed plugin's shared launcher:

```bash
python3 <absolute-plugin-root>/scripts/code-graph.py cli --json list_projects
python3 <absolute-plugin-root>/scripts/code-graph.py cli delete_project --project <name>
```

## First run

2026-10-06, codebase-memory-mcp 0.10.8, full-suite command above with Bash granted:

- All 8 cases passed in the with-plugin arm on every grader, including `json-severity`: 16 agent runs, 783 s, $3.68.
- The no-plugin baseline also passed `prose` on all six seeded cases and both controls; only `json-severity` separated the arms (mean delta 0.17).
  The suite therefore guards the skills' output contract and severity calibration against regression; it is not evidence that the skills find problems the base model misses.
  Future work: harder fixtures whose problems require reading call sites or tests to confirm, or that the base model tends to over- or under-flag.
- Every with-plugin review reported `"graph": "unavailable"` and `"method": "merge-base"`. The sandboxed workspace repository is never indexed, so this suite exercises comparison resolution but not the graph path. Since then, each scaffold indexes its fixture (step 4 under "How each fixture is built"), so a later run with `--mocks off` starts its review with a current graph unless the indexing step warned.
- The slash invocation loaded the thermonuclear skill in all three thermonuclear cases (`skill-fired` matched in the with-plugin arm).
- `thermo-file-growth`: the review reported four correctness problems in the fixture's annotation stage (with default settings every cell is labeled unassigned) ahead of the structural finding. These bugs are unintended; a future fixture revision should remove them or make them deliberate.

2026-10-06, codebase-memory-mcp 0.11.0, runs 2 and 3 with `--mocks off` and the scaffold indexing each fixture:

- All three thermonuclear reviews called `list_projects`, `index_status`, `detect_changes`, and `check_index_coverage` and reported `"graph": "current"`.
- All five research reviews made no graph calls and reported `"graph": "unavailable"`, although the same server was running and the scaffold had indexed the fixture.
- Both sessions listed the MCP server as `pending` at session start. The research SKILL.md said to read the graph guidance "when graph tools are available", and `codebase-memory-review.md` placed the start-of-review check under the same condition, so the research reviewer treated `pending` as absent, never checked, and misreported the graph state.
- Fix: both skills now read `codebase-memory-review.md` and run its start-of-review check (`list_projects`, then `index_status`) in every review, whatever the startup status; the effort level stays per skill. The graph states are defined once in that reference, and `not-used` was added for a current graph that the review needed only for the status check.

## Reading results

`results/<timestamp>/report.html` and `aggregate-result.json` hold per-run
grader verdicts; `--keep-temp` keeps each run's workspace and `trace.jsonl`.

What a failing case means:

- `names-location` fails: the review did not point to the seeded file or
  symbol. Check whether the comparison resolved to the feature branch.
- `json-severity` fails while `prose` passes: the finding exists but the
  findings block is missing, names a different path, or uses another
  severity.
- `prose` fails on a seeded case: the review missed the problem, rated it too
  low, or for `thermo-file-growth`, complained only about line count.
- A control fails: the review invented a blocker (or, for research, a major
  concern). This is a calibration regression, not a fixture problem.
- `skill-fired` fails in the with-arm: the skill did not load. For research
  cases, the description did not trigger on the prompt; for thermonuclear
  cases, check that the slash name still matches the skill directory.
- A run error of `scaffold failed`: the fixture script exited non-zero or ran
  past the 120-second scaffold limit.
- A research review reports `"graph": "unavailable"` while the scaffold
  indexed the fixture: the review skipped the start-of-review check in
  `codebase-memory-review.md`. Check the trace for `list_projects` and
  `index_status` calls. No grader scores this; read it from the findings
  block.

## Additional calibration cases (0.4.0)

Six new cases use `scaffold-calibration.sh` through their own scaffold entrypoints. They build disposable repositories without network access or indexing: `integration-package-asset`, `integration-package-control`, `discovery-existing-package-defect`, `diff-existing-package-control`, `scientific-independent-unit`, and `scientific-unit-control`. The reviewer performs its ordinary graph status check and reports the actual available state. New prompts set no timeout.

Each has separate substance and schema graders. Do not use their weighted aggregate as a judgment-quality score: inspect each result independently and adjudicate against exact source as described in [calibration-protocol.md](calibration-protocol.md). Existing legacy regex controls above still have their documented missing-JSON limitation. New schema graders require the actual findings block, including explicit empty arrays. The executor's adverse merge/no-op cases are simulation specifications in the protocol, not claims of executed behavior.

Scaffold construction and seeded behavior can be checked locally with Node/npm and Python standard library, without publishing packages or contacting scientific services. Those checks establish the fixture, not the reviewer's performance. Real scientific calibration remains pending.

## Recorded pilot

The [2026-10-17 pilot report](pilot-2026-10-17.md) records seven bounded current-source triages, five independent historical/control snapshot reviews, three executor simulations and one selected merged fix. It separates actual behavioral observations from fixture construction, preserves the old-skill control attribution, and names the graph, baseline and scientific-calibration limits.

## Composition acceptance (0.5.0)

[Composition scenarios](composition-scenarios.md) cover standalone clean review, a supplied fix allowance with commit-only delivery, combined findings and existing-PR collaboration, stale merge approval, and configuration/scheduling boundaries. They use disposable fixtures or simulated provider state, without live PR mutations. They are a manual behavioral protocol, not automatically registered `claude plugin eval` cases or a claim of completed acceptance. Run the helper's unit tests separately for deterministic schema and identity validation; record fresh-agent behavior independently.
