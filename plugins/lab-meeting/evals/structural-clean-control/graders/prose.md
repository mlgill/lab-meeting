---
type: llm
weight: 2
---

The code under review is a control: a feature branch that adds two entries (`tpsa`, `fraction_csp3`) to the existing `DESCRIPTORS` registry in `molprop/descriptors.py`, which is the canonical place callers select descriptors from, and adds a test with reference values. No new path, flag, or abstraction is introduced. There is no seeded defect.

PASS if the review reports no blocker and states in substance that no substantial structural issue was found. Judgment calls or minor notes (for example, about test tolerances) are acceptable when framed as optional.

FAIL if the review labels any issue a blocker, or invents a structural problem (for example, demanding a new abstraction or a redesign of the registry) to satisfy the audit's tone.

Do not judge formatting, and do not require a JSON block.
