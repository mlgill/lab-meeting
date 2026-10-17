# Persistent graph runtime

Both MCP frontends and every documented indexing/admin command use `scripts/code-graph.py`. It pins `codebase-memory-mcp==0.11.0` once and execs `uvx`, forwarding the supplied arguments and stdio. macOS and Linux with Python 3.9+ and `uvx` are supported; other platforms fail explicitly.

The launcher sets `CBM_RUNTIME_DIR` to the canonical `HOME/.local/state/cbm`. `HOME` must already exist, be absolute, canonical and owned by the current user. Existing HOME, `.local` and `state` directories may be mode 0755 but must not be group/world writable or symlinks. Missing managed directories are created with mode 0700. The `cbm` parent and an existing `cbm-daemon-<uid>` child must be owned mode-0700 directories. Unsafe state fails without chmod, deletion or fallback. An inherited `CBM_RUNTIME_DIR` is accepted only if it exactly matches this policy; unset a conflicting override after inspecting its purpose.

The native runtime adds `cbm-daemon-<uid>/cbm-<16-hex-key>.sock`. The launcher checks the full encoded path against the macOS 104-byte or Linux 108-byte socket field, including the terminating NUL. A long HOME fails with a diagnostic rather than switching namespaces. New files retain the upstream native permission and coordination checks; the launcher does not replace ACL, inode, lock or ownership validation inside the daemon.

This relocates only runtime rendezvous/coordination, including held cohort markers. It does not move the graph database, change cache environment variables, install global settings or add launchd/cron jobs. Use the same launcher for scheduled and interactive clients. Separate runtime namespaces must not share an active graph cache.

## Why the persistent parent matters

macOS temporary-directory cleanup can remove old coordination marker paths while a daemon still holds their inodes. A recreated path then refers to a different inode, and new clients correctly refuse to join the unverified cohort. Moving the supported runtime parent outside the system temporary tree prevents that specific cleanup mechanism; it does not disable the refusal or repair a live split cohort.

The pinned release already supports `CBM_RUNTIME_DIR` in [bootstrap.c](https://github.com/DeusData/codebase-memory-mcp/blob/v0.11.0/src/daemon/bootstrap.c) and constructs/validates the paths in [ipc.c](https://github.com/DeusData/codebase-memory-mcp/blob/v0.11.0/src/daemon/ipc.c). The launcher uses that released capability. It does not apply an unreviewed upstream patch or upgrade the dependency to address [issue #2178](https://github.com/DeusData/codebase-memory-mcp/issues/2178).

## One-time transition from older sessions

Installing the launcher does not relocate already-running clients or their daemon. Coordinate a one-time migration separately from a code review:

1. Inventory clients, daemon, active indexing and cache identity. Update all intended host/CLI entrypoints to the same launcher without starting a second namespace against the live cache.
2. Finish or stop authorized graph work, close old frontend sessions, and let the session-managed daemon exit normally. If an old process cannot drain, resolve that specific ownership condition under explicit maintenance authorization; the review workflow must not kill it or remove its lock files.
3. Verify that no old process still owns the cache or temporary runtime before starting the new launcher. Do not delete, recreate or chmod held markers as a recovery technique.
4. Start a new frontend and CLI through the launcher; verify they share the persistent parent, daemon and expected cache. Index and query a small disposable repository, then verify a fresh frontend can join. Report actual checks separately from future scheduled-run evidence.

The native daemon remains shared and session-managed. New sessions start or join it as needed; closing a frontend is not the same as stopping every client. No permanent daemon is enabled by this plugin. Do not infer successful scheduled execution, reboot persistence or long-term cleanup resistance solely from installation or one interactive check.

## Verification

Run the dependency-free launcher checks with `python3 -m unittest discover -s plugins/thermonuclear-code-review/tests -v` from the repository root. They substitute a local `uvx` executable, so they exercise argument/environment/stdio/exit/signal behavior and safety failures without downloading a package or touching a daemon.

On 2026-10-17, separate isolated-cache tests against the released 0.11.0 binary passed both before and through this launcher: two MCP frontends shared one daemon; CLI indexing while clients were connected produced 18 nodes and 18 edges; closing one frontend preserved its peer; a fresh frontend saw the same cache; terminating one frontend preserved its peer; and the last frontend's EOF allowed the session-managed daemon to stop. The launcher run used the persistent runtime policy. This verifies those observed lifecycle boundaries, not a completed future scheduled run or migration of every existing session.

## Future package updates

Change the single package pin in `scripts/code-graph.py` only after validating the candidate release, then update this plugin in both hosts. Drain the old generation's frontend clients and daemon before starting clients on the new version; changing a pin or installing a plugin does not replace already-running processes. Verify that the new clients report the expected daemon binary/build and share the intended runtime/cache, then perform an index/query check. Keep upstream updates, process termination and any maintenance scheduling explicit; the launcher does not upgrade itself, kill old processes or add a permanent service.
