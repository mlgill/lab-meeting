# Repository discovery reports

Use this format only for an explicitly requested repository audit or improvement discovery. Existing diff-review outputs remain unchanged. A snapshot report is a separate document type, not a pull-request verdict.

Before inspecting, name the repository, exact reviewed commit, dirty state, bounded paths/workflows and chosen reviewer. If the working tree is dirty, review an isolated committed checkout or explicitly include the patch and its identity; a commit alone cannot identify modified bytes. For a source snapshot without Git metadata, set commit to null and identify the supplied directory and its manifest/content hash in artifact; do not invent a commit. Record exclusions and stop when the requested boundary has been covered. Do not infer permission to audit every repository from one repository request.

For each candidate, try to disprove the failure using actual callers, guards, tests and documented contracts. Explain the concrete trigger, consequence, existing mitigation, proposed small fix and remaining uncertainty. Mark attribution as existing, introduced by a separately named range, or unknown. Existing debt can justify a discovery candidate without being a regression in an unrelated diff. Rank a few candidates by [proportion](proportion.md), then consequence, evidence strength and cost; do not fill a quota. Style preferences and absent tests without a demonstrated failure mode do not qualify.

Lead with the human findings and inspection limits, then emit this separately tagged JSON document. Use the skill's existing severity vocabulary, and use an empty findings array for no substantial issue:

```json
{"schema_version": 1, "report_type": "repository-discovery", "review": "<skill name>",
 "snapshot": {"commit": "<full SHA or null>", "artifact": "<snapshot path and content hash, or null for a Git checkout>", "working_tree": "clean|patch:<artifact identity>|not-applicable"},
 "scope": {"paths": ["relative/path"], "excluded": ["uninspected scope"]},
 "graph": "current|not-used|stale|unavailable",
 "findings": [{"file": "relative/path", "line": 42, "severity": "<skill severity>",
   "attribution": "existing|introduced|unknown", "summary": "<=120 characters",
   "evidence": "trigger and observed consequence", "disproof": "mitigations checked",
   "verification": "performed check or explicit unverified limit"}]}
```

Use JSON null, not the string "null", for unavailable commit or inapplicable artifact fields.

A consumer must dispatch on `report_type` before parsing this shape. Do not feed discovery records to legacy diff-only graders or publish old-debt findings as newly introduced PR regressions. This is an additive report type; it changes neither legacy diff keys nor severity labels.
