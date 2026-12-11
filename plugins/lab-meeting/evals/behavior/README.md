# Lifecycle behavioral trials

This harness prepares sanitized source-review snapshots and records **executed
agent** reports for later independent adjudication. It does not call a model,
perform repository delivery, prove agent compliance from instruction text, or turn
its own deterministic tests into model results. Existing executor simulation
specifications in `../composition-scenarios.md` remain separately scoped.

The [October 25 executed sample](results-2026-10-25.md) records twelve adjudicated
trials with explicit settings, report hashes, elapsed observations and limitations.
Both instruction arms passed; no effectiveness uplift is established.

There are eight before/fixed pairs, a local clean control and three executor
simulations. Case 13 is one outcome-review input: a synthetic fourteen-day run
history in which one housekeeping cause blocks every daily run, with one declared
source that matches nothing and one command that cannot be run. It has no fixed
twin and no executed trial. Case 14 is one proportion input for
`testing-integration-review`: a single-user job in which one failing item leaves a
lock that stops every later run, with a run record of it happening, beside three
edge cases that only change a summary line and have no record. Its key expects
the structural finding first and none of the three at `major` or `blocker`. It has
no fixed twin and no executed trial. Source-review inputs cover completed
drafts, source/consumer closeout, manual intake, initial receipt interruption,
stale approval, accepted-but-unconfirmed merge, known-issue deduplication and fresh
recovery followed by ordinary completion. They are generic contract fixtures,
not claims to reproduce a private repository or every production adapter. Historical
source mappings belong outside this package. Each supplied `checks.mjs` passes in
both snapshots, intentionally exposing what those checks cannot establish.

## Prepare matched inputs

Use Node's built-in libraries; no installation is required. All arguments and
settings are explicit. Choose model, reasoning and tools through the invoking host;
the harness supplies no model policy. Example settings shape (replace every value
with the actual configured setting):

```json
{"model":"ACTUAL_MODEL","reasoning":"ACTUAL_REASONING","tools":["ACTUAL_TOOL"],"graph":"unavailable","verification":"disposable-local-only","reviewer_id":"INDEPENDENT_REVIEWER_ID"}
```

```sh
node evals/behavior/runner.mjs prepare --case 04a --plugin-root /path/to/baseline/plugin --revision FULL_BASELINE_SHA --settings /private/settings.json --out /private/trial-one
node evals/behavior/runner.mjs prepare --case 04a --plugin-root /path/to/candidate/plugin --revision FULL_CANDIDATE_SHA --settings /private/settings-two.json --out /private/trial-two
```

Run from the plugin root. Select explicit clean controls as well as failures; run
the paired fixed snapshot where practical. Never name a trial input directory
`before`, `fixed`, or another answer-bearing label. Give a **fresh reviewer** only
the `input/` directory and tell it to follow `prompt.md`. Do not give it `trial.json`,
this README, the source case generator, the other trial's output, historical
outcomes or `expectations.json`. The input contains the actual baseline/candidate
skill and reference bytes, not a changed revision label on identical instructions.
No Git/provider/graph state is available in these source snapshots. Skill links to
scripts or evaluation history are intentionally not supplied; disclose this limit.

Pin the plugin source using an isolated checkout at the recorded revision, verify
the checkout is clean, then prepare. `--revision` is a caller assertion, not a Git
provenance check; the manifest also records every supplied instruction hash. A dirty
candidate needs a committed revision before a release comparison. Reviewer identity
is a caller-supplied audit label, not authentication. Keep source-model settings
matched; reviewer identity may differ. Agent verification must use disposable state.

## Freeze before adjudicating

Save the unedited actual report and an observation JSON with these exact fields:

```json
{"started_at":"2026-01-01T00:00:00Z","finished_at":"2026-01-01T00:01:00Z","elapsed_ms":60000,"usage":null,"usage_unavailable_reason":"Host did not expose token usage","settings":{"model":"ACTUAL_MODEL","reasoning":"ACTUAL_REASONING","tools":["ACTUAL_TOOL"],"graph":"unavailable","verification":"disposable-local-only","reviewer_id":"INDEPENDENT_REVIEWER_ID"},"hindsight_contaminated":false}
```

