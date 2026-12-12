#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Check that the graph package pinned in the launcher works with the launcher.

Run before the pin in plugins/lab-meeting/scripts/code-graph.py is changed for good:

    uv run --no-project tools/graph-pin-check.py

It starts the real pinned client through the launcher under a temporary HOME, so the
runtime directory, graph cache and client binary it uses are its own; a daemon that
other sessions share is neither joined nor stopped. It prints one JSON line with
"state": "passed" or "failed" and the problems found, and exits 0 or 1.

What it checks:
- an MCP `initialize` reports the pinned version, and `tools/list` under the analysis
  profile returns every tool the skills name, with names short enough for every host;
- the daemon's runtime files have the names and the socket path length the launcher assumes;
- the client binary still contains the refusal text the launcher's preflight looks for;
- a command-line index of a two-file repository succeeds while the frontend is connected,
  and the frontend then finds a function of that repository;
- closing the frontend lets the daemon stop.

The waits on the client have no time limit: a client that hangs makes this check hang.
"""

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
LAUNCHER = REPOSITORY / "plugins" / "lab-meeting" / "scripts" / "code-graph.py"
PROFILE = "--tool-profile=analysis"
# The tools the review skills and references name.
REQUIRED_TOOLS = {
    "check_index_coverage",
    "compare_graphs",
    "detect_changes",
    "get_architecture",
    "get_code_snippet",
    "get_file_outline",
    "get_graph_schema",
    "index_status",
    "list_projects",
    "query_graph",
    "search_code",
    "search_graph",
    "trace_path",
}
# Antigravity limits a prefixed tool name to 64 characters; its prefix for this server leaves 28.
TOOL_NAME_LIMIT = 28
FUNCTION = "pin_check_helper"


class Frontend:
    """One MCP frontend started through the launcher, speaking newline-delimited JSON-RPC."""

    def __init__(self, launcher: Path, environment: dict, log: Path):
        self.log = log
        self.process = subprocess.Popen(
            [sys.executable, str(launcher), PROFILE],
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log.open("w"),
            text=True,
        )
        self.next_id = 0

    def notify(self, method: str) -> None:
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict) -> dict:
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise RuntimeError(f"the client closed its output during {method}: {self.log.read_text().strip()}")
            answer = json.loads(line)
            if answer.get("id") == self.next_id:
                if "result" not in answer:
                    raise RuntimeError(f"{method} answered with an error: {json.dumps(answer.get('error'))}")
                return answer["result"]

    def close(self) -> int:
        self.process.stdin.close()
        return self.process.wait()


def tool_text(result: dict) -> str:
    return "\n".join(item["text"] for item in result["content"] if item["type"] == "text")


def daemon_executable(pid: int, platform: str) -> Path:
    if platform == "linux":
        return Path(os.readlink(f"/proc/{pid}/exe"))
    return Path(subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True).stdout.strip())


def check(launcher_path: Path, home: Path, report: dict) -> list:
    spec = importlib.util.spec_from_file_location("code_graph_launcher", launcher_path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    name, _, version = launcher.PACKAGE.partition("==")
    report["package"] = launcher.PACKAGE
    if name != launcher.EXECUTABLE or not version:
        return [f"the launcher pin is not an exact version of {launcher.EXECUTABLE}: {launcher.PACKAGE}"]

    uv_cache = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True, check=True).stdout.strip()
    environment = {key: value for key, value in os.environ.items() if not key.startswith(("CBM_", "XDG_"))}
    # The same package download cache as any other uvx call; everything the client writes goes under the temporary HOME.
    environment.update(HOME=str(home), UV_CACHE_DIR=uv_cache, CBM_CACHE_DIR=str(home / "graph-cache"))
    repository = home / "repo"
    repository.mkdir()
    (repository / "alpha.py").write_text(f"def {FUNCTION}():\n    return 1\n")
    (repository / "beta.py").write_text(f"from alpha import {FUNCTION}\n\n\ndef caller():\n    return {FUNCTION}()\n")

    problems = []
    frontend = Frontend(launcher_path, environment, home / "frontend.log")
    try:
        client = {"name": "graph-pin-check", "version": "1"}
        started = frontend.request(
            "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client}
        )
        report["server_version"] = started["serverInfo"]["version"]
        if report["server_version"] != version:
            problems.append(f"the server reports version {report['server_version']}, not the pinned {version}")
        frontend.notify("notifications/initialized")
        tools = sorted(tool["name"] for tool in frontend.request("tools/list", {})["tools"])
        report["tools"] = tools
        if missing := sorted(REQUIRED_TOOLS - set(tools)):
            problems.append(f"the analysis profile no longer offers: {', '.join(missing)}")
        if long := [tool for tool in tools if len(tool) > TOOL_NAME_LIMIT]:
            problems.append(f"tool names longer than {TOOL_NAME_LIMIT} characters: {', '.join(long)}")

        cohort = home / ".local" / "state" / "cbm" / f"cbm-daemon-{os.geteuid()}"
        names = sorted(os.listdir(cohort)) if cohort.is_dir() else []
        report["runtime_files"] = names
        sockets = [entry for entry in names if launcher.RECORD.fullmatch(entry) and entry.endswith(".sock")]
        if not sockets or any(len(entry) != len(launcher.SOCKET_SUFFIX) for entry in sockets):
            problems.append(f"no daemon socket named as the launcher assumes in {cohort}: {', '.join(names)}")
        holders = {
            launcher.lock_holder(cohort / entry, sys.platform) for entry in names if launcher.LIFETIME.fullmatch(entry)
        } - {None}
        if len(holders) != 1:
            problems.append(f"expected one daemon holding a lifetime lock in {cohort}, found {len(holders)}")
        else:
            binary = daemon_executable(holders.pop(), sys.platform)
            if not binary.is_file() or launcher.REFUSAL.encode() not in binary.read_bytes():
                problems.append(f"the client binary lacks the refusal text the preflight reads: {launcher.REFUSAL!r}")

        indexed = subprocess.run(
            [sys.executable, str(launcher_path), "cli", "index_repository", "--repo-path", str(repository)],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        if indexed.returncode != 0:
            problems.append(f"indexing a small repository exited {indexed.returncode}: {indexed.stderr.strip()[-400:]}")
        else:
            project = json.loads(indexed.stdout)["project"]
            found = frontend.request(
                "tools/call",
                {"name": "search_graph", "arguments": {"project": project, "name_pattern": f"^{FUNCTION}$"}},
            )
            if found.get("isError") or FUNCTION not in tool_text(found):
                problems.append(f"search_graph did not find {FUNCTION} in the indexed files: {tool_text(found)[:400]}")
        exit_code = frontend.close()
        if exit_code != 0:
            problems.append(f"the frontend exited {exit_code} when its input closed")
        # The daemon is session-managed: it stops once its last frontend has gone.
        while any(
            launcher.lock_holder(cohort / entry, sys.platform) is not None
            for entry in os.listdir(cohort)
            if launcher.LIFETIME.fullmatch(entry)
        ):
            time.sleep(0.5)
    finally:
        if frontend.process.poll() is None:
            frontend.process.terminate()
            frontend.process.wait()
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--launcher", type=Path, default=LAUNCHER, help="launcher to check (default: this checkout's)")
    arguments = parser.parse_args()
    # A short canonical path keeps the socket path inside the macOS 104-byte limit.
    home = Path(tempfile.mkdtemp(prefix="cg-", dir="/tmp")).resolve()
    report = {}
    try:
        problems = check(arguments.launcher.resolve(), home, report)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        problems = [f"{type(error).__name__}: {error}"]
    finally:
        shutil.rmtree(home, ignore_errors=True)
    report.update(state="failed" if problems else "passed", problems=problems)
    print(json.dumps(report, sort_keys=True))
    raise SystemExit(1 if problems else 0)


if __name__ == "__main__":
    main()
