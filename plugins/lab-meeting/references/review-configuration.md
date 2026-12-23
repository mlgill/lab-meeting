# Repository review configuration

`scripts/review-run.py` validates one explicitly selected TOML file and prints a
resolved run as JSON. It does not invoke reviewers, change repositories, contact
remotes, open or merge PRs, or register schedules. All supported hosts use this same helper.

Use `uv run --no-project /absolute/plugin/path/scripts/review-run.py ...`.
The PEP 723 script needs Python 3.11+ and no external Python dependencies. Resolve
also needs Git. Paths below are examples, not automatically discovered locations.

## One configuration source

The recommended machine-local file is
`~/.config/lab-meeting/review.toml`. Always pass `--config`;
the helper never searches the home directory, current repository, environment,
or other files for settings. An alternate explicit file replaces this selection;
it is never layered over it. Do not put credentials in this file.

```toml
schema_version = 1
machine = "your-machine-name"

[repositories.example]
path = "/absolute/path/to/checkout"
remote = "https://github.com/owner/repository.git"
personas = ["structural-review", "testing-integration-review"]
exclude = ["vendor/"]

[jobs.inspect-package]
repository = "example"
scope = "package entry points and integration tests"
delivery = "review"

[jobs.inspect-package.schedule]
enabled = false
```

The example contains no fix budget. Repository entries without any jobs are
valid. Replace the machine value with the exact result of `platform.node()` on
the execution machine, and use existing durable checkouts. The helper never
creates, clones, discovers substitutes for, or updates a checkout.

### Schema version 1

Unknown keys are rejected at every level, including unused repositories/jobs.
Strings must be nonempty. Arrays cannot contain duplicate values. Booleans do
not count as integer budgets.

