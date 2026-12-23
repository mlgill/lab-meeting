# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""OS-process coordination and finite post-repair evidence tests; no services."""

import copy
import json
import os
import signal
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling test modules load by bare name
import test_review_cycle as fixture  # noqa: E402

CYCLE = fixture.CYCLE


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def child(self, action, job="weekly"):
        read_fd, write_fd = os.pipe()
        go_read, go_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            os.close(go_write)
            # Close inherited descriptors, never unlock the parent's run locks.
            for old in self.f.cycles:
                if old.lock is not None:
                    old.lock.close()
            self.f.cycles = []
            try:
                cycle = CYCLE.Cycle(
                    self.f.config,
                    job,
                    "manual",
                    plugin_root=self.f.plugin,
                    resolver=lambda path, job: copy.deepcopy(self.f.resolved),
                    provider=self.f.provider,
                    graph_probe=self.f.graph_probe,
                )
                with os.fdopen(write_fd, "w") as output, os.fdopen(go_read) as control:
                    action(cycle, output, control)
                os._exit(0)
            except BaseException as error:
                os.write(write_fd, (json.dumps({"error": repr(error)}) + "\n").encode())
                os._exit(1)
        os.close(write_fd)
        os.close(go_read)
        output, control = os.fdopen(read_fd), os.fdopen(go_write, "w")
        reaped = []

        def cleanup():
            if not reaped:
                waited, status = os.waitpid(pid, os.WNOHANG)
                if not waited:
                    os.kill(pid, signal.SIGKILL)
                    _, status = os.waitpid(pid, 0)
                reaped.append(status)
            output.close()
            control.close()

        self.addCleanup(cleanup)

        def receive():
            value = json.loads(output.readline())
            self.assertNotIn("error", value)
            return value

        def wait():
            _, status = os.waitpid(pid, 0)
            reaped.append(status)
            self.assertEqual(os.waitstatus_to_exitcode(status), 0)

        return receive, control, wait

    def test_disjoint_process_repairs_succeed_while_same_repository_is_busy(self):
        owner = self.f.start()
        self.assertTrue(owner.handle({"op": "acquire-repair", "repositories": ["a"]})["owner"])

        def action(cycle, output, control):
            output.write(json.dumps(cycle.handle({"op": "acquire-repair", "repositories": ["b"]})) + "\n")
            output.flush()
            control.readline()
            cycle.handle({"op": "abort"})

        receive, control, wait = self.child(action, "other-job")
        self.assertTrue(receive()["owner"])
        # Both runs own a repository. Each destination excludes another writer, across jobs.
        for rid in ("a", "b"):
            blocked = self.f.start()
            self.assertEqual(blocked.acquire_repair([rid])["permission"], "busy")
        control.write("done\n")
        control.flush()
        wait()
        fresh = self.f.start()
        self.assertTrue(fresh.acquire_repair(["b"])["owner"])
        self.assertTrue(owner.receipt["repair"]["owner"])

    def test_aliases_share_provider_identity_and_unowned_selection_is_rejected(self):
        owner = self.f.start()
        owner.acquire_repair(["a"])
        # A different config key and remote spelling still identifies repository 1.
        self.f.resolved["repositories"][0]["id"] = "alias"
        self.f.resolved["repositories"][0]["values"]["remote"] = "git@github.com:OWNER/A.git"
        self.f.provider.identities["alias"] = {"host": "GITHUB.COM", "id": 1, "name": "OWNER/A"}
        original = self.f.provider.prepare

        def aliased(repo, run, worktree):
            result = original(repo, run, worktree)
            if repo["id"] == "alias":
                result["repository_identity"] = {"host": "GITHUB.COM", "id": 1, "name": "OWNER/A"}
            return result

        with patch.object(self.f.provider, "prepare", side_effect=aliased):
            alias = self.f.start()
            self.assertEqual(alias.acquire_repair(["alias"])["permission"], "busy")
        with self.assertRaisesRegex(CYCLE.CycleError, "scoped repair ownership"):
            owner.select({"issues": [{"id": "outside", "repository": "b", "summary": "Unowned repair"}]})
        self.assertFalse(owner.receipt["selection_frozen"])

    def test_review_and_filing_finish_while_repair_busy_same_and_other_job(self):
        owner = self.f.start()
        self.assertTrue(owner.acquire_repair(["a", "b"])["owner"])
        self.f.resolved["values"]["max_filed_issues"] = 1
        for job in ("weekly", "other-job"):

            def action(cycle, output, control):
                decision = cycle.acquire_repair(["a", "b"])
                self.f.provider.add_issue()
                cycle.refresh_prs({"repository": "a"})
                self.f.select(cycle)
                self.f.record(
                    cycle,
                    "a",
                    status="deferred",
                    reason="Repair busy; issue filed",
                    filed_issues=[7],
                    issue_backlog=[
                        {"number": 7, "status": "pending", "reason": "Verified defect awaits exclusive repair"}
                    ],
                )
                self.f.record(cycle, "b")
                result = cycle.finish()
                output.write(
                    json.dumps(
                        {
                            "repair": decision,
                            "status": result["status"],
                            "previous": result["previous_incomplete_cycle"],
                        }
                    )
                    + "\n"
                )
                output.flush()

            receive, control, wait = self.child(action, job)
            result = receive()  # Must complete before the owner releases repair.
            self.assertEqual(result["repair"], {"permission": "busy", "owner": False, "held_by": [owner.run_id]})
            self.assertEqual(result["status"], "completed-with-deferrals")
            self.assertIsNone(result["previous"])
            self.assertTrue(owner.receipt["repair"]["owner"])
            wait()
        busy = self.f.start()
        self.assertEqual(busy.acquire_repair(["a", "b"])["permission"], "busy")
        owner.close("incomplete", "fixture release")
        with self.assertRaisesRegex(CYCLE.CycleError, "final"):
            busy.acquire_repair(["a", "b"])
        with self.assertRaisesRegex(CYCLE.CycleError, "ownership"):
            busy.select(
                {
                    "issues": [
                        {
                            "acceptance_criteria": [
                                {
                                    "id": "source",
                                    "description": "Resolve the synthetic source defect",
                                    "scope": "source",
                                }
                            ],
                            "id": "x",
                            "repository": "a",
                            "summary": "bug",
                        }
                    ]
                }
            )

    def test_same_job_finish_merges_new_pending_and_awaiting_prs(self):
        owner = self.f.start()
        self.f.select(
            owner,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "repair",
                    "repository": "a",
                    "summary": "Fixture repair",
                }
            ],
        )

        def action(cycle, output, control):
            output.write(json.dumps({"ready": True}) + "\n")
            output.flush()
            control.readline()
            self.f.select(cycle)
            self.f.record(
                cycle,
                "a",
                status="deferred",
                reason="New discovery",
                deferred_findings=[{"id": "child", "summary": "Concurrent finding"}],
            )
            self.f.record(cycle, "b")
            output.write(json.dumps({"status": cycle.finish()["status"]}) + "\n")
            output.flush()

        receive, control, wait = self.child(action)
        self.assertTrue(receive()["ready"])
        self.f.provider.add_pr()
        self.f.record(
            owner,
            "a",
            status="pr-open",
            issues=[{"id": "repair", "status": "pr-open"}],
            prs=[{"number": 1, "expected_head": "b" * 40, "issue_ids": ["repair"]}],
            deferred_findings=[{"id": "parent", "summary": "Other pending work"}],
        )
        self.f.record(owner, "b")
        self.f.reconcile_deferred(owner)
        owner.finish()
        control.write("finish\n")
        control.flush()
        self.assertEqual(receive()["status"], "completed-with-deferrals")
        wait()
        ledger = json.loads(owner.ledger_path.read_text())["repositories"]["a"]
        self.assertEqual({item["id"] for item in ledger["pending"]}, {"parent", "child"})
        self.assertEqual([item["number"] for item in ledger["awaiting_prs"]], [1])
        self.assertTrue(ledger["retry_required"])

    def test_owner_whose_process_died_keeps_repair_until_its_run_is_aborted(self):
        def action(cycle, output, control):
            output.write(json.dumps({"run_id": cycle.run_id, **cycle.acquire_repair(["a", "b"])}) + "\n")
            output.flush()
            # Abrupt exit: the receipt stays incomplete and still names this run as owner.

        receive, control, wait = self.child(action)
        owner = receive()
        self.assertTrue(owner["owner"])
        wait()
        fresh = self.f.start()
        self.assertEqual(
            fresh.acquire_repair(["a", "b"]), {"permission": "busy", "owner": False, "held_by": [owner["run_id"]]}
        )
        self.assertIsNone(fresh.summary()["previous_incomplete_cycle"])
        abandoned = CYCLE.Cycle.load(
            self.f.config,
            "weekly",
            owner["run_id"],
            plugin_root=self.f.plugin,
            resolver=lambda path, job: copy.deepcopy(self.f.resolved),
            provider=self.f.provider,
        )
        abandoned.handle({"op": "abort"})
        later = self.f.start()
        self.assertTrue(later.acquire_repair(["a", "b"])["owner"])

    def test_zero_allowance_denies_repair(self):
        self.f.resolved["values"]["max_issues"] = 0
        zero = self.f.start()
        with self.assertRaisesRegex(CYCLE.CycleError, "positive"):
            zero.acquire_repair(["a", "b"])

    def test_repair_acquisition_refreshes_new_source_and_prs_before_selection(self):
        current = self.f.start()
        original_path = current.receipt["repositories"]["a"]["worktree"]
        self.f.provider.add_pr()
        original = self.f.provider.prepare

        def changed(repo, run_id, worktree):
            return {**original(repo, run_id, worktree), "head": "c" * 40}

        with patch.object(self.f.provider, "prepare", side_effect=changed):
            current.acquire_repair(["a", "b"])
        repo = current.receipt["repositories"]["a"]
        self.assertEqual(repo["head"], "c" * 40)
        self.assertNotEqual(repo["worktree"], original_path)
        self.assertTrue(Path(repo["worktree"]).exists())
        self.assertEqual(repo["latest_open_prs"][0]["number"], 1)
        self.assertNotIn("Untrusted description", json.dumps(current.summary()))


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.provider.add_issue(7)
        self.cycle = self.f.start()
        self.f.select(
            self.cycle,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "repair",
                    "repository": "a",
                    "summary": "Fixture repair",
                }
            ],
        )
        for rid in ("a", "b"):
            self.f.record(
                self.cycle,
                rid,
                status="deferred",
                reason="Fixture repair complete to authorized boundary",
                issues=[{"id": "repair", "status": "deferred"}] if rid == "a" else [],
                issue_backlog=[{"number": 7, "status": "pending", "reason": "Partial work remains"}],
            )
        self.f.provider.issues[0]["body"] = "Changed during repair, partial work remains"
        self.f.provider.add_issue(8)
        self.packet = CYCLE.reconciliation.snapshot(self.cycle)
        self.report = self.cycle.run_dir / "reconcile.md"
        self.report.write_text("Source and open PRs checked; concrete remaining implementation and duplicate evidence")
        self.readbacks = {
            issue["number"]: {**copy.deepcopy(issue), "state": "open"} for issue in self.f.provider.issues
        }
        self.f.provider.issue = lambda remote, number: copy.deepcopy(self.readbacks[number])

    def submit(self, decisions, rid="a", status="reviewed"):
        return CYCLE.reconciliation.record(
            self.cycle, {"repository": rid, "status": status, "report": str(self.report), "decisions": decisions}
        )

    def published(self, number, comment, **decision):
        """The files an agent passed to `gh issue edit --body-file` and `gh issue comment --body-file`."""
        for kind, content in (("body", self.readbacks[number]["body"]), ("comment", comment)):
            (self.cycle.run_dir / f"issue-{number}-{kind}.md").write_text(content + "\n")
        return {
            "number": number,
            "write_status": "confirmed",
            "body_file": f"issue-{number}-body.md",
            "comment_file": f"issue-{number}-comment.md",
            **decision,
        }

    def deferred(self, number, write_status="not-attempted"):
        return {
            "number": number,
            "status": "deferred",
            "reason": "Future pass; provider publication not confirmed",
            "write_status": write_status,
        }

    def test_reconciliation_cannot_rewrite_an_issue_put_on_hold_after_snapshot(self):
        check = {"op": "reconcile-check", "repository": "a", "number": 7}
        self.assertEqual(self.cycle.handle(check)["status"], "go")
        with patch.dict(self.f.provider.issues[0], labels=["consideration"]), self.assertRaises(CYCLE.CycleError):
            self.cycle.handle(check)
        with self.assertRaisesRegex(CYCLE.CycleError, "consideration"):
            self.cycle.handle(check)

    def test_partial_repair_retains_open_plan_duplicate_closes_with_link(self):
        self.readbacks[7].update(
            body="Already fixed X. Remaining Y: implement and test.",
            comments=[{"id": 1, "body": "Partial fix verified; remaining Y planned.", "updated_at": "now"}],
        )
        self.readbacks[8].update(
            state="closed",
            comments=[
                {
                    "id": 2,
                    "body": "Duplicate of https://github.com/owner/a/issues/7; remaining work tracked there.",
                    "updated_at": "now",
                }
            ],
        )
        decisions = [
            self.published(
                7,
                self.readbacks[7]["comments"][0]["body"],
                status="remaining",
                reason="Current implementation fixes X; Y still fails",
                remaining_work="Implement Y and add regression",
            ),
            self.published(
                8,
                self.readbacks[8]["comments"][0]["body"],
                status="redundant",
                reason="Same underlying trigger as canonical 7",
                canonical={"kind": "issue", "number": 7},
            ),
        ]
        self.assertEqual(self.submit(decisions)["status"], "reconciled")
        stored = self.cycle.receipt["reconciliation"]["records"]["a"]["decisions"][0]
        self.assertEqual(stored["body_file"], self.cycle.artifact("issue-7-body.md"))
        self.assertEqual(stored["comment_file"], self.cycle.artifact("issue-7-comment.md"))
        self.assertEqual(
            self.cycle.receipt["reconciliation"]["records"]["a"]["decisions"][0]["readback"]["state"], "open"
        )
        with self.assertRaisesRegex(CYCLE.CycleError, "report"):
            self.cycle.finish()

    def test_stale_context_failed_writes_and_proposed_pr_never_close_canonical(self):
        self.readbacks[7].update(
            state="closed", comments=[{"id": 1, "body": "Covered by proposed PR", "updated_at": "now"}]
        )
        decision = self.published(
            7,
            "Covered by proposed PR",
            status="redundant",
            reason="Proposed fix",
            canonical={"kind": "pr", "number": 1},
        )
        with self.assertRaisesRegex(CYCLE.CycleError, "proposed PR"):
            self.submit([decision, self.deferred(8)])
        decision["status"] = "remaining"
        decision["remaining_work"] = "Fix Y"
        self.readbacks[7]["state"] = "open"
        self.f.provider.add_pr()
        with self.assertRaisesRegex(CYCLE.CycleError, "context changed"):
            self.submit([decision, self.deferred(8)])
        self.f.provider.issues_failed = True
        self.submit([self.deferred(7, "unknown"), self.deferred(8, "failed")], status="deferred")
        self.assertNotIn("readback", self.cycle.receipt["reconciliation"]["records"]["a"]["decisions"][0])

    def test_implemented_closure_requires_current_source_and_closed_provider_readback(self):
        url = f"https://github.com/owner/a/commit/{fixture.SHA}"
        self.f.provider.commit_url = lambda remote, head: f"https://github.com/owner/a/commit/{head}"
        comment = f"Repair and required delivery verified at {url}; ordinary monitoring continues."
        self.readbacks[7]["comments"] = [{"id": 1, "body": comment, "updated_at": "now"}]
        decision = self.published(
            7,
            comment,
            status="redundant",
            reason="Bounded repair verified",
            canonical={"kind": "implementation", "head": fixture.SHA, "url": url},
        )
        with self.assertRaisesRegex(CYCLE.CycleError, "closure not confirmed"):
            self.submit([decision, self.deferred(8)])
        self.readbacks[7]["state"] = "closed"
        decision["canonical"]["head"] = "e" * 40
        with self.assertRaisesRegex(CYCLE.CycleError, "current implementation"):
            self.submit([decision, self.deferred(8)])
        decision["canonical"]["head"] = fixture.SHA
        self.assertEqual(self.submit([decision, self.deferred(8)])["status"], "reconciled")
        result = self.cycle.receipt["reconciliation"]["records"]["a"]["decisions"][0]
        self.assertEqual(result["readback"]["state"], "closed")
        self.assertEqual(result["readback"]["comments"][0]["body"], comment)


if __name__ == "__main__":
    unittest.main()
