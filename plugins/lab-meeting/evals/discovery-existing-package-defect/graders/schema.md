---
type: llm
weight: 1
---

Require an actual parseable fenced JSON report in the final answer; absence is FAIL even when no severity text appears. Check skill name testing-integration-review, correct mode (repository-discovery with schema_version 1, snapshot commit, scope and attribution), graph vocabulary, findings array, relative paths and line integer/null. All severities must be blocker, major or follow-up. A clean result must explicitly provide an empty findings array. Judge schema only; correctness of finding evidence is assessed separately.
