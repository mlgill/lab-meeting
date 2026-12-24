# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Outcome-only selection and host application attribution, on the lifecycle fixture."""

import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling test modules load by bare name
import test_review_cycle as fixture  # noqa: E402

CYCLE = fixture.CYCLE
PERSONA = fixture.PERSONA
OUTCOME = CYCLE.OUTCOME_PERSONA
SOURCES = {"window_days": 14, "paths": [{"id": "run-history", "path": "/state/history.json"}]}


class OutcomeSelectionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        # Repository a has scheduled operations; repository b is reviewed for code only.
        values = self.f.resolved["repositories"][0]["values"]
        values["personas"] = [PERSONA, OUTCOME]
        values["outcome_sources"] = copy.deepcopy(SOURCES)

    def ledger(self, cycle):
        return json.loads(cycle.ledger_path.read_text())["repositories"]

    def baseline(self):
        first = self.f.start()
        self.assertEqual(
            [repo["selection_reason"] for repo in first.receipt["repositories"].values()], ["review-required"] * 2
        )
        self.assertEqual(first.summary()["repositories"][0]["required_reports"], [PERSONA, OUTCOME])
        self.f.complete_clean(first)
        return first

    def test_unchanged_code_with_lab_technician_skips_code_review(self):
        self.assertFalse(hasattr(CYCLE, "HISTORICAL_ONLY"))
        for repo in self.f.resolved["repositories"]:
            repo["values"]["personas"].append("lab-technician")
        first = self.f.start()
        self.f.complete_clean(first)
        before = self.ledger(first)
        for _ in range(2):
            cycle = self.f.start()
            a, b = (cycle.receipt["repositories"][rid] for rid in ("a", "b"))
            self.assertTrue(a["selected"] and bool(a["worktree"]))
            self.assertEqual(a["selection_reason"], CYCLE.OUTCOME_ONLY)
            self.assertEqual(cycle.required_reports(a), [OUTCOME])
            self.assertFalse(b["selected"])
            self.assertEqual(b["selection_reason"], "unchanged-without-pending-work")
            self.assertIsNone(b["worktree"])
            self.f.complete_clean(cycle)
            self.assertEqual(self.ledger(cycle), before)

    def test_unchanged_carryover_with_outcome_persona_still_requires_outcome_report(self):
        first = self.f.start()
        self.f.select(first)
        self.f.record(
            first,
            "a",
            status="deferred",
            reason="Worthwhile finding left unselected",
            deferred_findings=[{"id": "a:carry", "summary": "Carry forward"}],
        )
        self.f.record(first, "b")
        first.finish()
        second = self.f.start()
        a = second.receipt["repositories"]["a"]
        self.assertEqual(a["selection_reason"], CYCLE.PENDING_ONLY)
        self.assertEqual(second.required_reports(a), [OUTCOME])
        self.f.select(second)
        self.f.record(second, "a", status="deferred", reason="Still carried", pending=["a:carry"])
        self.assertEqual(second.finish()["status"], "completed-with-deferrals")

    def test_unchanged_code_with_outcome_sources_selects_only_the_outcome_persona(self):
        first = self.baseline()
        before = self.ledger(first)
        for _ in range(2):
            cycle = self.f.start()
            a, b = cycle.receipt["repositories"]["a"], cycle.receipt["repositories"]["b"]
            self.assertTrue(a["selected"])
            self.assertEqual(a["selection_reason"], CYCLE.OUTCOME_ONLY)
            self.assertTrue(a["worktree"])
            packet = {item["id"]: item for item in cycle.summary()["repositories"]}
            self.assertEqual(packet["a"]["required_reports"], [OUTCOME])
            self.assertEqual(packet["a"]["selection_reason"], "outcome-review-only")
            # No outcome sources: exactly today's behavior.
            self.assertFalse(b["selected"])
            self.assertEqual(b["selection_reason"], "unchanged-without-pending-work")
            self.assertIsNone(b["worktree"])
            self.assertEqual(packet["b"]["required_reports"], [PERSONA])
            self.f.select(cycle)
            report = cycle.run_dir / "a.md"
            report.write_text("Outcome review evidence")
            request = {
                "repository": "a",
                "status": "no-op",
                "reviewed_head": fixture.SHA,
                "issues": [],
                "prs": [],
                "pending": [],
                "pending_resolutions": [],
                "deferred_findings": [],
                "issue_backlog": [],
                "filed_issues": [],
                "completion_assessments": [],
            }
            with self.assertRaisesRegex(CYCLE.CycleError, "reports must cover every configured persona exactly"):
                cycle.record({**request, "reports": {PERSONA: str(report), OUTCOME: str(report)}})
            cycle.record({**request, "reports": {OUTCOME: str(report)}})
            self.assertEqual(cycle.finish()["status"], "completed")
            # The code review baseline is the first run's, byte for byte.
            self.assertEqual(self.ledger(cycle), before)
            self.assertEqual(before["a"]["last_run"], first.run_id)

    def test_changed_code_selects_every_assigned_persona_and_advances_the_baseline(self):
        first = self.baseline()
        before = self.ledger(first)
        self.f.provider.add_pr()
        cycle = self.f.start()
        for rid, personas in (("a", [PERSONA, OUTCOME]), ("b", [PERSONA])):
            repo = cycle.receipt["repositories"][rid]
            self.assertEqual(repo["selection_reason"], "review-required")
            self.assertEqual(cycle.required_reports(repo), personas)
        self.f.complete_clean(cycle)
        after = self.ledger(cycle)
        self.assertNotEqual(after["a"]["fingerprint"], before["a"]["fingerprint"])
        self.assertEqual(after["a"]["last_run"], cycle.run_id)
        self.assertEqual(self.f.start().receipt["repositories"]["a"]["selection_reason"], CYCLE.OUTCOME_ONLY)

    def test_filed_outcome_issue_must_be_read_back_and_an_open_issue_is_not_new_again(self):
        self.f.resolved["values"]["max_filed_issues"] = 1
        self.baseline()
        cycle = self.f.start()
        self.assertEqual(cycle.receipt["repositories"]["a"]["selection_reason"], CYCLE.OUTCOME_ONLY)
        self.f.select(cycle)
        self.f.provider.add_issue(7)
        cycle.refresh_prs({"repository": "a"})
        backlog = [{"number": 7, "status": "pending", "reason": "Filed by this run; repair not started"}]
        self.f.record(
            cycle,
            "a",
            status="deferred",
            reason="Issue filed for a later repair",
            issue_backlog=backlog,
            filed_issues=[7],
        )
        cycle.finish()
        # The issue is a provider change: the next run reviews with every persona and sees it at startup.
        follow = self.f.start()
        repo = follow.receipt["repositories"]["a"]
        self.assertEqual(repo["selection_reason"], "review-required")
        self.assertEqual([issue["number"] for issue in repo["open_issues"]], [7])
        self.f.select(follow)
        with self.assertRaisesRegex(CYCLE.CycleError, "filed issue already existed at startup"):
            self.f.record(follow, "a", status="deferred", reason="Same cause", issue_backlog=backlog, filed_issues=[7])
        with self.assertRaisesRegex(CYCLE.CycleError, "account explicitly for every open issue"):
            self.f.record(follow, "a")


class HostApplicationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.calls = []

    def resolver(self, path, job, host_application=None):
        self.calls.append(host_application)
        resolved = copy.deepcopy(self.f.resolved)
        if host_application is not None:
            for repo in resolved["repositories"]:
                repo["model_assignments_shared"] = copy.deepcopy(repo["model_assignments"])
                repo["model_assignments"] = {
                    "roles": {
                        "reviewer": {
                            "values": {"model": host_application + "-model", "reasoning_effort": "medium"},
                            "sources": {},
                        }
                    },
                    "personas": {},
                }
        return resolved

    def start(self, host=None):
        cycle = CYCLE.Cycle(
            self.f.config,
            "weekly",
            "manual",
            plugin_root=self.f.plugin,
            resolver=self.resolver,
            provider=self.f.provider,
            graph_probe=self.f.graph_probe,
            host_application=host,
        )
        self.f.cycles.append(cycle)
        return cycle

    def test_alternating_host_applications_share_one_baseline(self):
        first = self.start({"value": "codex", "source": "argument"})
        self.f.complete_clean(first)
        second = self.start({"value": "claude", "source": "environment"})
        self.assertNotEqual(
            second.receipt["repositories"]["a"]["configuration"]["model_assignments"],
            first.receipt["repositories"]["a"]["configuration"]["model_assignments"],
        )
        self.assertFalse(any(repo["selected"] for repo in second.receipt["repositories"].values()))
        self.f.complete_clean(second)
        third = self.start({"value": "antigravity", "source": "argument"})
        self.assertNotEqual(
            third.receipt["repositories"]["a"]["configuration"]["model_assignments"],
            second.receipt["repositories"]["a"]["configuration"]["model_assignments"],
        )
        self.assertFalse(any(repo["selected"] for repo in third.receipt["repositories"].values()))
        self.f.complete_clean(third)
        # A run that states no host application matches the same baseline; a real change still selects under any.
        self.assertFalse(any(repo["selected"] for repo in self.start().receipt["repositories"].values()))
        self.f.provider.add_issue()
        self.assertTrue(
            all(
                repo["selected"]
                for repo in self.start({"value": "antigravity", "source": "argument"}).receipt["repositories"].values()
            )
        )


if __name__ == "__main__":
    unittest.main()
