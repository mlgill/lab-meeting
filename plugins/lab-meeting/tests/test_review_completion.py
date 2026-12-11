# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Whole-issue acceptance through the launcher, real Git and local providers."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling test modules load by bare name
import test_review_cycle as fixture  # noqa: E402

CYCLE = fixture.CYCLE


def blocked(identifier, atom, kind="external"):
    return {
        "id": identifier,
        "status": "unresolved",
        "evidence": [atom],
        "blocker_kind": kind,
        "blocker": "Required original signing record is absent from retained fixture history",
        "why_stop": "Authorized read-only source and history inspection cannot reconstruct original identity",
        "next_condition": "Owner provides an independently authenticated original signing record",
        "alternatives": [
            {
                "approach": "Inspect retained Git history and provider fixture",
                "result": "Original signing record absent; replay would not recover historical intent",
            },
            {
                "approach": "Create a replacement operation",
                "result": "Outside source authority and would fabricate provenance",
            },
        ],
    }


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def test_real_commands_git_patch_A_only_rejected_blocked_or_complete_pass(self):
        # Each case uses actual Git commits, one launcher command per step and the
        # existing provider adapter fixture. No live provider or service writes.
        for complete in (False, True):
            f = fixture.CycleTests()
            f.setUp()
            self.addCleanup(f.doCleanups)
            source = f.root / "git-source"
            CYCLE.command(["git", "init", str(source)])

            def git(*args):
                return CYCLE.command(["git", "-C", str(source), *args])

            git("config", "user.email", "fixture@example.invalid")
            git("config", "user.name", "Fixture")
            (source / "acceptance.json").write_text(json.dumps({"A": False, "B": False}))
            git("add", "acceptance.json")
            git("commit", "-m", "baseline")
            baseline = git("rev-parse", "HEAD").strip()
            (source / "acceptance.json").write_text(json.dumps({"A": True, "B": False}))
            git("commit", "-am", "repair A")
            patch_a = git("rev-parse", "HEAD").strip()
            self.assertEqual(json.loads(git("show", patch_a + ":acceptance.json")), {"A": True, "B": False})
            if complete:
                (source / "acceptance.json").write_text(json.dumps({"A": True, "B": True}))
                git("commit", "-am", "repair B")
                patch_a = git("rev-parse", "HEAD").strip()
                self.assertEqual(json.loads(git("show", patch_a + ":acceptance.json")), {"A": True, "B": True})
            f.provider.add_pr(head=patch_a)
            f.provider.prs[0]["base"] = baseline
            f.resolved["values"]["final_review"] = True
            with patch.object(fixture, "SHA", baseline):
                ready = f.command("manual")[1]
            run_dir = Path(ready["run_directory"])

            def send(request):
                (run_dir / "request.json").write_text(json.dumps(request))
                with patch.object(fixture, "SHA", baseline):
                    return f.command(
                        "op", "--run-id", ready["run_id"], "--request-file", str(run_dir / "request.json")
                    )[1]

            self.assertEqual(send({"op": "acquire-repair", "repositories": ["a", "b"]})["permission"], "authorized")
            issue = {
                "id": "AB",
                "repository": "a",
                "summary": "A and B acceptance",
                "acceptance_criteria": [
                    {"id": key, "description": "Source accepts " + key, "scope": "source"} for key in ("A", "B")
                ],
            }
            self.assertEqual(send({"op": "select", "issues": [issue]})["status"], "selected")
            report = run_dir / "whole-issue.md"
            report.write_text(
                "Git patch "
                + patch_a
                + (
                    " passes source tests A and B."
                    if complete
                    else " repairs A; retained history has no original signing record for B."
                )
                + " Independent reviewer inspected both criteria and bounded alternatives."
            )
            atom = report.name
            pr = {
                "number": 1,
                "expected_head": patch_a,
                "issue_ids": ["AB"],
                "final_review": {"head": patch_a, "approved": True, "report": str(report)},
            }
            request = {
                "op": "record",
                "repository": "a",
                "status": "pr-open",
                "reviewed_head": baseline,
                "reports": {fixture.PERSONA: str(report)},
                "issues": [{"id": "AB", "status": "pr-open"}],
                "prs": [pr],
                "pending": [],
                "pending_resolutions": [],
                "deferred_findings": [],
                "issue_backlog": [],
                "filed_issues": [],
            }
            assessment = {
                "finding": "AB",
                "authority": "Source repair only; original signatures cannot be fabricated",
                "report": atom,
                "criteria": [{"id": "A", "status": "satisfied", "evidence": [atom]}],
                "review": {"reviewer": "Independent fixture reviewer", "approved": True, "independent": True},
            }
            request["completion_assessments"] = [assessment]
            self.assertEqual(send(request)["status"], "error")  # Patch approval for A cannot settle A+B.
            receipt = json.loads((run_dir / "receipt.json").read_text())
            self.assertTrue(receipt["repair"]["owner"])
            self.assertFalse(receipt["records"])
            if complete:
                self.assertTrue(json.loads(git("show", patch_a + ":acceptance.json"))["B"])
                assessment["criteria"].append({"id": "B", "status": "satisfied", "evidence": [atom]})
            else:
                assessment["criteria"].append(blocked("B", atom, "unrecoverable"))
            self.assertEqual(send(request)["status"], "recorded")
            empty = {
                **request,
                "repository": "b",
                "status": "no-op",
                "issues": [],
                "prs": [],
                "completion_assessments": [],
            }
            self.assertEqual(send(empty)["status"], "recorded")
            # Editing reviewed bytes is rejected before release, then the SAME
            # selected batch can replace its record after renewed review.
            report.write_text(report.read_text() + "\nChanged evidence")
            self.assertEqual(send({"op": "reconciliation-snapshot"})["status"], "error")
            self.assertTrue(json.loads((run_dir / "receipt.json").read_text())["repair"]["owner"])
            report.write_text(report.read_text().removesuffix("\nChanged evidence"))
            self.assertEqual(send({"op": "reconciliation-snapshot"})["status"], "frozen")
            self.assertEqual(send({"op": "select", "issues": []})["status"], "error")
            self.assertEqual(send({"op": "acquire-repair", "repositories": ["a", "b"]})["status"], "error")
            for rid in ("a", "b"):
                self.assertEqual(
                    send(
                        {
                            "op": "reconcile",
                            "repository": rid,
                            "status": "reviewed",
                            "report": str(report),
                            "decisions": [],
                        }
                    )["status"],
                    "reconciled",
                )
            self.assertEqual(send({"op": "finish"})["status"], "completed" if complete else "completed-with-deferrals")
            ledger = json.loads(next((f.root / "state").glob("ledger-v2-*.json")).read_text())
            self.assertEqual(bool(ledger["repositories"]["a"]["pending"]), not complete)


if __name__ == "__main__":
    unittest.main()