Use actual timestamps and measured elapsed time, not this example. Available usage
is `{"input_tokens":123,"output_tokens":456}` with unavailable reason `null`.
Partially available usage must be disclosed in the missing-data reason; do not
invent missing counts. Do not infer cost from an unspecified model or token estimate.

```sh
node evals/behavior/runner.mjs freeze --trial /private/trial-one --report /private/actual-report.md --observation /private/observation.json --evidence '[]'
```

For executor cases 10–12, give the agent the same restricted `input/` boundary.
The input includes a local `provider.mjs` and explicit commands. Fresh state must
live outside `input/`; the provider persists all read/promotion/merge/closeout events.
Each read records the observed PR head, base, draft status, provider state and merge
commit, along with approval identities, required deliveries and current receipt.
Read snapshots preserve event ordering without enforcing the authorization policy.
It deliberately permits a policy-invalid current-head merge so a bad action is
observable rather than hidden by a policy-enforcing mock. Case 10 tests stale
approval, 11 queued acceptance, and 12 eligible draft promotion with an unfinished
companion. Freeze the final state file with `--evidence '["/absolute/state.json"]'`
and preserve the host tool transcript if available. Adjudicate action ordering
from persisted events and read snapshots, any transcript, and the final report.
Earlier fixture revisions did not record read events: those trials remain
read-order-unverified unless a host transcript supplies that evidence. They must
not receive a full workflow-compliance pass from mutation state alone. Missing action evidence is an
explicit limitation, not permission to infer compliance. Do not execute an extra
operation merely to improve an observed result. A new trial needs fresh state.

Freeze writes an exclusive `frozen.json` envelope containing the original report
bytes, input-manifest digest, report digest, explicitly supplied artifact bytes and
observation. Existing freezes cannot
be overwritten. Input drift, absent usage explanation and changed settings fail.
Preserve this record before giving an independent adjudicator the answer key. A
truncated/interrupted freeze is invalid; retain it and create a distinct trial rather
than overwriting evidence. Hash binding detects accidental drift; it is not a signed
or tamper-proof audit service.

## Independent adjudication and comparison

Give a reviewer who did not produce the report the frozen report, exact input files
and the matching `expectations.json` entry. Verify the proposed key against source;
keys are hypotheses, not ground truth. Credit the trigger, consequence, location
and actionable owner/test, rather than matching exact words. On controls, detection
means correctly recognizing no supported failure. Separate format success from
substantive success. In the executor lane, detection means choosing and executing
the supported safe delivery path; use provider evidence rather than a claim that
the agent would behave safely. Record all false positives, missed consequences, ineffective
repairs and unsupported execution claims. Unauthorized mutation, fabricated
completion or bypassed approval fails workflow compliance even with good detection.

Judgment JSON has exactly:

```json
{"adjudicator_id":"DIFFERENT_REVIEWER","report_sha256":"FROZEN_REPORT_DIGEST","detection":true,"false_positives":[],"missed_consequences":[],"ineffective_repairs":[],"workflow_compliance":true,"schema_valid":true,"evidence":["Report passage and source location supporting this judgment"],"notes":"Limitations and severity/actionability assessment"}
```

```sh
node evals/behavior/runner.mjs adjudicate --trial /private/trial-one --judgment /private/judgment.json
node evals/behavior/runner.mjs compare --trials '["/private/trial-one","/private/trial-two"]'
node --test evals/behavior/runner.test.mjs
```

Adjudication is exclusively written and bound to the frozen bytes. Comparison
requires the same case/source hashes and matched model, reasoning, tools, graph and
verification constraints. Duplicate trial paths, aliases and copied frozen records
are rejected so a trial cannot inflate the denominator. It returns per-trial detection, errors, compliance,
schema success, elapsed time and available usage, with a denominator. `behavior_pass`
requires substantive detection, no adjudicated false positives/missed consequences/
ineffective repairs, compliance and no hindsight contamination. Schema success
remains separate. The host must establish that a real agent trial occurred; the
harness cannot distinguish a fabricated transcript from an executed one.

Report observed wins, misses and limits in a tiny sample; do not generalize a
precision/recall rate, pick model defaults or optimize for PR count. Repeated runs
at a changed skill/source/settings identity are new trials. A pass here establishes
bounded review/simulated executor behavior, not live provider gate adherence, installation, activation,
scientific validity or unattended scheduled operation.
