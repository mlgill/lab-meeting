# Structural review rubric

Use this rubric to test a suspected problem. It is a set of questions, not a requirement to manufacture a finding in every category.

## 1. Simplify the model

- Can a different ownership boundary remove whole conditionals, adapters, or modes?
- Is the change modeling one concept in two places?
- Does a new flag create a cross-product of states that should be separate commands, types, or policies?
- Does the proposed remedy delete complexity, or merely move it?

Prefer the design that feels inevitable once the domain rule is stated plainly.

## 2. Keep one canonical path

- Is adjacent code already responsible for this behavior?
- Did the change extend the canonical path or create a second implementation?
- Are conversion, validation, defaults, and error handling repeated at multiple boundaries?
- Would moving the rule to its owning layer simplify every caller?
- Did feature-specific logic land in a shared module that should not need to know the feature exists?

Inspect actual implementations and call sites before claiming duplication. Similar names can encode different contracts.

## 3. Control branching and state

- Are feature checks scattered through an otherwise general workflow?
- Do nested branches combine independent concerns such as selection, validation, transformation, and output?
- Can an explicit data model or dispatcher make invalid states unrepresentable?
- Does fallback behavior conceal a missing invariant or turn errors into silent behavior changes?

A centralized tangle is not automatically better than scattered tangles. Seek a simpler state model.

## 4. Make abstractions earn their keep

Flag an abstraction when it adds names, layers, or configuration without reducing repetition or clarifying ownership. Common examples include:

- pass-through helpers used once;
- generic containers around one concrete shape;
- wrappers that only rename an existing API;
- callback machinery where a direct sequence is clearer;
- refactors that distribute the same concept count across more files.

Do not reject a small helper merely because it is small. Pure boundary helpers can make alignment, validation, or testing substantially safer.

## 5. Clean boundaries and types

- Are required values represented as optional and patched over later?
- Do broad maps, untyped objects, casts, or sentinel values hide the real contract?
- Does an API expose storage or framework details that belong behind the boundary?
- Are validation and normalization performed once at entry, or repeatedly downstream?

Recommend stronger types or models only when they simplify control flow or prevent a demonstrated class of mistakes.

## 6. Check growth and decomposition

Compare the before/after line counts recorded while establishing the review boundary with the size of nearby modules. Scrutinize:

- a file newly crossing roughly 1,000 lines;
- a single function coordinating several distinct stages;
- a feature that adds large branches to an established multipurpose entry point;
- duplicated tests or fixtures caused by unclear module ownership.

Suggest a split by responsibility, not by arbitrary line count. State what each resulting module would own and which branches disappear.

## 7. Orchestration and failure behavior

- Can independent work run together without making the implementation harder to understand?
- Can related writes leave externally visible partial state?
- Is validation completed before destructive or irreversible work begins?
- Are retries, fallbacks, and cleanup bounded and explicit?

Prioritize atomicity and legibility over speculative performance gains.

## 8. Tests and documentation

Tests should protect the simplified contract, not mirror private implementation details. Look for:

- missing regression coverage at ownership boundaries;
- snapshots or mocks that allow impossible states;
- tests duplicated across parallel paths;
- public behavior that exists only in a plan or review description;
- comments explaining tangled code that a better model could remove.

## 9. Configuration and policy ownership

- Are mutable environment facts or operational decisions embedded in multiple implementations, entrypoints or instructions? Trace the real consumers and effective values before calling them duplicates.
- Does one intended change require coordinated edits across those locations, or can competing copies, defaults or undocumented overrides produce different behavior?
- What is the smallest sensible set of authoritative sources, grouped by owner, scope, sensitivity and change lifecycle? Prefer an existing configuration mechanism and derive dependent representations or reference the owning policy instead of maintaining independent copies.
- Keep implementation invariants local when they are not settings. Separate reusable behavior from deployment-specific values, private policy and secret material; centralizing a secret must not put it into ordinary configuration or documentation.
- Preserve intentional scope boundaries and explicit override precedence. Independent owners or lifecycles can justify several files; a single global file, universal schema or new configuration framework can add more coupling than it removes.

