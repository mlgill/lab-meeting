# Python source evidence

Run the bundled read-only helper from the plugin directory with the system Python
(3.10 or newer), or `uv run scripts/source-analysis.py ...`. It uses only the
standard library and never imports or executes reviewed code. Give explicit paths
inside the authorized scope; directory inputs recurse and list unsupported files.
Do not scan credentials, private records or unrelated repositories.

```sh
python3 scripts/source-analysis.py complexity src/package
python3 scripts/source-analysis.py cohesion src/package/model.py --infrastructure-field logger
python3 scripts/source-analysis.py reachability src/package/cli.py --entry cli:main
```

Output is JSON with `analysis`, `result`, `skipped` and `limitations`. Source spans
use one-based lines and zero-based AST byte columns. Parsing errors are reported
per file; a partial profile is not complete coverage. Syntax coverage follows the
running interpreter. The source remains untouched. No graph server is required.

## Complexity

`complexity` ranks outer expressions and functions within each file by expression
nesting depth, choices, boolean and comparison links, operations and comprehension
clauses. Calls are reported separately as possible effects, without presuming
purity. Reformatting alone does not affect these metrics. Container width does
not increase the score; a broad lookup table is ordinarily cohesive declarative
data. Scores have no failure threshold and are not comparable across languages.

The structural-review assignment compares candidates with similar repository
code, filters generated files and simple idioms, and explains the evaluation
decision a maintainer could misunderstand. Inspect nested scopes separately.
For example, `cached or (fetch() if enabled else None)` combines a short-circuit
choice, a nested choice and a possibly effectful fallback. A clearer equivalent:

```python
if cached:
    result = cached
elif enabled:
    result = fetch()
else:
    result = None
```

This preserves truthiness semantics and skips `fetch()` on a truthy cache hit.
Do not replace the first condition with `cached is not None` without a contract
that justifies changing false-value handling. In an authorized repair,
`testing-integration-review` compares outcomes, exception timing, short-circuiting
and effects at the actual callers.

## Cohesion

`cohesion` emits the bipartite method/field access edges with read/write/delete
locations, then applies greedy weighted modularity to the method projection
(weight = number of shared fields). It reports raw communities and a focused
partition excluding only fields explicitly named with `--infrastructure-field`.
Omitting that option excludes no fields. Initialization is shown separately;
its broad writes must not force every responsibility into a single cluster.
Cross-group fields remain visible, including explicitly excluded infrastructure.

Inspect raw edges and source before treating an access as a field: properties,
static methods, receiver aliases, inherited behavior and dynamic attributes need
manual verification. Direct method calls are not field edges; their effects and
inter-method coupling must be checked separately. No transitive ownership is
inferred. A shared logger may obscure parsing/cache groups; exclude it explicitly
only after verifying its role. Shared state is never automatically dismissed.

A partition is a candidate, not a split recommendation. A class with separate
`reserve()` and `commit()` methods may maintain one atomic capacity invariant;
separating their state could create an unsafe transition despite attractive
graph clusters. Compare callers, invariants and lifecycle boundaries. For a real
split, name each field's owner, operations and surviving public interface,
explain the coupling removed, and request behavioral validation during repair.

## Reachability candidates

`reachability` requires supported entry points as repeated `--entry
file_stem:function` arguments. Inputs must have unique file stems. The analyzer
resolves only direct calls between top-level functions in the same file. It
reports traversed edges, unresolved calls, simple argument-forwarding candidates
and functions with no route in this limited graph. It does not trace module
execution, imported calls, methods, aliases, values, guards or configuration.
Decorated functions are marked; registrations may also occur elsewhere.

The `lab-technician` assignment must trace real supported entries and verify
source, using graph discovery when available. Absence from this graph proves
nothing about dead code. Try to disprove every candidate through external callers,
dynamic registration, supported older inputs, recovery and compatibility
contracts. For an impossible fallback, supply the actual validation and
contradictory guard; this tool performs no value proof. A forwarding candidate
may preserve error boundaries, stack inspection, API compatibility or effects.
Identify the smallest deletion, surviving implementation and callers to redirect
only after those checks. Mark unresolved routes as coverage limits. Review is
read-only; any repair requires authorization and output/failure/effect comparison
by `testing-integration-review`.