| Location | Fields |
| --- | --- |
| Root | Required `schema_version = 1`, nonempty `repositories` table. Optional `machine` string, absolute `state_dir`, `model_policy`, `model_registry`, absolute `priorities` path, and `jobs` table. |
| `repositories.ID` | Required absolute `path` and nonempty `personas` array. Optional `remote` string, `exclude` string array (may be empty), `model_policy`, explicitly declared `checks`, and `outcome_sources`. |
| `repositories.ID.outcome_sources` | Required positive integer `window_days` and at least one of `paths`, `commands`. Required together with the `operational-outcome-review` persona; see [outcome sources](#outcome-sources-and-priorities). |
| `jobs.ID` | Required exactly one of `repository` ID or nonempty unique `repositories` ID array, plus `scope` string and `delivery`. Optional `personas`, `max_issues`, `max_prs`, `max_filed_issues`, `final_review`, `model_policy`, `repository_model_profiles`, `priorities`, `selection`, `refresh`, `schedule`, `architecture`. |
| `jobs.ID.schedule` | Required boolean `enabled`. Optional nonempty `cadence` and valid IANA `timezone` strings. |

Named jobs require root `machine` and their repository's `remote`, even for
review-only jobs. A configured repository selected directly with `--repo` may
omit these identity checks; their absence is visible in the output. No named
job may use an unbound machine or remote.

Supported personas are `structural-review`, `research-code-review`,
`scientific-validity-review`, `testing-integration-review`, and
`operational-outcome-review`. The helper
validates these names; it does not decide whether a persona is appropriate or
scientifically calibrated. Each repository retains its own personas unless an
explicit job list replaces them for every selected repository. The list is
never automatically expanded.

Delivery values express the authorized stopping point: `review` (findings only),
`fix` (local changes), `commit`, `pr`, or `merge`. A non-review run requires an
explicit nonnegative integer `max_issues`. Optional `max_prs` is a separate
nonnegative integer ceiling, covering new and existing PRs worked on. Zero is
valid. These are ceilings, never required finding counts. Omitting `max_prs`
means no separate numeric PR ceiling was supplied. It never creates a default
or overrides the new-finding issue ceiling. The helper previews these limits; the executing
agent enforces them when selecting work. For a job selecting several repositories,
`scope`, `delivery`, `max_issues`, `max_prs`, and `final_review` apply once to the
whole run. A five-issue allowance permits at most five newly discovered underlying fixes
across all selected repositories, not five in each. Outside an architecture rotation, verified startup backlog
repairs are excluded from `max_issues`, as
[Repository Improvement](../skills/repository-improvement/SKILL.md) describes.
`max_issues = 0` disables all implementation, including backlog repairs. There is no quota to fill. Repository entries
cannot define separate budgets or stopping points.

`final_review` is an optional boolean for an independent review of the resulting
patch. `merge` delivery requires an explicitly supplied `true`; omission or
`false` is an error. Other delivery modes leave it unspecified when absent.
Repository-specific checks and the user's approval requirements still apply;
successful configuration resolution is not permission to merge.

`scope` and `exclude` are instructions to the reviewer; the helper does not
interpret patterns or filter files. Keep exclusion meaning unambiguous in the
scope and follow existing repository instructions.

### Optional architecture rotation

A refreshed PR or merge job can enable [snapshot review](review-cycle.md#architecture-rotation) alongside incremental review. Each named group covers a specific boundary in two to four distinct job repositories. Cover every job repository. Multiple groups may share members with different focuses. Complexity is a relative estimate from 1 to 5. Set both ceilings on the job and both additional ceilings here. Zero on the job disables that activity in both lanes.

```toml
[jobs.weekly.architecture]
max_filed_issues = 4
max_issues = 4

[jobs.weekly.architecture.groups.delivery]
repositories = ["source", "consumer"]
focus = "Trace retry and delivery from queue to consumer receipt."
complexity = 4
```

Run `scripts/review-cycle.py preview-architecture --config FILE --job weekly --host-application NAME` for a read-only projection. One manual or scheduled cycle selects one group. New groups go first. Score by turns since substantive success plus complexity, two for outstanding work, three each for documented impact and unsettled ownership. Break ties by longest wait then name. After a full rotation's wait the oldest attempted group takes priority over the score. A change to membership or focus starts fresh coverage. Intake does not participate.

### Opt-in executable checks

Repositories may declare a nonempty `checks` array. Each entry requires exactly
`id`, relative `cwd`, nonempty argv arrays `setup` and `test`, nonempty unique
`identity_files` containing the tracked manifests, lockfiles and existing setup
scripts, and `authorization`. IDs must be unique within the repository. No command
or dependency is inferred. Absolute or parent-traversing checkout paths reject.

```toml
[[repositories.example.checks]]
id = "declared-tests"
cwd = "."
setup = ["bash", "scripts/setup-tests.sh"]
test = ["bash", "scripts/test.sh"]
identity_files = ["package.json", "package-lock.json", "scripts/setup-tests.sh", "scripts/test.sh"]
authorization = { disposition = "authorized", reason = "Explicit task-owned locked setup authority", evidence = "/absolute/private/review-policy.md" }
```

Resolve these commands from the repository's own manifests/setup instructions;
examples are not setup recommendations. Keep consumer-specific command choices
and authority in the invoking configuration. `authorization` requires exactly
`disposition` (`authorized` or `forbidden`), nonempty `reason`, and an absolute
path to a nonempty evidence file. A specific authority, security or runtime
incompatibility boundary uses `forbidden` with that evidenced reason; it runs
neither command. This declaration is not a new approval mechanism and grants no
permission beyond the invoking user's authority. It must cover hooks, public
downloads and task-local destinations while preserving exclusions and user-only
gates. No global installs, upgrades, live service operations or new timeouts are
authorized by opting in.

Use the cycle's `run-check` operation for these declarations; see
[test preparation](test-preparation.md#execute-and-retain-declared-checks).
Repositories without `checks` retain their existing behavior. An older package
rejects the new key, so release the reviewed producer and its private configuration
companion together before enabling it. No scheduler or separate ledger is added.

### Outcome sources and priorities

[`operational-outcome-review`](../skills/operational-outcome-review/SKILL.md)
starts from records of what a repository's operations did. A repository that
lists this persona must declare `outcome_sources`, and a repository that declares
`outcome_sources` must list the persona; either one alone is an error. A job-level
or `--persona` selection of the persona for a repository without sources is also
an error.

```toml
[repositories.example]
path = "/absolute/path/to/checkout"
remote = "https://github.com/owner/repository.git"
personas = ["testing-integration-review", "operational-outcome-review"]

[repositories.example.outcome_sources]
window_days = 14

[[repositories.example.outcome_sources.paths]]
id = "run-history"
path = "/absolute/state/history.json"

[[repositories.example.outcome_sources.paths]]
id = "run-reports"
path = "/absolute/state/runs/*/report.md"

[[repositories.example.outcome_sources.commands]]
id = "health-audit"
argv = ["/absolute/bin/tool", "audit", "--json"]
read_only = true
```

- `window_days`: required positive integer; the period of records the review considers.
- `paths`: nonempty array. Each entry has exactly `id` and absolute `path`. A
  path names a file, a directory (its direct files are read), or a `*` wildcard
  pattern. The recursive `**` wildcard is rejected. `~` is not expanded. A log
  of operator corrections or of messages sent to the operator is an ordinary path.
- `commands`: nonempty array. Each entry has exactly `id`, nonempty string array
  `argv`, and `read_only = true`. Any other `read_only` value, or its absence, is
  an error: the declaration is the configuration owner's statement, made after
  reading the command's source, that it writes nothing and contacts no service.
  The helper cannot verify that statement.
- Source `id` values are lowercase letters, digits and hyphens, unique across
  both arrays of one repository. Reports cite sources by `id`.

The helper validates these declarations and never reads a source or runs a
command; `validate` and `resolve` do not require a source to exist. The reviewing
agent reads the paths and runs only the declared commands, with exactly these
arguments. A source that is unavailable at review time is reported and the
review continues.

`priorities` is an absolute path to the owner's priorities document, at the root
or on a job; a job value replaces the root value for that job. It is optional and
has no default path. Every reviewing persona and the repair skill rank by it, as
[proportion](proportion.md) describes. Resolution returns a configured path in
`values` with its source and requires an existing nonempty file, whichever
personas are selected. When it is absent, resolution output is the same as
before: the reviewers use the plugin's
[neutral levels](../skills/operational-outcome-review/references/priority-levels.md)
and name them in their reports, and `unspecified` lists `priorities` only when
the outcome persona is selected. The plugin ships no person's priorities. The
path is not part of the changed-or-pending comparison, so naming or moving the
document does not reselect any repository for code review.

In a lifecycle job with `selection = "changed-or-pending"`, a repository with the
outcome persona is reviewed on every run; see
[outcome-only selection](review-cycle.md#outcome-only-selection).

Schedule metadata does not register or synchronize a schedule. Both boolean
values validate, but the runtime must reject scheduled invocation unless
`schedule.enabled` is explicitly `true`. A disabled job can still be previewed
or invoked manually. Cadence text is not parsed as a scheduler expression.
Changing metadata alone does not activate a scheduler; activation is separate.

## Reproducible lifecycle jobs

A lifecycle job supplies root `machine` and absolute `state_dir`, every selected
repository's `remote`, and explicit job `selection` and `refresh`. Selection is
`all` or `changed-or-pending`; refresh is `remote-default`. The configuration
helper validates these policies without performing refresh or selection itself.
There are no implicit policy values or state locations. Legacy single-repository
previews do not require these lifecycle-only fields. The launcher creates
`state_dir` with mode 0700 on the job's first run; a directory created by hand
must be owned by the user who runs the launcher and have mode 0700, or every
launcher command refuses it.

For example, after defining `example` and `another` repository entries:

```toml
# At the root, before repository/job tables:
state_dir = "/absolute/path/to/review-state"

[jobs.weekly]
repositories = ["example", "another"]
scope = "maintainability and correctness of the configured repositories"
delivery = "pr"
max_issues = 5
selection = "changed-or-pending"
refresh = "remote-default"

[jobs.weekly.schedule]
enabled = false
```

This example authorizes opening PRs for human review and supplies one global
five-new-finding ceiling, with verified startup backlog repairs tracked separately. It supplies no separate PR cap, shared persona override,
final-review setting, or cadence. It does not enable recurring execution.

The reusable `resolve_cycle(config_path, job_id)` function returns:

- `selection`: absolute config path, job ID, and ordered repository IDs.
- `values` and `sources`: global settings and their exact config origins,
  including machine, state directory, policies, and only supplied optional values.
- `repositories`: ordered entries containing `id`, repository `values` and
  `sources`, and `verification`. Persona overrides appear here; global budgets
  and delivery settings are not copied into repository entries.
- `unspecified`: absent optional global `max_issues`, `max_prs`, `max_filed_issues`, `final_review`,
  and `schedule` fields.

Every lifecycle checkout is verified before a result is returned. In addition
to the identity checks below, its origin push URL must be exactly the configured
remote and is returned as `verification.push_origin`. The helper performs no
network access, state creation, discovery, cloning, or source writes. The result
remains `status: resolved` and `execution: preview_only`. A runtime consumes this
resolved contract to execute its separately implemented lifecycle.

## Validate and preview

```sh
uv run --no-project /absolute/plugin/path/scripts/review-run.py validate \
  --config ~/.config/lab-meeting/review.toml

uv run --no-project /absolute/plugin/path/scripts/review-run.py resolve \
  --config ~/.config/lab-meeting/review.toml \
  --job inspect-package
```

`validate` checks all schema entries and references, without reading checkouts.
Its output says `valid_schema` and `checkout_verified: false`. `resolve` first
validates the complete file, then checks the selected checkout(s). The path
must be an existing Git checkout root with a valid HEAD. Symlinks are resolved
for the root comparison. If configured, the machine must match `platform.node()`
exactly and origin must expose exactly the configured URL via
`git remote get-url --all origin`. URL rewriting in Git therefore applies;
SSH and HTTPS spellings are not treated as equivalent. These are local checks,
not proof of remote accessibility or up-to-date branches. Origin verification
covers fetch URLs only; separate push URLs can exist. Before pushing or opening
a PR, the executing agent must verify the actual delivery remote and provider
owner/repository, along with authorization for that destination.

For direct requests and jobs using `repository`, JSON includes `selection`, effective `values`, per-field `sources`,
`unspecified` optional fields, and `verification` containing checkout, host,
HEAD, and checked origin when present. `execution: preview_only` distinguishes
resolution from running a review. Errors go to stderr and exit with status 2;
successful validation or preview exits 0. Jobs using `repositories` return the
multi-repository lifecycle shape described above, requiring its explicit fields
even when the array contains one repository. `resolve_cycle` accepts either job
selection spelling and always returns the lifecycle shape.

## Explicit invocation overrides

Select a repository without a named job by supplying both scope and delivery:

```sh
uv run --no-project /absolute/plugin/path/scripts/review-run.py resolve \
  --config ~/.config/lab-meeting/review.toml \
  --repo example --scope 'selected parser and its callers' --delivery review
```

For a job or repository selection, `--persona NAME` (repeatable), `--scope`,
`--delivery`, `--max-issues`, `--max-prs`, and `--final-review` /
`--no-final-review` replace just those values for the current invocation. A
persona override replaces the whole list. Every override is shown with its CLI
source and never edits the file. Supply only overrides authorized by the user;
the helper cannot authenticate an instruction. A saved invalid job cannot be
repaired by an override: correct the central file first. Configured paths,
machine bindings, and remotes cannot be overridden by CLI flags.

## Fully explicit direct requests

No configuration file is needed for a standalone invocation:

```sh
uv run --no-project /absolute/plugin/path/scripts/review-run.py resolve \
  --path /absolute/path/to/checkout \
  --persona scientific-validity-review \
  --scope 'independence assumptions in the statistical analysis' \
  --delivery review
```

Direct fixing uses `--delivery fix` (or the requested later stopping point) and
`--max-issues` with the user's chosen allowance. Optional `--max-prs` uses the
user's separate allowance. Direct invocations may also supply `--machine` and
`--remote` to verify identity. No example allowance is built in.

The helper is optional for a fully explicit direct request, including review
of a source snapshot without Git metadata. Such reviews apply the persona
instructions directly and record the requested scope and delivery. The helper's
Git-root requirement does not restrict the persona itself or require a
coordinator. Source-only reviews must not claim the helper verified a checkout.

## Explicit model policy (0.6.1)

Model selection and reasoning effort are separate optional settings. No model
catalog or default is embedded. Existing configurations without a policy return
empty role/persona assignments and leave selection explicit to the caller.

```toml
[model_policy.roles.reviewer]
model = "HOST_MODEL_ID"
reasoning_effort = "medium"
[model_policy.roles.implementer]
model = "HOST_IMPLEMENTATION_MODEL_ID"
reasoning_effort = "medium"
[model_policy.roles.organizer]
model = "HOST_ORGANIZER_MODEL_ID"
reasoning_effort = "medium"
[repositories.example.model_policy.roles.reviewer]
model = "HOST_REPOSITORY_MODEL_ID"
[repositories.example.model_policy.personas.testing-integration-review]
reasoning_effort = "high"
[jobs.inspect-package.model_policy.roles.reviewer]
reasoning_effort = "medium"
```

Replace example model IDs with exact IDs supported by the execution host. Root
`model_policy` accepts only `roles`; repository and job policies accept `roles`
and `personas`. Role names are `reviewer`, `implementer`, `organizer`, and `investigator`; an
independent final reviewer uses `reviewer`. Persona names are the supported
review personas. Assignments accept only `model` and `reasoning_effort`; either
field may inherit separately. Empty policies/tables are errors. Model IDs must
be nonempty identifier strings without whitespace; effort strings are `none`,
`minimal`, `low`, `medium`, `high`, `xhigh`, `max`, or `ultra`. These are syntax
checks, not a claim that a particular model/effort pair is available on a host.

Resolution overlays root role, repository role, repository persona, job role,
then job persona. A reviewer role supplies each selected persona's starting
assignment. A job reviewer override therefore replaces that field for all
selected personas before job persona overrides. `resolve_cycle(config_path,
job_id, model_policy=...)` accepts a final explicit task policy with role then
persona overlays. CLI `resolve --model-policy '{"roles":{"reviewer":{
"reasoning_effort":"high"}}}'` supplies the same task layer without editing
configuration. Each effective configured assignment requires both fields after
inheritance; missing values fail resolution. Schema-only validation checks
policy syntax; resolution checks effective completeness.

### Shared model registry

For a single source of approved provider choices across jobs, put `model_registry`
at the TOML root and name an adjacent JSON file. The file must be a regular
file in the configuration directory. Use profile names for every assignment.

```toml
model_registry = "scheduled-models.json"

[model_policy.roles]
reviewer = { profile = "strong" }
implementer = { profile = "strong" }
organizer = { profile = "strong" }
investigator = { profile = "strong" }

[jobs.inspect-package.repository_model_profiles.example]
testing-integration-review = "strong"
```

Replace these example identifiers with the exact approved models and efforts
for each host. The catalog is an explicit allowlist. Its contents need separate
verification against the installed providers.

```json
{
  "version": 1,
  "shared_host": "codex",
  "catalog": {
    "codex": {"A": ["high"]},
    "claude": {"B": ["high"]},
    "antigravity": {"C": ["high"]}
  },
  "choices": {
    "a": {"provider": "codex", "model": "A", "reasoning_effort": "high"},
    "b": {"provider": "claude", "model": "B", "reasoning_effort": "high"},
    "c": {"provider": "antigravity", "model": "C", "reasoning_effort": "high"}
  },
  "profiles": {"strong": {"codex": "a", "claude": "b", "antigravity": "c"}},
  "jobs": {}
}
```

The four root roles above are required in this mode. The optional
`comprehension-reader` can be scoped to a job. Each layer replaces a whole
profile. A job may apply one last persona override in
`repository_model_profiles.REPO` for a repository and persona that job selects.
Literal assignments, `hosts` tables and invocation model overrides are rejected.
Profiles referenced by review must name one choice for each of the three hosts.
Each choice must belong to that host. Other jobs can use single-host profiles.
Lab Meeting ignores the registry's private `jobs` object.

An unhosted preview uses `shared_host`, which also supplies the common review
baseline. Every cycle start requires the actual host. Each role and persona
records its `profile`, `choice`, `provider`, values and source. The run pins
these assignments and the registry SHA-256. The packet marks this evidence
as `configured`. Record actual dispatch separately in the review reports.

### Per-host-application overrides

One job definition can be run by more than one host application (see
[assistant adapters](assistant-adapters.md)), and model IDs are specific to each.
Without a registry, any `model_policy` table may carry an optional `hosts` table keyed by host
application, `codex`, `claude`, or `antigravity`; any other key is an error. Each entry is a
policy of the same shape as its parent (`roles` at the root; `roles` and
`personas` for a repository or job) and cannot nest another `hosts` table.

```toml
[model_policy.roles.reviewer]
model = "HOST_MODEL_ID"
reasoning_effort = "medium"
[model_policy.hosts.claude.roles.reviewer]
model = "OTHER_HOST_MODEL_ID"
[repositories.example.model_policy.hosts.claude.personas.testing-integration-review]
reasoning_effort = "high"
```

Keys outside `hosts` keep their meaning and apply to every host application. A
`hosts.NAME` entry is read only when resolution is told the host application:
`resolve --host-application NAME`, `resolve_cycle(..., host_application=NAME)`,
or a cycle started with a stated host application. It is then applied directly
after the policy that contains it, so the order is root, root host, repository,
repository host, job, job host, task, task host; roles still precede personas
within the root/repository group. Without a stated host application every
`hosts` table is ignored and resolution is exactly what it was before this key
existed; the result then names no `host_application`. Completeness is checked on
the effective assignments. With a stated host application, each lifecycle
repository also returns `model_assignments_shared`, the assignments without any
host override, which the cycle uses for its changed-or-pending comparison so
that alternating host applications do not reselect unchanged repositories.

Resolved single-repository output and each lifecycle repository contain
`model_assignments.roles` and `.personas`; each assignment has `values` and
per-field `sources`. Cycle packets preserve these assignments and
provenance. The launcher does not dispatch agents or enforce model choices.
Before dispatch, the executing agent must verify host support for the resolved
pair, use that pair, and record the pair actually used in each persona report,
or that the host did not confirm it. Do not silently fall back if the host shows
a different pair; report the gap and obtain an explicitly authorized replacement. Higher effort or a different model
requires the task's rationale and an explicit override, not a changed default.

An optional job/run `max_filed_issues` is a nonnegative integer filing ceiling,
separate from the `max_issues` implementation allowance. `--max-filed-issues`
overrides it for a preview. It has no default. The executing agent enforces the
filing ceiling before publication and verifies authored issue content and exact
provider readback. The launcher reads issue snapshots and verifies
reported new issue numbers against refreshed provider state and the shared filing
ceiling; it does not write issues or judge semantic duplicates or content safety. For an
issue-first review, explicitly select `delivery = "review"`, `max_issues = 0`
and the requested `max_filed_issues`; do not implement findings in that pass.

## Operational intake jobs (0.9.1)

[Operational defect intake](../skills/operational-issue-intake/SKILL.md) reuses
explicit job routing, scope, filing allowance and model policy in targeted
`intake` mode. Its caller supplies the job ID and sanitized symptom. Multiple
repository IDs are possible owner routes, not a mandate to review every repository
or persona. Configure a complete `investigator` role with model and reasoning
effort. There are no role defaults; intake needs no implementer/reviewer roles.

Configure operational intake jobs with these explicit settings (the filing ceiling
is an example chosen for this job, never a default):

```toml
[jobs.operational-intake]
repositories = ["owner-source"]
scope = "Investigate the observed operational defect and file a sanitized repair plan"
delivery = "review"
max_issues = 0
max_filed_issues = 3
final_review = false
selection = "all"
refresh = "remote-default"

[jobs.operational-intake.schedule]
enabled = false
```

Intake is report-only regardless of stale repair-enabled configuration; see the
[intake skill](../skills/operational-issue-intake/SKILL.md). Missing
`max_filed_issues` or investigator assignment is a configuration gap.

An embedded intake job keeps `schedule.enabled = false` because the existing
source scheduler invokes it within an authorized turn; this activates no second
schedule.

Review cycles support explicit `delivery = "merge"` with `final_review = true`;
see the [merge delivery protocol](review-cycle.md#explicit-merge-delivery) for
agent-owned guarded merging and read-only runtime verification. This setting
authorizes no deployment or live configuration change.


### Selective personas within one job

`jobs.ID.repository_personas` maps repository IDs already selected by that job
to complete persona lists. Each entry replaces that repository's selection for
this job only, after `jobs.ID.personas` and before invocation `--persona`.
Other repositories and jobs retain their existing selections. An operational
outcome reviewer still requires the repository's declared outcome sources.
The six accepted skill IDs include `lab-technician`.

```toml
[jobs.weekly.repository_personas]
example = ["structural-review", "testing-integration-review", "lab-technician"]
```

The optional `model_policy.roles.comprehension-reader` assignment selects a
fresh-context reader for blinded comprehension. It follows the same explicit
model/effort and host inheritance rules as other roles; it never inherits the
reviewer role. If absent, skip only the blinded check and report that limitation.
Use only an explicitly authorized source excerpt, without author explanations,
findings, history or proposed answers. Keep provider choices in private policy.


With `selection = "changed-or-pending"`, an otherwise unchanged repository that
selects `lab-technician` still receives a historical review on each eligible job
run. Its required reports cover the Lab Technician and, when selected, the
operational outcome reviewer. This narrow sweep preserves the last full code
review baseline; changed or pending repositories still receive every configured
persona. It does not change schedules or select the persona for other jobs.
