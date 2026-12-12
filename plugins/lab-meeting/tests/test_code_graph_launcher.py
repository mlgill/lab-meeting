# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Exercise the actual launcher subprocess without downloads or a live daemon."""

import fcntl
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
LAUNCHER = PLUGIN / "scripts" / "code-graph.py"
# The pin is stated once, in the launcher; these tests check that every launch passes that pin on.
PIN = re.search(r'^PACKAGE = "(codebase-memory-mcp==[0-9.]+)"$', LAUNCHER.read_text(), re.MULTILINE).group(1)
FAKE_UVX = r"""#!/usr/bin/env python3
import json
import os
import signal
import sys

record = {
    "pid": os.getpid(),
    "argv": sys.argv[1:],
    "runtime": os.environ["CBM_RUNTIME_DIR"],
    "cache": os.environ["CBM_CACHE_DIR"],
    "uv_cache": os.environ["UV_CACHE_DIR"],
    "cwd": os.getcwd(),
}
print(json.dumps(record), flush=True)
if os.environ["CG_TEST_MODE"] == "wait":
    signal.pause()
elif os.environ["CG_TEST_MODE"] == "record":
    print(sys.stdin.read(), end="", flush=True)
    sys.exit(int(os.environ["CG_TEST_EXIT"]))
elif os.environ["CG_TEST_MODE"] == "refuse":
    print("codebase-memory-mcp: CBM CLI could not start because a pre-coordination or unverified CBM "
          "generation is active; close all CBM sessions and commands, then retry", file=sys.stderr)
    sys.exit(1)
else:
    raise ValueError("unknown test mode")
"""


