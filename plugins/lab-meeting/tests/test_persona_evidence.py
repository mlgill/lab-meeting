"""User-facing checks for read-only comprehension and private historical evidence."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class PersonaEvidenceTests(unittest.TestCase):
    def test_blind_reader_does_not_receive_explanation_or_change_original(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "example.py"
            source.write_text(
                '# Must write before acknowledging\nvalue = "# literal"  # narrates assignment\n# type: ignore\n'
            )
            original = source.read_bytes()
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "blind-excerpt.py"), str(source), "--start", "1", "--end", "3"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertNotIn("Must write", result.stdout)
            self.assertNotIn("narrates assignment", result.stdout)
            self.assertIn('"# literal"', result.stdout)
            self.assertIn("# type: ignore", result.stdout)
            self.assertEqual(source.read_bytes(), original)
            self.assertIn(hashlib.sha256(original).hexdigest(), result.stderr)

    def test_two_revisions_preserve_superseded_lock_decision_privately(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            repo = base / "repo"
            repo.mkdir()

            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

            git("init", "-q")
            source = repo / "locks.py"
            source.write_text("def release(lock):\n    lock.release()\n")
            git("add", ".")
            git(
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "Unconditional lock release",
            )
            old = git("rev-parse", "HEAD")
            evidence = base / "evidence.json"
            records = [
                {
                    "id": "unconditional",
                    "rule": "Release lock unconditionally",
                    "source_revision": old,
                    "evidence": ["locks.py:2"],
                    "scope": "operation",
                    "exceptions": [],
                    "supersedes": [],
                    "status": "current",
                }
            ]

            def store(state):
                evidence.write_text(json.dumps(records))
                return subprocess.run(
                    [
                        sys.executable,
                        str(SCRIPTS / "invariant-registry.py"),
                        "--repo",
                        str(repo),
                        "--repository-id",
                        "fixture/locks",
                        "--state-dir",
                        str(state),
                        "--evidence",
                        str(evidence),
                    ],
                    capture_output=True,
                    text=True,
                )

            first = store(base / "state")
            self.assertEqual(first.returncode, 0, first.stderr)
            source.write_text("def release(lock, owner):\n    if lock.owner == owner:\n        lock.release()\n")
            git("add", ".")
            git(
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "Require lock ownership",
            )
            current = git("rev-parse", "HEAD")
            records[0]["status"] = "superseded"
            records.append(
                {
                    "id": "owned",
                    "rule": "Only owner releases lock",
                    "source_revision": current,
                    "evidence": ["locks.py:2-3; older callers need migration"],
                    "scope": "operation",
                    "exceptions": ["transaction lock lifetime differs"],
                    "supersedes": ["unconditional"],
                    "status": "current",
                }
            )
            worktree = base / "second-checkout"
            git("worktree", "add", "--detach", str(worktree), current)
            repo = worktree
            second = store(base / "state")
            self.assertEqual(second.returncode, 0, second.stderr)
            snapshot = json.loads(Path(second.stdout.strip()).read_text())
            self.assertEqual(snapshot["invariants"][0]["status"], "superseded")
            self.assertEqual(snapshot["invariants"][1]["supersedes"], ["unconditional"])
            self.assertTrue(Path(first.stdout.strip()).exists())
            self.assertEqual(Path(first.stdout.strip()).parent, Path(second.stdout.strip()).parent)
            self.assertNotEqual(store(base / "state").returncode, 0)
            self.assertNotEqual(store(repo / "private").returncode, 0)
            self.assertEqual(git("status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
