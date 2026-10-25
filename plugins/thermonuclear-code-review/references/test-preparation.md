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
