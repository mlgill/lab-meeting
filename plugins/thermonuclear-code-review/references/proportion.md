# Proportion

Read this before deciding what to report, file, select or repair. It decides what is worth a finding; each skill keeps its own expertise and evidence bar.

## Stakes first

Before listing defects, state what the project is for, who uses it and what its failure costs. Take this from the request, the job `scope` and the repository's own instructions. A personal or internal tool with one user is held to "works, simple, safe from serious harm", not to the standard of a public library.

When the resolved settings name a `priorities` document, read it and rank by it. When none is configured, use the [neutral levels](../skills/operational-outcome-review/references/priority-levels.md) and say so.

## Order of attention

1. **Structural**: causes of repeated failure or needless stops, complexity that outweighs its purpose, and missing or broken primary paths.
2. **Normal use**: defects on paths that run in ordinary operation.
3. **Occurred**: defects that have happened, with evidence: an issue, a run record, a failing test, a report.
4. **Hypothetical**: edge cases with no evidence that they occur.

Report a hypothetical edge case only when its consequence would be serious and irreversible: data loss or mass deletion, acting or sending on someone's behalf wrongly, money, exposure of credentials or private data, or unsafe deployment. Otherwise it is not a finding, at any severity, and is not filed or selected to use up an allowance.

## Remove before adding

When a fix would add a check, guard, record or test, first ask whether removing or simplifying something fixes the cause. Prefer that, and say what the fix removes.

When complexity is itself causing failures, report the simplification as a finding in its own right: name what can be deleted and what would be lost.

Agents skip or misread long prose; scripts run the same way every time. A fixed procedure written as prose for an agent to carry out step by step (command sequences, record-then-verify steps, closeout bookkeeping), or a rule that restates what a script already enforces, is a finding in its own right: name the script that would replace it or the rule to delete, and how many words it removes.

A reviewer of a repair may reject one that adds a new stop, check or record for a cause below the highest priority level.

## Length

A short review with three findings that matter beats a long one. When a period or change has nothing worth filing, say so explicitly; that is a complete review.
