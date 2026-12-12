#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Launch the pinned graph client with one persistent per-user runtime policy.

`launcher-preflight` as the only argument runs one real client request and
prints a single JSON line: {"state": "available"} or {"state": "unavailable",
"error": ...}, naming leftover runtime records of a dead daemon when that is
why the client refused. Every other argument list is forwarded unchanged.
"""

import fcntl
import json
import os
import re
import stat
import struct
import subprocess
import sys
from pathlib import Path

# One pin for MCP frontends, indexing, and daemon administration. tools/graph-pin-check.py in the source
# repository checks a new pin against the upstream details named below before it is released.
PACKAGE = "codebase-memory-mcp==0.11.0"
EXECUTABLE = "codebase-memory-mcp"
# Upstream ipc.c (v0.11.0 to v0.13.0): <runtime parent>/cbm-daemon-<euid>/cbm-<16hex>.sock.
SOCKET_SUFFIX = "cbm-0000000000000000.sock"
PREFLIGHT = "launcher-preflight"
# Upstream main.c (v0.11.0 to v0.13.0): printed when startup cannot verify the runtime generation.
REFUSAL = "pre-coordination or unverified CBM"
# Upstream ipc.c endpoint names (v0.11.0 to v0.13.0): socket rendezvous records, and the fcntl lock a
# daemon holds while it lives.
RECORD = re.compile(r"cbm-[0-9a-f]{16}\.(sock|anc|sock\.identity|sock\.pending)")
LIFETIME = re.compile(r"cbm-[0-9a-f]{16}\.lifetime\.lock")
# struct flock field order differs by platform; both use 64-bit offsets.
FLOCK = {"darwin": ("qqihh", 3), "linux": ("hhqqi", 0)}
REMEDIATION = (
    "Follow 'Leftover records from a dead daemon' in references/graph-runtime.md: confirm that no CBM "
    "client or daemon process is running, obtain explicit maintenance authorization, then move the "
    "directory aside under a dated name. The launcher never deletes, moves or recreates runtime files."
)


def owned_directory(path: Path, *, private: bool, create: bool) -> None:
    """Refuse symlinks and unsafe existing directories; never repair permissions."""
    if create:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise ValueError(f"expected an owned directory, not a link or file: {path}")
    if (private and mode != 0o700) or (not private and mode & 0o022):
        raise ValueError(f"unsafe directory permissions at {path}; no automatic chmod")


def runtime_parent(environment: dict, platform: str) -> Path:
    if platform not in ("darwin", "linux"):
        raise ValueError(f"unsupported platform: {platform}; supported: macOS and Linux")
    if "HOME" not in environment or not environment["HOME"]:
        raise ValueError("HOME must name an existing absolute owned directory")
    home = Path(environment["HOME"])
    if not home.is_absolute() or home.resolve(strict=True) != home:
        raise ValueError("HOME must be absolute and canonical, without symlink components")
    owned_directory(home, private=False, create=False)
    parent = home / ".local" / "state" / "cbm"
    if "CBM_RUNTIME_DIR" in environment and environment["CBM_RUNTIME_DIR"] != str(parent):
        raise ValueError("CBM_RUNTIME_DIR conflicts with the fixed HOME/.local/state/cbm policy")
    # sun_path includes its NUL terminator. Check bytes, including non-ASCII HOME.
    socket_path = parent / f"cbm-daemon-{os.geteuid()}" / SOCKET_SUFFIX
    capacity = 104 if platform == "darwin" else 108
    if len(os.fsencode(socket_path)) >= capacity:
        raise ValueError(f"HOME is too long for the {capacity}-byte Unix socket path; no fallback")
    owned_directory(home / ".local", private=False, create=True)
    owned_directory(home / ".local" / "state", private=False, create=True)
    owned_directory(parent, private=True, create=True)
    cohort = parent / f"cbm-daemon-{os.geteuid()}"
    if cohort.exists() or cohort.is_symlink():
        owned_directory(cohort, private=True, create=False)
    # The client must create locks and sockets here. A sandbox can deny that to a
    # directory whose mode allows it; say so before starting a client that cannot work.
    for directory in (parent, cohort):
        if directory.exists() and not os.access(directory, os.W_OK | os.X_OK):
            raise ValueError(
                f"{directory} is not writable by this process (for example inside a sandbox); "
                "the graph client cannot start or join its daemon here. Run it where that directory is writable"
            )
    return parent


def lock_holder(path: Path, platform: str):
    """PID holding an fcntl lock on path, or None. A query only: no lock is taken and nothing is written."""
    layout, type_index = FLOCK[platform]
    fields = [0, 0, 0, 0, 0]
    fields[type_index] = fcntl.F_WRLCK
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        answer = struct.unpack(layout, fcntl.fcntl(fd, fcntl.F_GETLK, struct.pack(layout, *fields)))
    finally:
        os.close(fd)
    if answer[type_index] == fcntl.F_UNLCK:
        return None
    return answer[2] if platform == "darwin" else answer[4]


def leftover_records(parent: Path, platform: str):
    """Socket records in the cohort directory when no daemon lifetime lock is held; otherwise none.

    Records without a daemon are the normal resting state after a clean exit and
    the client usually recovers them itself, so this is evidence for a refusal
    that already happened, never a reason to refuse a start.
    """
    cohort = parent / f"cbm-daemon-{os.geteuid()}"
    if not cohort.is_dir():
        return cohort, []
    names = sorted(os.listdir(cohort))
    if any(lock_holder(cohort / name, platform) is not None for name in names if LIFETIME.fullmatch(name)):
        return cohort, []
    return cohort, [name for name in names if RECORD.fullmatch(name)]


def preflight(environment: dict, platform: str) -> dict:
    """One real client request through the same pin and runtime as every other launch."""
    parent = runtime_parent(environment, platform)
    environment["CBM_RUNTIME_DIR"] = str(parent)
    result = subprocess.run(
        ["uvx", "--from", PACKAGE, EXECUTABLE, "cli", "list_projects"],
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return {"state": "available"}
    error = result.stderr.strip() or result.stdout.strip() or f"graph client exited {result.returncode}"
    report = {"state": "unavailable", "error": error}
    if REFUSAL in error:
        cohort, records = leftover_records(parent, platform)
        if records:
            report["condition"] = "leftover-runtime-records"
            report["error"] = (
                f"no daemon holds a lifetime lock in {cohort}, but it contains runtime records "
                f"({', '.join(records)}) that the client cannot verify, so every client refuses to start. "
                f"{REMEDIATION} Client message: {error}"
            )
    return report


def main() -> None:
    environment = dict(os.environ)
    if sys.argv[1:] == [PREFLIGHT]:
        try:
            report = preflight(environment, sys.platform)
        except (OSError, ValueError) as error:
            report = {"state": "unavailable", "error": str(error)}
        print(json.dumps(report, sort_keys=True))
        raise SystemExit(0 if report["state"] == "available" else 3)
    parent = runtime_parent(environment, sys.platform)
    environment["CBM_RUNTIME_DIR"] = str(parent)
    # exec preserves process identity, stdio, exit status and normal signal delivery.
    # Cache variables and all upstream safety/coordination checks remain untouched.
    os.execvpe("uvx", ["uvx", "--from", PACKAGE, EXECUTABLE, *sys.argv[1:]], environment)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print(f"code-graph: {error}", file=sys.stderr)
        raise SystemExit(2) from error
