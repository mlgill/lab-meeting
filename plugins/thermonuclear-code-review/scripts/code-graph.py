#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Launch the pinned graph client with one persistent per-user runtime policy."""

import os
from pathlib import Path
import stat
import sys


# One pin for MCP frontends, indexing, and daemon administration.
PACKAGE = "codebase-memory-mcp==0.11.0"
EXECUTABLE = "codebase-memory-mcp"
# v0.11.0 ipc.c: <runtime parent>/cbm-daemon-<euid>/cbm-<16hex>.sock.
SOCKET_SUFFIX = "cbm-0000000000000000.sock"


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
    return parent


def main() -> None:
    environment = dict(os.environ)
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
        raise SystemExit(2)
