---
type: llm
weight: 2
---

The code under review is a feature branch that grows `scpipe/pipeline.py` from 888 to 1,119 lines. Most of the module is a marker-panel table (680 lines on main, 816 after the change, including eight new panels). The change threads a cell-type annotation stage through the existing mode-switched entry point `run_pipeline` using several `config.extra` flags (`annotate`, `annotate_only`, `annotate_panels`, `annotate_resolution`, `annotate_write_labels_only`), adds validation branches for invalid flag/mode combinations, mutates `cfg.resolution` from inside the entry point, adds an early return that skips `write_outputs`, and adds three annotation helpers to the same module.

PASS if the review has a finding at `scpipe/pipeline.py` / `run_pipeline` rated as a blocker or strong improvement that recommends a decomposition, such as a separate annotation module or entry point that consumes the scored AnnData, or splitting `run_pipeline` by stage, and justifies it with the structural cost (the flag and mode branching, mixed responsibilities, or the special-case return path), not only by the line count.

FAIL if the review does not flag the annotation stage's placement in `run_pipeline`, objects only to the line count without naming the structural cost, or rates the issue as a judgment call or nit only.

Do not judge formatting, and do not require a JSON block.
