# Prepare declared test dependencies

Before deferring executable checks because a test runner, import or declared test
dependency is missing, inspect the repository's setup instructions, CI commands,
manifests, lockfiles and tool-version declarations. Resolve the supported working
directory, package manager, runtime version, test dependency groups or extras, and
test command from that evidence. Do not guess package names or silently choose
versions, groups or defaults when the repository leaves them ambiguous.
Trace the checks' actual imports and entrypoints to their owning component
manifests; a repository-root manifest may not contain a nested test toolchain.
Prepare that declared dependency closure rather than treating an unrelated root
install or globally available runner as sufficient.

Use the review's isolated worktree and a disposable environment owned by this
task. Respect repository exclusions and the invoking user's installation rules.
Reuse explicit current-task or standing authorization when it covers this exact
setup; review or repair authority alone does not authorize package installation.
If additional approval is required, prepare the concrete command, destination and
reason before asking. A scheduled run without that approval records the blocker
and defers the affected checks; it must not repeatedly prompt or claim a clean run.

When authorized, run the repository's documented locked or frozen preparation
command, including its declared test dependencies. Keep installed project
environments and build outputs task-owned and isolated. Standard package-manager
download caches and documented browser-test caches may be reused under existing
authority; they are distinct from another checkout's or running service's
environment, or a private authenticated browser profile. Do not upgrade dependencies,
rewrite manifests or lockfiles, install globally, or reuse an environment belonging
to a running service or another checkout. If no reproducible setup is documented,
or preparation would require those changes, report that concrete gap rather than
inventing an install strategy. Inspect install hooks and external-service needs
against the task's authority; dependency preparation does not authorize live
effects. Do not add custom timeouts or silent configuration defaults.

After successful preparation, retry the affected test command from the documented
directory through that project's declared environment. A no-install/no-sync test
command is appropriate only after that environment has actually been prepared;
an arbitrary interpreter or installed tool/service environment proves no such
setup. Record the source revision, setup authority, runtime/tool versions,
environment location, actual setup and test commands, exit status/results and any
remaining coverage limit in the review report or run record. Distinguish missing
or failed preparation from a test/application failure after setup, and from a
passing test. An initial missing-dependency error is not a product defect or a
reason to defer without attempting the authorized setup. A failed setup is not
evidence that application tests failed; retain its actionable blocker without
repeating the same unsuccessful attempt absent new evidence.

## Execute and retain declared checks

For a repository opting into configured
[executable checks](review-configuration.md#opt-in-executable-checks), use the
cycle's `run-check` operation after its isolated checkout is prepared:

```json
{"op":"run-check","repository":"example","check":"declared-tests"}
```

The launcher reads the exact declaration from its resolved configuration, runs
the existing setup argv from the declared directory, then runs the test argv
only after successful setup with unchanged source/lock identity. It adds no
timeout, scheduler, environment manager, package selection or global installation.
Commands own their declared task-local environments and existing package-manager
semantics. Environments from other checkouts do not establish preparation here.

Results and private logs live inside the existing run directory and are stored
as hash-bound `check_results` references in its repository and final record. The
structured result includes exact commands, setup/test exit codes and states,
source revision, tracked-diff digest, identity-file hashes, authority artifact
hash and resolved checkout path/device/inode. It distinguishes `passed`,
`setup-failed`, `test-failed` and `forbidden`. A missing executable is a setup
failure, not an application failure. Forbidden commands are explicitly
unattempted. Setup changes to tracked source or manifests/locks invalidate
coverage and prevent the affected test from running. Changed source after a test
also invalidates its result.

`record` and `finish` validate every declared check's result, original logs,
declaration, current source/locks, authority and exact checkout identity. Another
checkout or stale result cannot certify the new environment. Re-run after a
relevant source/lock/authority change and re-record if the execution changed
after recording. A `deferred` record certifies nothing and needs no check
evidence, so a check that cannot start (for example a declared cwd or identity
file that no longer exists) can be recorded as deferred; any other status still
needs a passed check. A repository whose checkout
preparation itself failed remains explicitly unavailable; no check result or
test claim is fabricated for its absent source.

The cycle summary derives the preparation/check portion from stored results:
each check has `id`, `state`, `setup` and `test`. Pending execution is `not-run`;
changed or invalid evidence is `stale`. A setup failure or evidenced prohibition
can justify limited coverage without inventing an application failure. These
results do not replace independent review, meaningful test selection or judgment
about whether a real failure requires more authorized work.

The repository's `coverage_status` is derived as `complete` only when every
declared check passed; otherwise it is `deferred`. Nonpassing checks cannot be
recorded or finalized as `no-op`. Even when source PR delivery has a separate
successful status, deferred executable coverage keeps the run's outcome
`completed-with-deferrals` and the repository's existing ledger `retry_required`.
An unchanged repository remains selected on the next ordinary pass. No immediate
retry loop or repeated prompt is introduced; a configured prohibition remains
explicitly unattempted until its authority changes.

For direct local use outside a review cycle, the same runner accepts an explicit JSON
check declaration and an existing evidence directory:

```sh
uv run ABS_PLUGIN/scripts/review-check.py --worktree ABS_TASK_CHECKOUT --check ABS_CHECK.json --evidence-directory ABS_PRIVATE_EVIDENCE
```

It returns a structured outcome and its result path, including failed setup/test
outcomes. Exit zero means execution was recorded; read `state` to assess the
outcome. A direct CLI result does not populate or satisfy a cycle's
record. The cycle runs and stores its own evidence. Retain private logs locally;
do not copy arbitrary tool output into provider issues or public reports.