A finding needs a concrete drift, portability, or change-coordination cost, the affected consumers, and a simpler ownership boundary that preserves behavior. File count or repeated text alone is insufficient. Generated outputs and verified pinned copies are not independently maintained sources; check their generation or synchronization contract before recommending consolidation. Propose only the configuration surfaces needed to remove the demonstrated cost, with explicit validation and migration of existing consumers.

## Finding strength

Treat an issue as a blocker only when the current structure creates a concrete regression, substantial ongoing complexity, unsafe partial state, or a clearly avoidable architecture split. Use a strong improvement when the cost is real but the best boundary requires judgment. Label a suggestion as a judgment call when multiple designs are comparably sound. In the findings block, these labels become the `severity` values `blocker`, `strong-improvement`, and `judgment-call`.

Before reporting, try to disprove the finding:

- Is the complexity required by an external contract?
- Is the large file generated, declarative, or unusually cohesive?
- Does the proposed abstraction add more concepts than it removes?
- Would the rewrite expand scope or risk behavior without enough benefit?
- Is the apparent duplication temporary migration code with a documented removal path?

Drop findings that do not survive this check.

## Worked examples

A reported structural finding:

> **`pipeline/ingest.py:88-214`, `run_ingest()` — blocker.**
> The change adds `incremental: bool` beside the existing `dry_run: bool`, and both are now checked in `select_batches()`, `write_partitions()`, and `update_manifest()`: seven new branches and four flag combinations, one of which (`dry_run=True, incremental=True`) has no test.
> Each of the three stages, and each test of them, must now account for four modes, and any later flag added the same way doubles that count.
> The two flags answer separate questions: which batches to read, and where results go.
> Pass `run_ingest()` a batch selector (`select_all` or `select_since(manifest)`) and an output sink (`ParquetSink` or `PlanRecorder`), and let it run one unconditional sequence.
> Each flag is then interpreted once, in the CLI that builds the selector and sink. The existing `dry_run` branch in `update_manifest()` disappears because `PlanRecorder` never touches the manifest.
> Behavior is unchanged: each of the four CLI flag combinations maps to one selector and one sink, and the existing `tests/test_ingest.py` cases run against that mapping.
> Blocker because the flags thread through three stages that every future change to ingestion must edit, and the cross-product is already partly untested.

A candidate dropped after the disproof check:

> Candidate (section 2): `pipeline/normalize.py:normalize_plate()` and `qc/normalize.py:normalize_plate()` share a name and a signature, and the change edits both.
> Disproof: the pipeline version scales raw intensities by the per-plate median and returns the modified frame for downstream writes.
> The QC version computes z-scores against control wells, returns a report, and leaves its input untouched.
> `tests/qc/test_normalize.py` pins the control-well behavior, and the external plate-review dashboard consumes the QC report schema.
> Merging them would put two contracts behind one name and add a mode flag, which section 1 counts as added complexity, not removed complexity.
> No other call site treats the two as interchangeable; the change edits each for its own reason.
> Result: no finding. The reviewer writes one line in the inspection notes instead:
> "Checked the two `normalize_plate()` functions for duplication; they implement different contracts (median scaling of raw intensities vs. control-well z-scores feeding an external report), so no finding."

## Repeatable Python source analysis

Use [source-analysis.md](source-analysis.md) for bundled AST complexity rankings
and method/field communities. Profile the authorized source without executing it,
compare nearby implementations, and record skipped syntax and unsupported
languages. Inspect evaluation order and effects behind dense expressions;
formatting and scores alone cannot establish a finding. Retain simple idioms,
generated code and cohesive declarative tables.

For cohesion candidates, show field access locations, raw and focused communities,
shared infrastructure and cross-group coupling. Confirm caller contracts, atomic
invariants and lifecycle ownership before suggesting a split. State each proposed
owner and preserve the public interface. A partition alone is insufficient.
Refer disconnected routes and forwarding candidates to `lab-technician` for
source-confirmed reachability reasoning. Any authorized simplification needs
`testing-integration-review` to compare public outcomes, failures, short-circuit
behavior, exception timing and side effects.
