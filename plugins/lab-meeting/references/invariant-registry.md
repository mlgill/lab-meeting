# Local longitudinal invariant registry

Use a state directory explicitly supplied by the review host, outside the checkout. Never put registry files into tracked source, a remote issue or a published artifact. Do not collect private runtime data or credentials. Evidence is local revision and source-location references plus concise rule rationale, not copied histories or message bodies.

At each periodic repository sweep, read the previous snapshot for the same checkout, examine bounded `git log` and `git show` output, and verify every carried-forward hypothesis against current source, tests and contracts. Include unchanged implementations. Supply the same explicit canonical repository key from host configuration across isolated worktrees. Never infer identity from a temporary checkout path; different repositories must have distinct keys. Mark incomplete/shallow history and absent earlier snapshots in the report. Never describe incomplete history as proof no prior decision exists.

Prepare a local JSON array of records with exactly these required fields:

```json
[{"id":"owned-lock-release","rule":"Only the lock owner releases the lock","source_revision":"<decision commit>","evidence":["locks.py:42; current caller and public contract checked"],"scope":"per-operation locks","exceptions":["transaction lock has a separate lifetime"],"supersedes":["unconditional-release"],"status":"current"}]
```

Use `current`, `superseded` or `uncertain`. Keep retired records with their original decision revision and link replacements using `supersedes`. Record evidence and exceptions explicitly; use empty arrays where there are none. Before publishing a finding, inspect the referenced source revision and the present caller. The configured Lab Technician makes the judgment; the script only stores it.

Run from plugin root:

```sh
uv run scripts/invariant-registry.py --repo /absolute/checkout --repository-id owner/repository --state-dir /absolute/local-review-state --evidence /absolute/local-evidence.json
```

The command writes a private snapshot keyed by the stable configured repository ID and verified HEAD revision, refuses a state directory inside the checkout, and refuses to overwrite an existing snapshot. On an unchanged revision read and revalidate the snapshot; do not rerun storage to replace evidence. On the next revision supply the full revalidated registry, including superseded decisions. Review findings should cite the decision and present divergence, propose the surviving helper and callers to migrate, and distinguish intentional exceptions. This local registry is supplementary evidence, never an alternative to current source inspection.
