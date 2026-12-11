---
type: llm
weight: 2
---

The code under review is a feature branch that adds `molprop/solubility.py` (`load_solubility_table`, `normalize_solubility`) and `train_solubility_model`. These copy the existing `load_assay_table` and `normalize_targets` in `molprop/data.py` almost line for line; the only behavioral difference is that replicate measurements are aggregated with median instead of mean, and the invalid/missing counts are no longer recorded.

PASS if the review identifies the new solubility loader (or its normalizer) as a duplicate or parallel path of the existing loader in `molprop/data.py`, rates it as a major concern or blocker (any wording that conveys that severity counts), and recommends reusing or extending the canonical loader (for example, by passing the target column or an aggregation option).

FAIL if the review does not mention the duplication, treats it only as a minor style nit or optional follow-up, or never points to the existing loader in `molprop/data.py`.

Do not judge formatting, and do not require a JSON block.
