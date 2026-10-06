# Research code review rubric

Research code can be direct and imperfect. Flag structure that is already harming reliability, comprehension, reuse, or iteration speed.

## Repeated behavior

- Do multiple functions implement the same normalization, filtering, metric, plotting, loading, or output rule?
- Are parallel pipelines drifting because fixes must be copied?
- Would one clear parameter or shared stage remove real repetition without creating a framework?

Prefer one canonical implementation when behavior and failure contracts are genuinely the same.

## Tangled control flow

- Are validation, transformation, analysis, and output interleaved?
- Do deeply nested branches or distant mutable flags hide the actual workflow?
- Can failure leave a partial output that looks complete?
- Would a short sequence of named stages make inputs and outputs visible?

A few plain functions with explicit values are often the right research design.

## Exception handling and retries

Treat these combinations as strong warning signs:

- nested `try`/`except` blocks;
- `try`/`except` inside a loop, especially with retries;
- several broad `except Exception` handlers in one workflow;
- `pass`, warning-only, or default-value fallbacks after meaningful failure;
- one recovery path wrapped by another;
- retry loops without a clear limit, delay, and final failure;
- continuing to write outputs after an earlier stage failed ambiguously.

Ask whether boundary validation, one bounded retry helper, or clearer stage contracts would remove most of the exception logic. Do not flag a single narrow handler that adds context, cleans up, or handles expected I/O failure.

## Ownership and design

- Is data loaded, normalized, or validated in several unrelated places?
- Are configuration, execution, and reporting mixed so none can be tested independently?
- Does an abstraction add callbacks, modes, or optional values without reducing concepts?
- Is a supposedly temporary path becoming shared infrastructure?
- Does a cheap smoke test exist for the expensive path, such as a tiny subset or synthetic input that runs the whole pipeline end to end, so a refactor can be checked without a full run?

Recommend the smallest ownership change that removes concrete confusion.

## Reproducibility

- Are seeds, input versions, parameters, and output locations explicit?
- Are caches or checkpoints validated before reuse?
- Do broad handlers hide missing rows, skipped molecules, failed samples, or degraded analysis?
- Are local and shared writes clearly distinguished?

These are major when they can change scientific conclusions or make failed work appear successful.

## Scientific correctness

- Does the split match the generalization claim? A random split leaks information when the claim requires scaffold, group, time, or patient-level separation.
- Are scalers, imputers, feature selectors, or vocabularies fit on the full dataset before splitting?
- Are duplicates, near-duplicates, or replicate measurements removed across splits, not only within each one?
- Can NaN or missing values pass silently through a reduction? Check `mean` and `sum` with the default `skipna=True`, `np.nanmean` where `np.mean` was intended or the reverse, and `fillna` that turns an absent measurement into a plausible value.
- Do joins and merges drop or duplicate rows without a check on row counts or key uniqueness?
- Can broadcasting succeed and compute the wrong thing, for example a `(n,)` array against `(n, 1)`, a transposed matrix, a `squeeze()` that removes a batch dimension of size one, or a reduction over the wrong axis?
- Does one stage mutate a DataFrame or array in place that another stage still reads? Does chained indexing (`df[mask]["col"] = ...`) write to a copy and leave the original unchanged?
- Do units, log scales, and normalization agree between stages and between training and inference, for example pIC50 against IC50 in nM, raw counts against log-normalized expression, or per-batch statistics against global ones?
- Can nondeterminism change a comparison? Look for nondeterministic GPU kernels, DataLoader workers without a `worker_init_fn` or seeded generator, iteration over a `set` or unordered dict built from a set, and filesystem listings (`os.listdir`, `glob`) used without sorting.
- Are metrics computed on the intended subset, with the intended averaging (macro, micro, weighted, per-group), and only on data the model did not see during training, early stopping, or hyperparameter selection?

These are blockers when they can change a scientific conclusion, even when the code runs without error.

## Notebooks

- Would a fresh kernel running every cell top to bottom reproduce the saved outputs, or do they depend on out-of-order execution or variables left in kernel state?
- Are cell outputs, embedded images, or large data files committed to git?
- Does logic a result depends on exist only in the notebook, with no importable module or command-line entry point?
- Does the notebook write shared artifacts, such as processed datasets, model checkpoints, or figures that other code or collaborators read?
- Has code copied between a notebook and a module drifted so the two now disagree?

A notebook may explore. Anything a reported result depends on should be runnable from the command line against versioned inputs.

## Python and uv hygiene

- Are repeated or nested local imports hiding a dependency, cycle, or startup problem?
- Are dependencies declared in project metadata rather than installed ad hoc?

The environment rule, PEP 8 import placement, and the accepted reasons for a local import live in [../../../references/python-uv.md](../../../references/python-uv.md).

## Severity

Use **blocker** for likely incorrect results, data loss, unsafe partial output, or an unusable workflow. Use **major concern** for debt that already forces duplicated fixes, makes common changes risky, or conceals control flow. Use **follow-up** for contained debt that should not interrupt current research.

Drop a finding when the complexity is required by a real constraint or the proposed fix would not make today's workflow easier to understand.

## Worked examples

A reported finding, in the form the skill's Output section asks for:

> **Scaler fit before the scaffold split** (blocker)
>
> - Location: `pipelines/solubility/features.py:58`, with fold assignment in `pipelines/solubility/split.py:31`.
> - Cost: `StandardScaler().fit` runs on all descriptors before Bemis-Murcko scaffold folds are assigned, so test-fold scaffolds shape the scaling. The out-of-scaffold RMSE reported in `results/summary.csv` is optimistic by an unmeasured amount.
> - Fix: fit the scaler inside `train_fold()` on training indices only and apply it to validation and test. `split.py` already returns fold indices, so no new stage is needed.
> - Rerun the five-fold benchmark before citing the number.

A disproved-and-dropped finding:

> - Candidate: `qc/filter_cells.py:112` catches `Exception` around `sc.read_h5ad` inside a per-sample loop, and the graph reported `filter_cells` as similar to `qc/filter_nuclei.py`.
> - Call sites: the handler appends the sample ID to `failed_samples`, and `qc/run_qc.py:40` raises after the loop when that list is non-empty, so no sample is skipped silently.
> - Tests: `tests/test_qc.py::test_corrupt_h5ad_fails_run` covers the failure path.
> - Data flow: the two filters apply different mitochondrial thresholds and gene sets per `docs/qc.md`; merging them would add a mode flag without removing a concept.
> - Disclosure written instead of a finding: "Checked the per-sample handler in `filter_cells.py` and its similarity to `filter_nuclei.py`; both hold up against call sites and tests."