class LauncherTests(unittest.TestCase):
    def setUp(self):
        # Short canonical paths also work with macOS's smaller sun_path limit.
        self.temporary = tempfile.TemporaryDirectory(prefix="cg-", dir="/tmp")
        self.root = Path(self.temporary.name).resolve()
        self.home = self.root / "home space"
        self.home.mkdir(mode=0o755)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        fake = self.bin / "uvx"
        fake.write_text(FAKE_UVX)
        fake.chmod(0o755)
        self.cwd = self.root / "unrelated cwd"
        self.cwd.mkdir()
        self.env = dict(os.environ)
        if "CBM_RUNTIME_DIR" in self.env:
            del self.env["CBM_RUNTIME_DIR"]
        self.env.update(
            {
                "HOME": str(self.home),
                "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
                "CBM_CACHE_DIR": "unchanged graph cache",
                "UV_CACHE_DIR": "unchanged uv cache",
                "CG_TEST_MODE": "record",
                "CG_TEST_EXIT": "0",
            }
        )
        self.runtime = self.home / ".local" / "state" / "cbm"

    def tearDown(self):
        self.temporary.cleanup()

    def run_launcher(self, *args, command=None):
        if command is None:
            command = [sys.executable, str(LAUNCHER)]
        return subprocess.run(
            [*command, *args],
            cwd=self.cwd,
            env=self.env,
            input="stdin sentinel\n",
            capture_output=True,
            text=True,
        )

    def assert_failure(self, result, text):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(text, result.stderr)

    def prepare_parent(self):
        self.runtime.parent.mkdir(parents=True, mode=0o755)

    def test_arguments_stdio_cache_and_unrelated_cwd(self):
        args = ["cli", "index_repository", "--repo-path", "/repo with spaces", "--json", '{"x":"$literal"}']
        result = self.run_launcher(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        first, rest = result.stdout.split("\n", 1)
        record = json.loads(first)
        self.assertEqual(record["argv"], ["--from", PIN, "codebase-memory-mcp", *args])
        self.assertEqual(record["runtime"], str(self.runtime))
        self.assertEqual(record["cache"], "unchanged graph cache")
        self.assertEqual(record["uv_cache"], "unchanged uv cache")
        self.assertEqual(record["cwd"], str(self.cwd))
        self.assertEqual(rest, "stdin sentinel\n")
        self.assertEqual(result.stderr, "")
        for directory in [self.home / ".local", self.runtime.parent, self.runtime]:
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_accepts_owned_755_ancestors_and_matching_override(self):
        self.prepare_parent()
        self.env["CBM_RUNTIME_DIR"] = str(self.runtime)
        self.assertEqual(self.run_launcher("--version").returncode, 0)
        self.assertEqual(stat.S_IMODE(self.runtime.parent.stat().st_mode), 0o755)

    def test_rejects_conflicting_runtime_including_empty_and_tmp(self):
        for override in ["", "/tmp", str(self.root / "other runtime")]:
            with self.subTest(runtime=override):
                self.env["CBM_RUNTIME_DIR"] = override
                self.assert_failure(self.run_launcher(), "conflicts with the fixed")
                self.assertFalse(self.runtime.exists())

    def test_exec_preserves_pid_and_sigterm(self):
        self.env["CG_TEST_MODE"] = "wait"
        with subprocess.Popen(
            [sys.executable, str(LAUNCHER), "--tool-profile=analysis"],
            cwd=self.cwd,
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as process:
            try:
                record = json.loads(process.stdout.readline())
                self.assertEqual(record["pid"], process.pid)
                process.send_signal(signal.SIGTERM)
                self.assertEqual(process.wait(), -signal.SIGTERM)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait()

    def preflight(self, command=None):
        result = self.run_launcher("launcher-preflight", command=command)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0 if report["state"] == "available" else 3)
        return report

    def cohort(self, *names):
        """A runtime as a daemon leaves it: private directories with empty lock and record files."""
        self.prepare_parent()
        cohort = self.runtime / f"cbm-daemon-{os.geteuid()}"
        cohort.mkdir(mode=0o700, parents=True)
        self.runtime.chmod(0o700)
        for name in names:
            (cohort / name).write_bytes(b"retained " + name.encode())
            (cohort / name).chmod(0o600)
        return cohort

    def snapshot(self, directory):
        return {
            path.name: (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns) for path in directory.iterdir()
        }

    def test_preflight_reports_available_from_one_real_client_request(self):
        self.assertEqual(self.preflight(), {"state": "available"})
        # The request used the same pin and runtime as any other launch; stdin is not forwarded.
        self.env["CG_TEST_EXIT"] = "0"
        record = json.loads(self.run_launcher("cli", "list_projects").stdout.split("\n", 1)[0])
        self.assertEqual(record["argv"], ["--from", PIN, "codebase-memory-mcp", "cli", "list_projects"])
        # Only the exact single argument is the launcher's own verb.
        forwarded = self.run_launcher("launcher-preflight", "extra")
        self.assertEqual(json.loads(forwarded.stdout.split("\n", 1)[0])["argv"][-2:], ["launcher-preflight", "extra"])

    def test_preflight_reports_client_failure_text_and_missing_uvx(self):
        self.env["CG_TEST_EXIT"] = "23"
        report = self.preflight()
        self.assertEqual(report["state"], "unavailable")
        self.assertNotIn("condition", report)
        self.assertIn('"argv"', report["error"])  # No stderr: the client's own output is the error text.
        empty_bin = self.root / "empty-bin"
        empty_bin.mkdir()
        self.env["PATH"] = str(empty_bin)
        report = self.preflight()
        self.assertEqual(report["state"], "unavailable")
        self.assertIn("uvx", report["error"])
        self.env["HOME"] = str(self.root / "missing")
        self.assertEqual(self.preflight()["state"], "unavailable")

    def test_preflight_names_leftover_records_of_dead_daemon_without_touching_them(self):
        key = "c888acc3ae367a1e"
        cohort = self.cohort(
            f"cbm-{key}.lifetime.lock",
            f"cbm-{key}.lock",
            f"cbm-{key}.sock.identity",
            f"cbm-{key}.anc",
            "cbm-version-cohort-daemon-v1.lock",
        )
        before = self.snapshot(cohort)
        self.env["CG_TEST_MODE"] = "refuse"
        report = self.preflight()
        self.assertEqual((report["state"], report["condition"]), ("unavailable", "leftover-runtime-records"))
        # The report names the directory and the leftover files, and keeps the client's own refusal.
        for text in (
            str(cohort),
            f"cbm-{key}.sock.identity",
            f"cbm-{key}.anc",
            "pre-coordination or unverified CBM generation is active",
        ):
            self.assertIn(text, report["error"])
        self.assertEqual(self.snapshot(cohort), before)
        # A refusal while a daemon holds its lifetime lock is a live generation, not leftovers.
        with open(cohort / f"cbm-{key}.lifetime.lock", "r+b") as held:
            fcntl.lockf(held, fcntl.LOCK_EX)
            live = self.preflight()
        self.assertEqual(live["state"], "unavailable")
        self.assertNotIn("condition", live)
        self.assertTrue(live["error"].startswith("codebase-memory-mcp: CBM CLI could not start"))
        # Records alone never block a start: they are the resting state after a clean exit.
        self.env["CG_TEST_MODE"] = "record"
        self.assertEqual(self.preflight(), {"state": "available"})
        self.assertEqual(self.run_launcher("--version").returncode, 0)
        self.assertEqual(self.snapshot(cohort), before)

    def test_unwritable_runtime_fails_before_starting_client(self):
        cohort = self.cohort()
        for denied in (self.runtime, cohort):
            # Directory modes allow the write; the process is denied it, as inside a sandbox.
            code = (
                "import os, runpy, sys; real = os.access; denied = sys.argv[2]; "
                "os.access = lambda path, mode, **kw: False if str(path) == denied else real(path, mode, **kw); "
                "sys.argv = [sys.argv[1], *sys.argv[3:]]; runpy.run_path(sys.argv[0], run_name='__main__')"
            )
            command = [sys.executable, "-c", code, str(LAUNCHER), str(denied)]
            with self.subTest(denied=denied.name):
                result = self.run_launcher("cli", "list_projects", command=command)
                self.assert_failure(result, f"{denied} is not writable by this process")
                self.assertIn("sandbox", result.stderr)
                report = self.preflight(command=command)
                self.assertEqual(report["state"], "unavailable")
                self.assertIn("is not writable by this process", report["error"])

    def test_every_host_entrypoint_uses_same_pin_runtime_and_profile(self):
        # Copy into a path containing spaces to catch plugin-root quoting mistakes.
        plugin = self.root / "plugin space"
        (plugin / "scripts").mkdir(parents=True)
        shutil.copy2(LAUNCHER, plugin / "scripts" / LAUNCHER.name)
        records = []
        # Antigravity reads mcp_config.json and expands ${PLUGIN_ROOT}.
        for filename in [".mcp.json", ".codex-mcp.json", "mcp_config.json"]:
            launch = json.loads((PLUGIN / filename).read_text())["mcpServers"]["codebase-memory-mcp"]
            args = [
                arg.replace("${CLAUDE_PLUGIN_ROOT}", str(plugin)).replace("${PLUGIN_ROOT}", str(plugin))
                for arg in launch["args"]
            ]
            cwd = plugin / launch["cwd"] if "cwd" in launch else self.cwd
            result = subprocess.run(
                [launch["command"], *args], cwd=cwd, env=self.env, input="", capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            records.append(json.loads(result.stdout))
        for record in records[1:]:
            self.assertEqual(records[0]["argv"], record["argv"])
            self.assertEqual(records[0]["runtime"], record["runtime"])
        self.assertEqual(records[0]["argv"][-1], "--tool-profile=analysis")


if __name__ == "__main__":
    unittest.main()
