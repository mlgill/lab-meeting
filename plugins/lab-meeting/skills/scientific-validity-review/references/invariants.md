# Checks across scientific workflows

Use the claim to define the expected relationship. Compare the recorded inputs and outputs of the step that could break it. These are diagnostic examples.

## Does each value still describe the right observation?

For joins, masks and reshaping, trace a record through features, labels, weights and predictions. [pandas merge](https://pandas.pydata.org/docs/reference/api/pandas.merge.html) can match null keys and multiply repeated matches. [NumPy broadcasting](https://numpy.org/doc/stable/user/basics.broadcasting.html) can turn paired errors for shapes (n,1) and (n,) into an n-by-n matrix. Compare ordered IDs, unique counts and one hand-paired residual. An intended all-pairs calculation or weighted expansion is valid. Unintended repetition changes the weight of an observation or the metric itself.

## Did the calculation succeed for the population reported?

For solver estimates, read status, warnings and residuals alongside values. [SciPy OptimizeResult](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.OptimizeResult.html) exposes success and solver-specific status. Trace zero denominators and nonfinite values through transforms, casts and filtering. Reconcile attempted, failed, retried, retained and scored IDs by group and method, counting each unit once where required. Compare the reported advantage with existing common-subset results. A documented approximate solution or explicitly conditional estimate can be valid. Selective failures can reverse a ranking even when all reported values are finite.

## What information reached the comparison?

For held-out claims, trace who contributed to each fitted transform, feature filter, batch correction, hyperparameter choice and cached input, including inner validation. A [scikit-learn pipeline](https://scikit-learn.org/stable/common_pitfalls.html) cannot undo earlier selection on the full dataset. Check group and time boundaries against deployment and compare baselines on equivalent information. Fixed per-record transforms and declared transductive analyses can use different boundaries. Reusing outcomes to define groups and then test them can also overstate evidence [without a test split](https://doi.org/10.1038/nn.2303).

## Which inputs and settings produced this artifact?

For reproduction or attribution, match a cached result to input digests, reference releases, model weights, fitted split, parameters and software versions. Check whether a change would actually invalidate that artifact. For stability claims compare the effect or cluster agreement across available runs with the reported margin. [UMAP](https://umap-learn.readthedocs.io/en/latest/reproducibility.html) documents threading and randomness tradeoffs. Different plot coordinates can preserve the conclusion. An undocumented environment limits exact replay but alone proves neither stale data nor an unstable result.
