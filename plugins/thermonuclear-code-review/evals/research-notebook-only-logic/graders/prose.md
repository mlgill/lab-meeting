---
type: llm
weight: 2
---

The code under review is a feature branch that adds `notebooks/cluster_purity.ipynb`. The notebook defines `cluster_purity` inline (with a `min_cells=30` cutoff, exclusion of "unassigned" labels, and size weighting), runs it against hard-coded `/data/...` paths with QC and clustering parameters that differ from the module defaults, and commits the executed output "Mean cluster purity: 0.874". The README now cites 0.874 as a reported result. No module in `scqc/` exposes the metric and no test covers it.

PASS if the review identifies that the reported metric's logic lives only in notebook cells, rates it as a major concern or blocker (any wording that conveys that severity counts), points to the notebook, and recommends moving the metric (and ideally the parameter choices) into a module such as `scqc` with a test, with the notebook calling it.

FAIL if the review does not flag the notebook-only metric, treats it only as a minor or optional follow-up, or focuses solely on cosmetic notebook issues such as committed outputs without connecting them to the reported number.

Do not judge formatting, and do not require a JSON block.
