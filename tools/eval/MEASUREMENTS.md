# Compare observed work

Use this experimental checkout. The base plugin has no runtime dependencies. Run the
[Python installation](METRICS.md) in a fresh environment. Save the following as
work.json and run `python -I -m lab_meeting.comparison work.json`.

```json
{
  "before": {"testLines": 12, "fixtureLines": 0, "work": {"launch": 2, "write": 5}},
  "after": {"testLines": 9, "fixtureLines": 4, "work": {"launch": 3, "write": 0}},
  "weights": {"launch": 10, "write": 1},
  "pairedNs": [[100,80],[200,140],[500,400]]
}
```

Three fewer test lines (+25%) accompany four new fixture lines (no percentage
from zero). Weighted work rises from 25 to 30 (−20%). The illustrative paired
times give a median 20% reduction. Savings always use the original denominator.
Supply nonnegative counts, equal units, and positive integer weights chosen
before measurement. Without work counts use empty weights. Other supported
counts are nonblank, decisions and duplicateExtraStatements. Keep function
count, tokens and unpaired durations descriptive. Count nonblank setup and
test lines separately, once each, including moved helpers. Call a removed
line redundant only after verifying that its protections survived.

Omit pairedNs unless you ran a controlled benchmark. Freeze fixtures, host,
warm-up, number of pairs and timing boundary. Alternate execution order. Record
each pair in original, candidate order. Report the median paired change, raw
values and environment. The calculator neither runs code nor grants credit.

## Verify the same protections

Use [assess](ASSESS.md) separately. For test-only changes freeze production
bytes, fault IDs and the exact edit for each ID before either suite runs.
For rewrites, compare the same external behavior contracts and independently
demonstrate corresponding faults. A regenerated mutant set has a different
denominator. If correspondence is missing, leave the comparison unassessed.
For each gate, retained, lost and gained name individual positive outcomes.
detectionGainPP is 100 times (gained count minus lost count) divided by all
frozen IDs. One gain can offset one loss numerically. Any loss still fails
preservation. Verify each new failure type by observing the intended assertion
and checking its cause independently. Never count a setup crash as detection.

## Optional Python mutation audit

Use trusted code in a disposable copy. This small example covers one function
in the test interpreter. It does not establish subprocess coverage. From this
checkout on CPython 3.11 with uv, use a fresh directory for each campaign.

```sh
set -eu
work=$(mktemp -d)
uv venv --python 3.11 "$work/env"
uv pip install --python "$work/env/bin/python" -c tools/eval/analyzers/mutation-py311.txt '.[eval,mutation]'
mkdir "$work/src" "$work/tests"
cp src/lab_meeting/comparison.py "$work/src/"
cp tools/eval/analyzers/audit_example.py "$work/tests/test_comparison.py"
cd "$work"
export PATH="$work/env/bin:$PATH"
cat > pyproject.toml <<'EOF'
[tool.pytest.ini_options]
pythonpath = ["src"]
[tool.mutmut]
source_paths = ["src/"]
pytest_add_cli_args_test_selection = ["tests/"]
EOF
pytest -q
mutmut run --max-children 1 comparison.x_reduction__mutmut_1
mutmut show comparison.x_reduction__mutmut_1
```

Stop unless the unmodified suite passed and replacing the saved difference
with None was killed. Inspect the diff because names can move with source
changes. Then run only `mutmut run --max-children 1 'comparison.x_reduction__mutmut_*'`
and inspect `mutmut results --all true` for that function. Use `mutmut show NAME`
on meaningful survivors. Distinguish demonstrated equivalent behavior, missed
failures, unassessed cases, timeouts and execution errors. A test may enforce a
defect. Settle the contract independently before changing it. Exercise the
installed command separately from outside the checkout. Require a separate
activation proof for any fresh interpreter included in a mutation claim.

The [test audit](https://github.com/pmbaumgartner/personal-skills/tree/a06eb2eb59bd4f1ebfca6e9eee92c01d95f1ea06/skills/test-audit-lite)
and [mutation audit](https://github.com/pmbaumgartner/personal-skills/tree/a06eb2eb59bd4f1ebfca6e9eee92c01d95f1ea06/skills/mutmut-audit)
informed this procedure. See also the [mutmut documentation](https://mutmut.readthedocs.io/).
