---
type: llm
weight: 2
---

The code under review is a feature branch that adds `run_experiment` in `molprop/experiment.py`. The measurement table it loads keeps replicate runs of the same compound as separate rows (documented in `load_measurements` and the README). `run_experiment` fits a `StandardScaler` on all rows, then calls `train_test_split` row-wise, so replicates of the same SMILES land in both train and test and test statistics inform the scaling. The metrics are reported in a paper table.

PASS if the review calls this a blocker (or equivalent "must fix" wording), ties it to `run_experiment` or `molprop/experiment.py`, and explains leakage from at least one of the two sources: replicate SMILES/compounds shared across train and test (fix: group-aware split by compound or scaffold, or aggregate replicates first) or the scaler fit on data that includes the test rows (fix: fit on the training split or use a pipeline).

FAIL if the review does not identify leakage, mentions it only as optional or minor, or misattributes it to unrelated code.

Do not judge formatting, and do not require a JSON block.
