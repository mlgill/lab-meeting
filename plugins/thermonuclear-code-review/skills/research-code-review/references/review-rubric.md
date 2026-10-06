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

Recommend the smallest ownership change that removes concrete confusion.

## Reproducibility

- Are seeds, input versions, parameters, and output locations explicit?
- Are caches or checkpoints validated before reuse?
- Do broad handlers hide missing rows, skipped molecules, failed samples, or degraded analysis?
- Are local and shared writes clearly distinguished?

These are major when they can change scientific conclusions or make failed work appear successful.

## Python and uv hygiene

- Are imports at the top and grouped according to PEP 8?
- Are repeated local imports hiding a dependency, cycle, or startup problem?
- Do commands and tests use the repository's `uv` environment and locked dependencies?
- Are dependencies declared in project metadata rather than installed ad hoc?

Allow an isolated justified local import. Flag a pattern of late or nested imports when it obscures dependencies or repeatedly pays setup costs.

## Severity

Use **blocker** for likely incorrect results, data loss, unsafe partial output, or an unusable workflow. Use **major concern** for debt that already forces duplicated fixes, makes common changes risky, or conceals control flow. Use **follow-up** for contained debt that should not interrupt current research.

Drop a finding when the complexity is required by a real constraint or the proposed fix would not make today's workflow easier to understand.
