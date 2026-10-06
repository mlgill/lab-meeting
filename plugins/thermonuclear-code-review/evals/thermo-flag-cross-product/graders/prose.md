---
type: llm
weight: 2
---

The code under review is a feature branch that adds an `include_charges` boolean to `molprop/featurize.py`. The module already threaded `use_3d` through `featurize`, `prepare_molecule`, `compute_descriptors`, `assemble_vector`, and `feature_names`; the change threads the second flag through all of them (and through `fit_property_model` in `train.py`). The two flags now interact: a hydrogen-handling branch in `prepare_molecule` depends on both, `dipole_proxy` exists only when both are true, and one combination raises `NotImplementedError` on NaN charges while the other falls back to zero.

PASS if the review identifies the flag threading and the resulting `use_3d` x `include_charges` mode cross-product as a blocker or strong improvement, and proposes a different ownership boundary: for example, descriptor blocks (base, shape, charge) that each own their preparation, names, and values and are composed by the caller, or separate featurizer entry points instead of booleans passed through every layer.

FAIL if the review does not flag the cross-product, only suggests local cleanup such as renaming, a helper extraction, or a config object that still passes both booleans through every function, or rates it only as a nit.

Do not judge formatting, and do not require a JSON block.
