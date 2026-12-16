# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Actual local dependency preparation/import through runner and launcher boundaries."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling test modules load by bare name
import isolated_git  # noqa: E402,F401  (empty global Git configuration)

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


CHECK = module("review_check", ROOT / "scripts/review-check.py")
CYCLES = module("preparation_cycle_tests", ROOT / "tests/test_review_cycle.py")


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.authority = self.root / "authority.md"
        self.authority.write_text("Explicit authorization: task-owned local dependency setup only; no global install.")
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        header = '# /// script\n# requires-python = ">=3.11"\n# dependencies = []\n# ///\n'
        (self.repo / "manifest.json").write_text('{"dependency":"local-dependency"}')
        (self.repo / "dependency.lock").write_text("local-dependency=fixture-1\n")
        (self.repo / "dependency.py").write_text(header + 'VALUE = "prepared"\n')
        (self.repo / "setup.py").write_text(
            header
            + """import pathlib, shutil, subprocess, sys, venv
venv.EnvBuilder(with_pip=False).create('.task-env')
python = pathlib.Path('.task-env/bin/python')
code = 'import sysconfig; print(sysconfig.get_path("purelib"))'
site = subprocess.check_output([str(python), '-c', code], text=True).strip()
shutil.copyfile('dependency.py', pathlib.Path(site) / 'local_dependency.py')
"""
        )
        (self.repo / "test.py").write_text(
            header
            + 'from local_dependency import VALUE\nassert VALUE == "prepared"\n'
            + 'print("actual dependency import passed")\n'
        )
        for args in (
            ["init"],
            ["config", "user.email", "fixture@example.invalid"],
            ["config", "user.name", "Fixture"],
            ["add", "."],
            ["commit", "-m", "Declared local dependency fixture"],
        ):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)
        self.check = {
            "id": "import",
            "cwd": ".",
            "setup": [sys.executable, "setup.py"],
            "test": [".task-env/bin/python", "test.py"],
            "identity_files": ["manifest.json", "dependency.lock", "setup.py", "test.py", "dependency.py"],
            "authorization": {
                "disposition": "authorized",
                "reason": "Explicit fixture-only setup",
                "evidence": str(self.authority),
            },
        }

    def run_check(self, check=None):
        return CHECK.run(self.repo, self.check if check is None else check, self.evidence)

    def test_fresh_real_environment_imports_declared_local_dependency_and_cli(self):
        missing = subprocess.run([sys.executable, "test.py"], cwd=self.repo, capture_output=True)
        self.assertNotEqual(missing.returncode, 0)
        path = self.run_check()
        result = CHECK.validate(path, self.repo, self.check)
        self.assertEqual(
            CHECK.summary(result), {"id": "import", "state": "passed", "setup": "succeeded", "test": "passed"}
        )
        self.assertIn("actual dependency import passed", (path.parent / "test.log").read_text())
        self.assertEqual(subprocess.check_output(["git", "-C", str(self.repo), "diff", "HEAD"]), b"")
        declaration = self.root / "check.json"
        declaration.write_text(json.dumps(self.check))
        cli = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/review-check.py"),
                "--worktree",
                str(self.repo),
                "--check",
                str(declaration),
                "--evidence-directory",
                str(self.evidence),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)["state"], "passed")

    def test_setup_failure_and_explicit_prohibition_never_claim_application_failure(self):
        broken = {**self.check, "setup": [sys.executable, "-c", "raise SystemExit(7)"]}
        failed = CHECK.validate(self.run_check(broken), self.repo, broken)
        self.assertEqual(failed["state"], "setup-failed")
        self.assertEqual(failed["setup"]["exit_code"], 7)
        self.assertEqual(failed["test"], {"state": "not-run"})
        self.assertFalse((self.repo / ".task-env").exists())
        forbidden = {
            **self.check,
            "authorization": {
                **self.check["authorization"],
                "disposition": "forbidden",
                "reason": "Install hooks outside current authority",
            },
        }
        path = self.run_check(forbidden)
        result = CHECK.validate(path, self.repo, forbidden)
        self.assertEqual(result["state"], "forbidden")
        self.assertEqual(result["setup"], {"state": "not-attempted"})
        self.assertEqual(list(path.parent.glob("*.log")), [])
        self.assertFalse((self.repo / ".task-env").exists())

    def test_real_runner_result_is_required_consumed_and_revalidated_by_launcher(self):
        case = CYCLES.CycleTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.resolved["repositories"][0]["values"]["checks"] = [self.check]
        cycle = case.start()
        cycle.receipt["repositories"]["a"]["worktree"] = str(self.repo)
        case.select(cycle)
        with self.assertRaisesRegex(CYCLES.CYCLE.CycleError, "execute every declared check"):
            case.record(cycle)
        result = cycle.handle({"op": "run-check", "repository": "a", "check": "import"})
        self.assertEqual(result["state"], "passed")
        case.record(cycle)
        record = cycle.receipt["records"]["a"]
        self.assertEqual(record["check_results"]["import"], result["evidence"])
        self.assertEqual(cycle.summary()["repositories"][0]["checks"][0]["test"], "passed")
        # A lock file changed after the check ran makes its result stale: the run cannot finish on it.
        lock = self.repo / "dependency.lock"
        original = lock.read_bytes()
        lock.write_text("stale lock")
        case.record(cycle, "b")
        with self.assertRaisesRegex(ValueError, "stale"):
            cycle.finish()
        lock.write_bytes(original)
        self.assertTrue(cycle.finish()["status"].startswith("completed"))
        self.assertFalse(json.loads(cycle.ledger_path.read_text())["repositories"]["a"]["retry_required"])

    def test_launcher_stores_setup_failure_and_forbidden_coverage_without_running_test(self):
        for expected in ("setup-failed", "test-failed", "forbidden"):
            with self.subTest(expected=expected):
                case = CYCLES.CycleTests("runTest")
                case.setUp()
                self.addCleanup(case.doCleanups)
                check = {
                    **self.check,
                    "authorization": {
                        **self.check["authorization"],
                        "disposition": "forbidden" if expected == "forbidden" else "authorized",
                    },
                }
                if expected == "test-failed":
                    check["test"] = [".task-env/bin/python", "-c", "import local_dependency; raise SystemExit(8)"]
                else:
                    check["setup"] = [sys.executable, "-c", "raise SystemExit(9)"]
                case.resolved["repositories"][0]["values"]["checks"] = [check]
                cycle = case.start()
                cycle.receipt["repositories"]["a"]["worktree"] = str(self.repo)
                case.select(cycle)
                result = cycle.handle({"op": "run-check", "repository": "a", "check": "import"})
                self.assertEqual(result["state"], expected)
                self.assertEqual(result["test"], "failed" if expected == "test-failed" else "not-run")
                with self.assertRaisesRegex(CYCLES.CYCLE.CycleError, "cannot record no-op coverage"):
                    case.record(cycle)
                case.record(cycle, status="deferred", reason="Structured check boundary recorded")
                case.record(cycle, "b")
                self.assertEqual(cycle.summary()["repositories"][0]["checks"][0]["state"], result["state"])
                self.assertEqual(cycle.summary()["repositories"][0]["coverage_status"], "deferred")
                self.assertEqual(cycle.finish()["status"], "completed-with-deferrals")
                ledger = json.loads(cycle.ledger_path.read_text())
                self.assertTrue(ledger["repositories"]["a"]["retry_required"])
                self.assertTrue(case.start().receipt["repositories"]["a"]["selected"])

    def test_missing_declared_identity_file_defers_only_its_repository_and_cycle_finishes(self):
        case = CYCLES.CycleTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        check = {**self.check, "identity_files": self.check["identity_files"] + ["tests/removed.lock"]}
        case.resolved["repositories"][0]["values"]["checks"] = [check]
        cycle = case.start()
        cycle.receipt["repositories"]["a"]["worktree"] = str(self.repo)
        case.select(cycle)
        with self.assertRaises(FileNotFoundError):
            cycle.handle({"op": "run-check", "repository": "a", "check": "import"})
        with self.assertRaisesRegex(CYCLES.CYCLE.CycleError, "execute every declared check"):
            case.record(cycle)
        case.record(cycle, status="deferred", reason="declared check path is missing")
        case.record(cycle, "b")
        self.assertEqual(cycle.summary()["repositories"][0]["checks"][0]["state"], "not-run")
        self.assertEqual(cycle.finish()["status"], "completed-with-deferrals")
        ledger = json.loads(cycle.ledger_path.read_text())
        self.assertTrue(ledger["repositories"]["a"]["retry_required"])
        self.assertTrue(case.start().receipt["repositories"]["a"]["selected"])

    def test_missing_authority_and_escaping_paths_are_rejected_before_execution(self):
        for change in (
            {"cwd": ".."},
            {"identity_files": ["/tmp/manifest"]},
            {"authorization": {"disposition": "authorized", "reason": "not evidenced"}},
        ):
            with self.assertRaises(ValueError):
                self.run_check({**self.check, **change})
        self.assertFalse((self.repo / ".task-env").exists())


if __name__ == "__main__":
    unittest.main()
