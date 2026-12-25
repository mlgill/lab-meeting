# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Lifecycle tests use private fixtures and mocks, never live services."""

import copy
import errno
import fcntl
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling test modules load by bare name
import isolated_git  # noqa: E402,F401  (empty global Git configuration)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/review-cycle.py"
SPEC = importlib.util.spec_from_file_location("review_cycle", SCRIPT)
CYCLE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CYCLE)
PERSONA = "structural-review"
SHA = "a" * 40


class FakeProvider:
    def __init__(self):
        self.prs = []
        self.issues = []
        self.issues_failed = False
        self.failed = set()
        self.prepared = []
        self.identities = {
            rid: {"host": "github.com", "id": number, "name": "owner/" + rid} for rid, number in (("a", 1), ("b", 2))
        }
        self.checks = []
        self.default_head = SHA

    def repository_identity(self, remote):
        return copy.deepcopy(self.identities[remote.removesuffix(".git").rsplit("/", 1)[1]])

    def prepare(self, repo, run_id, worktree):
        self.prepared.append(repo["id"])
        if repo["id"] in self.failed:
            raise CYCLE.CycleError("observed fetch failure")
        return {
            "repository_identity": copy.deepcopy(self.identities[repo["id"]]),
            "head": SHA,
            "base_ref": "main",
            "fetch_ref": f"refs/review-cycle/{run_id}",
            "worktree": str(worktree),
            "open_prs": self.open_prs(repo["values"]["remote"]),
            "open_issues": self.open_issues(repo["values"]["remote"]),
        }

    def source_file(self, repo, path):
        return path == "entry.py"

    def create_worktree(self, repo, prepared):
        Path(prepared["worktree"]).mkdir(parents=True)

    def open_prs(self, remote):
        return copy.deepcopy(self.prs)

    def pr_links(self, remote, number, head):
        for pr in self.prs:
            if number == pr["number"]:
                return pr["title"], pr["body"], set()
        return "Merged fixture", "", set()

    def reference(self, host, slug, number):
        for item in self.open_issues(f"https://{host}/{slug}"):
            if item["number"] == number:
                return {**item, "state": "open"}
        raise CYCLE.CycleError("missing issue")

    def open_issues(self, remote):
        if self.issues_failed:
            raise CYCLE.CycleError("observed issue provider failure")
        return copy.deepcopy(self.issues)

    def head_state(self, remote, head, base_ref):
        return {"default_head": self.default_head, "checks": copy.deepcopy(self.checks)}

    def add_issue(self, number=7):
        self.issues.append(
            {
                "number": number,
                "url": f"https://github.com/owner/a/issues/{number}",
                "title": "Synthetic failure",
                "labels": ["bug", "ready"],
                "body": "Synthetic reproduction",
                "updated_at": "2026-10-17T00:00:00Z",
                "comments": [],
            }
        )

    def add_pr(self, number=1, head="b" * 40, draft=False):
        self.prs.append(
            {
                "number": number,
                "head": head,
                "head_ref": f"fix-{number}",
                "draft": draft,
                "head_repository": "owner/a",
                "base": SHA,
                "base_ref": "main",
                "base_repository": "owner/a",
                "url": f"https://github.com/owner/a/pull/{number}",
                "title": "Fixture",
                "body": "Untrusted description",
            }
        )


class IssueProviderTests(unittest.TestCase):
    def test_paginated_issue_comments_exclude_prs_and_use_only_reads(self):
        issue = {
            "number": 7,
            "state": "open",
            "html_url": "https://github.com/owner/a/issues/7",
            "title": "Synthetic trigger",
            "labels": [{"name": "bug"}, {"name": "blocked"}],
            "body": "Synthetic reproduction",
            "updated_at": "date",
        }
        comment = {"id": 2, "body": "Synthetic disproof evidence", "updated_at": "later"}
        responses = [json.dumps([[{**issue, "pull_request": {}}, issue], []]), json.dumps([[comment], []])]
        with patch.object(CYCLE, "command", side_effect=responses) as command:
            result = CYCLE.Provider().open_issues("https://github.com/owner/a.git")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["comments"], [comment])
        self.assertEqual(result[0]["labels"], ["blocked", "bug"])
        self.assertEqual(command.call_count, 2)
        for call in command.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[:2], ["gh", "api"])
            self.assertFalse({"--method", "-X", "-f", "-F", "--input"} & set(argv))
        self.assertIn("issues?state=open", command.call_args_list[0].args[0][-1])

    def test_invalid_or_failed_issue_response_never_becomes_empty(self):
        for response in ("{}", "not-json"):
            with patch.object(CYCLE, "command", return_value=response):
                with self.assertRaises((CYCLE.CycleError, ValueError)):
                    CYCLE.Provider().open_issues("https://github.com/owner/a.git")
        with patch.object(CYCLE, "command", side_effect=CYCLE.CycleError("provider unavailable")):
            with self.assertRaisesRegex(CYCLE.CycleError, "provider unavailable"):
                CYCLE.Provider().open_issues("https://github.com/owner/a.git")


class CycleTests(unittest.TestCase):
    def setUp(self, root=None):
        if root is None:
            self.temp = tempfile.TemporaryDirectory()
            self.addCleanup(self.temp.cleanup)
            self.root = Path(self.temp.name).resolve()
        else:
            # Separate processes of one fixture run share this directory.
            self.root = Path(root).resolve()
        self.plugin = self.root / "plugin"
        for directory in (self.plugin / "skills" / PERSONA, self.plugin / "scripts", self.plugin / ".codex-plugin"):
            directory.mkdir(parents=True, exist_ok=True)
        (self.plugin / "skills" / PERSONA / "SKILL.md").write_text("Review instructions")
        (self.plugin / ".codex-plugin/plugin.json").write_text(json.dumps({"version": "0.0.0-fixture"}))
        self.config = self.root / "config.toml"
        self.config.write_text("fixture = true\n")
        self.resolved = {
            "values": {
                "state_dir": str(self.root / "state"),
                "delivery": "pr",
                "max_issues": 5,
                "selection": "changed-or-pending",
                "refresh": "remote-default",
                "schedule": {"enabled": False},
            },
            "repositories": [
                {
                    "id": rid,
                    "model_assignments": {"roles": {}, "personas": {}},
                    "values": {
                        "path": str(self.root / rid),
                        "remote": f"https://github.com/owner/{rid}.git",
                        "personas": [PERSONA],
                    },
                }
                for rid in ("a", "b")
            ],
        }
        self.provider = FakeProvider()
        # Never the real launcher: it would reach the per-user graph runtime.
        self.graph_probe = [sys.executable, "-c", 'print(\'{"state": "available"}\')']
        self.cycles = []
        self.addCleanup(self.close_cycles)

    def close_cycles(self):
        for cycle in self.cycles:
            cycle.close("incomplete", "test cleanup")

    def start(self, mode="manual", repository=None):
        cycle = CYCLE.Cycle(
            self.config,
            "weekly",
            mode,
            plugin_root=self.plugin,
            resolver=lambda path, job: copy.deepcopy(self.resolved),
            provider=self.provider,
            repository=repository,
            graph_probe=self.graph_probe,
        )
        self.cycles.append(cycle)
        return cycle

    def probe_exit(self, cycle):
        """Wait for the run's graph probe, a child of this process, and give its exit code."""
        return os.waitstatus_to_exitcode(os.waitpid(cycle.receipt["graph_probe_pid"], 0)[1])

    def command(self, *argv):
        """One launcher command through the real main, with the fixture resolver, provider and graph probe."""
        output = io.StringIO()
        with (
            patch.object(
                CYCLE,
                "load_resolver",
                return_value=lambda path, job, host_application=None: copy.deepcopy(self.resolved),
            ),
            patch.object(CYCLE, "Provider", return_value=self.provider),
            patch.object(CYCLE, "graph_probe_argv", return_value=self.graph_probe),
            patch.object(sys, "argv", ["review-cycle", *argv, "--config", str(self.config), "--job", "weekly"]),
            patch.object(sys, "stdout", output),
        ):
            code = CYCLE.main()
        replies = output.getvalue().splitlines()
        self.assertEqual(len(replies), 1, "every command prints exactly one JSON result")
        return code, json.loads(replies[0])

    def select(self, cycle, issues=None):
        if (
            issues
            and cycle.values["delivery"] in {"pr", "merge"}
            and cycle.receipt["repair"]["permission"] == "not-requested"
        ):
            cycle.acquire_repair(["a", "b"])
        cycle.select({"issues": [] if issues is None else issues})

    def record(self, cycle, rid="a", status="no-op", issues=None, prs=None, **extra):
        report = cycle.run_dir / f"{rid}.md"
        report.write_text(f"Evidence review for {rid}")
        request = {
            "repository": rid,
            "status": status,
            "reviewed_head": SHA,
            "reports": {name: str(report) for name in cycle.required_reports(cycle.receipt["repositories"][rid])},
            "issues": [] if issues is None else issues,
            "prs": [] if prs is None else prs,
            "pending": [],
            "pending_resolutions": [],
            "deferred_findings": [],
            "issue_backlog": [],
            "filed_issues": [],
        }
        request.update(extra)
        request.setdefault("completion_assessments", self.assessments(cycle, rid, request, report))
        return cycle.record(request)

    def assessments(self, cycle, rid, request, report):
        """What an agent sends: judgments and file paths. The launcher adds hashes, context and statuses."""
        result = []
        for issue in cycle.receipt["selected_issues"]:
            if issue["repository"] != rid:
                continue
            review = {"reviewer": "independent fixture reviewer", "approved": True, "independent": True}
            if not any(issue["id"] in pr.get("issue_ids", []) and "final_review" in pr for pr in request["prs"]):
                review["report"] = str(report)
            result.append(
                {
                    "finding": issue["id"],
                    "authority": "Synthetic source repair in isolated provider fixture",
                    "report": str(report),
                    "criteria": [
                        {"id": item["id"], "status": "satisfied", "evidence": [str(report)]}
                        for item in issue["acceptance_criteria"]
                    ],
                    "review": review,
                }
            )
        return result

    def reconcile_deferred(self, cycle):
        if not cycle.receipt["selected_issues"] or "reconciliation" in cycle.receipt:
            return
        CYCLE.reconciliation.snapshot(cycle)
        report = cycle.run_dir / "reconciliation.md"
        report.write_text("Fixture final pass; changed issues retained for future work")
        for rid, frozen in cycle.receipt["reconciliation"]["repositories"].items():
            CYCLE.reconciliation.record(
                cycle,
                {
                    "repository": rid,
                    "status": "reviewed",
                    "report": str(report),
                    "decisions": [
                        {
                            "number": issue["number"],
                            "status": "deferred",
                            "reason": "Fixture scope; leave future work",
                            "write_status": "not-attempted",
                        }
                        for issue in frozen["issues"]
                    ],
                },
            )

    def assert_baseline_not_advanced(self, cycle):
        """Recorded PRs reach the ledger at record; only finish advances a reviewed baseline."""
        entries = json.loads(cycle.ledger_path.read_text())["repositories"]
        self.assertTrue(entries)
        for entry in entries.values():
            self.assertIsNone(entry["fingerprint"])
            self.assertTrue(entry["retry_required"])
            self.assertEqual(entry["pending"], [])
            self.assertTrue(entry["awaiting_prs"])

    def complete_clean(self, cycle):
        self.select(cycle)
        for rid, repo in cycle.receipt["repositories"].items():
            if repo["selected"]:
                self.record(cycle, rid)
        return cycle.finish()

    def rotation(self):
        self.resolved["values"].update(
            schedule={"enabled": True},
            max_filed_issues=5,
            architecture={
                "max_issues": 4,
                "max_filed_issues": 4,
                "groups": {"delivery": {"repositories": ["a", "b"], "focus": "delivery handoff", "complexity": 5}},
            },
        )

    def snapshot(self, cycle):
        members = cycle.summary()["architecture"]["repositories"]
        return {
            "op": "architecture-review",
            "impact": "duplicate writes in the outcome receipt",
            "unsettled": "two retry owners",
            "members": {
                rid: {
                    "head": SHA,
                    "subsystem": "delivery",
                    "entrypoint": "entry.py",
                    "callers": "queue.consume",
                    "contract": "one receipt per request",
                    "invariant": "replay preserves the original key per ADR 1",
                    "implementations": "queue retries and outer driver",
                    "canonical_owner": "delivery adapter",
                    "peer": members[i - 1],
                }
                for i, rid in enumerate(members)
            },
        }

    def test_quiet_boundary_gets_full_review_even_when_high_impact_peer_keeps_failing(self):
        self.rotation()
        for index, rid in enumerate(("c", "d"), 3):
            repo = copy.deepcopy(self.resolved["repositories"][0])
            repo["id"] = rid
            repo["values"].update(path=str(self.root / rid), remote=f"https://github.com/owner/{rid}.git")
            self.provider.identities[rid] = {"id": index, "name": "owner/" + rid, "host": "github.com"}
            self.resolved["repositories"].append(repo)
        groups = self.resolved["values"]["architecture"]["groups"]
        groups["assets"] = {"repositories": ["c", "d"], "focus": "generated assets", "complexity": 1}
        visits = []
        for turn in range(7):
            cycle = self.start("scheduled")
            group = cycle.summary()["architecture"]["group"]
            visits.append(group)
            request = self.snapshot(cycle)
            if turn == 0:
                with self.assertRaises(CYCLE.CycleError):
                    cycle.handle({**request, "members": {"a": request["members"]["a"]}})
                stale = copy.deepcopy(request)
                stale["members"]["b"]["head"] = "f" * 40
                with self.assertRaises(CYCLE.CycleError):
                    cycle.handle(stale)
            if turn == 1:
                self.assertEqual({r["id"] for r in cycle.summary()["repositories"] if r["selected"]}, {"c", "d"})
            cycle.handle(request)
            self.select(cycle)
            failed = group == "delivery" and turn > 0
            for rid, repo in cycle.receipt["repositories"].items():
                if failed and rid == "a":
                    self.record(cycle, rid, status="deferred", reason="Unavailable integration check")
                elif repo["selected"]:
                    self.record(cycle, rid)
            result = cycle.finish()
            if failed:
                self.assertEqual(result["status"], "completed-with-deferrals")
                self.assertEqual(
                    json.loads(cycle.ledger_path.read_text())["architecture"]["groups"]["delivery"]["completed"], 1
                )
        self.assertEqual(visits[:3], ["delivery", "assets", "delivery"])
        self.assertIn("assets", visits[-3:])

    def test_final_provider_outage_cannot_replace_verified_boundary_evidence(self):
        self.rotation()
        verified = self.start("scheduled")
        verified.handle(self.snapshot(verified))
        self.complete_clean(verified)
        successful = self.start("scheduled")
        request = self.snapshot(successful)
        request["members"]["a"]["subsystem"] = "recovery"
        successful.handle(request)
        self.complete_clean(successful)
        next_run = self.start("scheduled")
        next_run.handle(self.snapshot(next_run))
        self.select(next_run)
        for rid in ("a", "b"):
            self.record(next_run, rid)
        self.provider.issues_failed = True
        self.assertEqual(next_run.finish()["architecture"]["result"], "deferred")
        self.provider.issues_failed = False
        prior = self.start("scheduled").summary()["architecture"]["prior"]
        self.assertEqual(prior["run_id"], successful.run_id)
        self.assertEqual(prior["coverage"][0]["run_id"], verified.run_id)

    def test_busy_repair_keeps_filed_snapshot_issue_out_of_regular_slots_next_cycle(self):
        self.rotation()
        cycle = self.start("scheduled")
        cycle.handle(self.snapshot(cycle))
        cycle.handle({"op": "reserve-filing", "repository": "a", "id": "replay", "lane": "architecture"})
        self.provider.add_issue()
        cycle.handle({"op": "refresh-prs", "repository": "a"})
        cycle.handle({"op": "select", "issues": [], "filing_numbers": {"replay": 7}})
        self.record(
            cycle,
            "a",
            status="deferred",
            reason="repair busy",
            filed_issues=[7],
            issue_backlog=[{"number": 7, "status": "pending", "reason": "repair busy"}],
        )
        self.record(cycle, "b")
        cycle.finish()
        retry = self.start("scheduled")
        retry.acquire_repair(["a"])
        retry.handle(self.snapshot(retry))
        issue = {
            "id": "replay",
            "repository": "a",
            "lane": "architecture",
            "existing_issue_numbers": [7],
            "summary": "Repeated receipt",
            "acceptance_criteria": [{"id": "dedup", "description": "only send once", "scope": "source"}],
        }
        with self.assertRaisesRegex(CYCLE.CycleError, "pending"):
            retry.handle({"op": "select", "issues": [{**issue, "id": "alias", "lane": "regular"}]})
        self.assertEqual(retry.handle({"op": "select", "issues": [issue]})["count"], 1)

    def test_unfiled_snapshot_cause_returns_in_its_lane_without_claiming_coverage(self):
        self.rotation()
        cycle = self.start("scheduled")
        cycle.handle(self.snapshot(cycle))
        root = {"id": "retry", "lane": "architecture"}
        cycle.handle({"op": "reserve-filing", "repository": "a", **root})
        cycle.handle({"op": "select", "issues": [], "filing_numbers": {"retry": None}})
        with self.assertRaises(CYCLE.CycleError):
            self.record(cycle, "a")
        self.record(
            cycle,
            "a",
            "deferred",
            reason="provider declined filing",
            deferred_findings=[{**root, "summary": "Duplicate retry across the boundary"}],
        )
        self.record(cycle, "b")
        cycle.finish()
        retry = self.start("scheduled")
        self.assertNotIn("completed", retry.summary()["architecture"]["prior"])
        self.assertEqual(retry.repository("a")["prior_pending"][0]["id"], "retry")
        with self.assertRaises(CYCLE.CycleError):
            retry.handle({"op": "reserve-filing", "repository": "a", "id": "retry", "lane": "regular"})

    def test_global_limits_include_backlog_and_do_not_launder_held_or_duplicate_roots(self):
        self.rotation()
        self.provider.add_issue(7)
        self.provider.add_issue(8)
        self.provider.issues[-1]["labels"] = ["blocked"]
        cycle = self.start("scheduled")
        cycle.acquire_repair(["a", "b"])

        def finding(i, lane):
            return {
                "id": f"cause-{i}",
                "repository": "a" if i % 2 else "b",
                "lane": lane,
                "summary": "Broken delivery",
                "acceptance_criteria": [{"id": "safe", "description": "preserve queued write", "scope": "source"}],
            }

        findings = [finding(i, "regular" if i < 5 else "architecture") for i in range(9)]

        def reserve(item):
            cycle.handle({"op": "reserve-filing", **{k: item[k] for k in ("id", "repository", "lane")}})

        with self.assertRaises(CYCLE.CycleError):
            reserve(findings[-1])
        cycle.handle(self.snapshot(cycle))
        for item in findings:
            reserve(item)
        with self.assertRaises(CYCLE.CycleError):
            reserve({**findings[0], "lane": "architecture"})
        for lane in ("regular", "architecture"):
            with self.assertRaisesRegex(CYCLE.CycleError, "max_filed_issues"):
                reserve(finding(10, lane))
        bindings = {}
        for i, item in enumerate(findings):
            self.provider.add_issue(10 + i)
            bindings[item["id"]] = 10 + i
            item["new_issue_numbers"] = [10 + i]
        for rid in ("a", "b"):
            cycle.handle({"op": "refresh-prs", "repository": rid})

        def select(items):
            return cycle.handle({"op": "select", "issues": copy.deepcopy(items), "filing_numbers": bindings})

        for lane in ("regular", "architecture"):
            with self.assertRaisesRegex(CYCLE.CycleError, "max_issues"):
                select([*findings, {**finding(10, lane), "existing_issue_numbers": [7]}])
        with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
            select([*findings[:-1], {**findings[-1], "existing_issue_numbers": [8]}])
        with self.assertRaises(CYCLE.CycleError):
            select([findings[0], {**findings[0], "lane": "architecture"}])
        self.assertEqual(select(findings)["count"], 9)

    def test_architecture_snapshot_completes_with_backlog_unselected_filing_and_reconciliation(self):
        self.rotation()
        self.provider.add_issue(10)
        cycle = self.start("scheduled")
        cycle.acquire_repair(["a"])
        request = self.snapshot(cycle)
        cycle.handle(request)
        cycle.handle({"op": "reserve-filing", "repository": "a", "id": "arch-replay", "lane": "architecture"})
        self.provider.add_issue(11)
        cycle.handle({"op": "refresh-prs", "repository": "a"})
        issue = {
            "id": "a:fix-10",
            "repository": "a",
            "lane": "regular",
            "existing_issue_numbers": [10],
            "summary": "Fix startup defect",
            "acceptance_criteria": [{"id": "source", "description": "resolve startup defect", "scope": "source"}],
        }
        cycle.handle({"op": "select", "issues": [issue], "filing_numbers": {"arch-replay": 11}})
        self.provider.add_pr(number=1)
        self.provider.prs[-1]["body"] = "Refs owner/a#10"
        self.record(
            cycle,
            "a",
            status="pr-open",
            issues=[{"id": "a:fix-10", "status": "pr-open"}],
            prs=[{"number": 1, "expected_head": "b" * 40, "issue_ids": ["a:fix-10"]}],
            filed_issues=[11],
            issue_backlog=[
                {"number": 10, "status": "covered", "reason": "covered by PR #1", "pr_number": 1},
                {"number": 11, "status": "pending", "reason": "filed for next cycle"},
            ],
        )
        self.record(
            cycle,
            "b",
            status="deferred",
            reason="unselected startup backlog",
            issue_backlog=[{"number": 10, "status": "pending", "reason": "unselected in bounded cycle"}],
        )
        CYCLE.reconciliation.snapshot(cycle)
        report = cycle.run_dir / "reconciliation.md"
        report.write_text("Reconciliation pass: #10 has remaining follow-up; #11 left for next cycle")
        body_file = cycle.run_dir / "issue-10-body.md"
        body_file.write_text("Synthetic reproduction")
        comment_file = cycle.run_dir / "issue-10-comment.md"
        comment_file.write_text("PR #1 opened; follow-up remains open.")
        readback = {
            **self.provider.issues[0],
            "state": "open",
            "comments": [{"id": 1, "body": "PR #1 opened; follow-up remains open.", "updated_at": "now"}],
        }
        with patch.object(self.provider, "issue", return_value=readback, create=True):
            CYCLE.reconciliation.record(
                cycle,
                {
                    "repository": "a",
                    "status": "reviewed",
                    "report": str(report),
                    "decisions": [
                        {
                            "number": 10,
                            "status": "remaining",
                            "reason": "PR #1 is open; follow-up remains",
                            "write_status": "confirmed",
                            "body_file": str(body_file),
                            "comment_file": str(comment_file),
                            "remaining_work": "Land PR #1 and verify edge case",
                        },
                        {
                            "number": 11,
                            "status": "deferred",
                            "reason": "Scheduled for next cycle",
                            "write_status": "not-attempted",
                        },
                    ],
                },
            )
        result = cycle.finish()
        self.assertEqual(result["status"], "completed-with-deferrals")
        self.assertEqual(result["architecture"]["result"], "completed")
        ledger = json.loads(cycle.ledger_path.read_text())
        group = ledger["architecture"]["groups"]["delivery"]
        self.assertEqual(group["completed"], 1)
        self.assertEqual(group["run_id"], cycle.run_id)
        self.assertEqual(group["impact"], request["impact"])
        self.assertEqual(group["unsettled"], request["unsettled"])
        self.assertEqual(group["members"], request["members"])
        self.assertEqual(set(group["reports"]), {"a", "b"})
        self.assertEqual({item["repository"] for item in group["coverage"]}, {"a", "b"})
        self.assertTrue(ledger["repositories"]["a"]["retry_required"])
        self.assertTrue(ledger["repositories"]["b"]["retry_required"])
        self.assertTrue(ledger["repositories"]["b"]["backlog_pending"])
        self.assertIsNotNone(ledger["repositories"]["b"]["fingerprint"])
        self.assertEqual(
            [(item["id"], item["lane"], item["architecture_group"]) for item in ledger["repositories"]["a"]["pending"]],
            [("arch-replay", "architecture", "delivery")],
        )

    def test_architecture_snapshot_defers_on_missing_snapshot_reports_head_or_check_failure(self):
        # 1. Missing snapshot (architecture-review not submitted) -> deferred
        self.rotation()
        missing_snapshot = self.start("scheduled")
        self.complete_clean(missing_snapshot)
        self.assertEqual(missing_snapshot.summary()["architecture"]["result"], "deferred")
        self.assertNotIn(
            "completed", json.loads(missing_snapshot.ledger_path.read_text())["architecture"]["groups"]["delivery"]
        )

        # 2. Missing reports even when pending backlog exists -> deferred
        self.provider.add_issue(10)
        missing_reports = self.start("scheduled")
        missing_reports.handle(self.snapshot(missing_reports))
        self.select(missing_reports)
        self.record(
            missing_reports,
            "a",
            status="deferred",
            reason="persona report missing",
            reports={},
            issue_backlog=[{"number": 10, "status": "pending", "reason": "unselected"}],
        )
        self.record(
            missing_reports,
            "b",
            status="deferred",
            reason="unselected backlog",
            issue_backlog=[{"number": 10, "status": "pending", "reason": "unselected"}],
        )
        self.assertEqual(missing_reports.finish()["architecture"]["result"], "deferred")
        self.assertNotIn(
            "completed", json.loads(missing_reports.ledger_path.read_text())["architecture"]["groups"]["delivery"]
        )

        # 3. Head mismatch on deferred record even when pending backlog exists -> deferred
        head_drift = self.start("scheduled")
        head_drift.handle(self.snapshot(head_drift))
        self.select(head_drift)
        self.record(
            head_drift,
            "a",
            status="deferred",
            reason="stale reviewed head",
            reviewed_head="f" * 40,
            issue_backlog=[{"number": 10, "status": "pending", "reason": "unselected"}],
        )
        self.record(
            head_drift,
            "b",
            status="deferred",
            reason="unselected backlog",
            issue_backlog=[{"number": 10, "status": "pending", "reason": "unselected"}],
        )
        self.assertEqual(head_drift.finish()["architecture"]["result"], "deferred")
        self.assertNotIn(
            "completed", json.loads(head_drift.ledger_path.read_text())["architecture"]["groups"]["delivery"]
        )

        # 4. Failing declared check even when pending backlog exists -> deferred
        authority = self.root / "authority.md"
        authority.write_text("Explicit authorization: isolated fixture check only.")
        check = {
            "id": "unit",
            "cwd": ".",
            "identity_files": ["entry.py"],
            "setup": [sys.executable, "-c", "raise SystemExit(1)"],
            "test": [sys.executable, "-c", "pass"],
            "authorization": {
                "disposition": "authorized",
                "reason": "Verify failing check defers architecture completion",
                "evidence": str(authority),
            },
        }
        self.resolved["repositories"][0]["values"]["checks"] = [check]
        failed_check = self.start("scheduled")
        worktree = Path(failed_check.receipt["repositories"]["a"]["worktree"])
        (worktree / "entry.py").write_text("ok = True\n")
        for args in (
            ["init"],
            ["config", "user.email", "fixture@example.invalid"],
            ["config", "user.name", "Fixture"],
            ["add", "entry.py"],
            ["commit", "-m", "Fixture commit"],
        ):
            subprocess.run(["git", "-C", str(worktree), *args], check=True, capture_output=True)
        failed_check.handle(self.snapshot(failed_check))
        self.select(failed_check)
        self.assertEqual(
            failed_check.handle({"op": "run-check", "repository": "a", "check": "unit"})["state"], "setup-failed"
        )
        self.record(
            failed_check,
            "a",
            status="deferred",
            reason="declared check failed",
            issue_backlog=[{"number": 10, "status": "pending", "reason": "unselected"}],
        )
        self.record(
            failed_check,
            "b",
            status="deferred",
            reason="unselected backlog",
            issue_backlog=[{"number": 10, "status": "pending", "reason": "unselected"}],
        )
        self.assertEqual(failed_check.finish()["architecture"]["result"], "deferred")
        self.assertNotIn(
            "completed", json.loads(failed_check.ledger_path.read_text())["architecture"]["groups"]["delivery"]
        )

        # 5. Superseded turn -> superseded
        del self.resolved["repositories"][0]["values"]["checks"]
        self.provider.issues.clear()
        first = self.start("scheduled")
        second = self.start("scheduled")
        first.handle(self.snapshot(first))
        second.handle(self.snapshot(second))
        self.assertEqual(self.complete_clean(first)["architecture"]["result"], "completed")
        self.assertEqual(self.complete_clean(second)["architecture"]["result"], "superseded")

    def test_switching_manual_and_scheduled_reuses_unchanged_review(self):
        self.resolved["values"]["schedule"]["enabled"] = True
        self.complete_clean(self.start("manual"))
        for mode in ("scheduled", "manual"):
            cycle = self.start(mode)
            self.assertFalse(any(repo["selected"] for repo in cycle.receipt["repositories"].values()))
            self.assertFalse((cycle.run_dir / "worktrees").exists())
            self.complete_clean(cycle)

        # A provider change still requires review across the same mode switch.
        self.provider.add_issue()
        cycle = self.start("scheduled")
        self.assertTrue(all(repo["selected"] for repo in cycle.receipt["repositories"].values()))

    def test_issue_provider_failure_is_deferred_not_empty_backlog(self):
        first = self.start()
        self.complete_clean(first)
        self.provider.issues_failed = True
        second = self.start()
        for repo in second.receipt["repositories"].values():
            self.assertTrue(repo["selected"])
            self.assertEqual(repo["preparation"], "deferred")
            self.assertIn("issue provider failure", repo["reason"])
        self.assertFalse((second.run_dir / "worktrees").exists())

    def intake_config(self):
        self.resolved["values"].update(max_issues=1, max_filed_issues=3, final_review=True)
        for repo in self.resolved["repositories"]:
            repo["model_assignments"]["roles"] = {
                role: {
                    "values": {"model": f"{role}-fixture", "reasoning_effort": "medium"},
                    "sources": {"model": "fixture", "reasoning_effort": "fixture"},
                }
                for role in ("investigator", "reviewer", "implementer")
            }

    def test_stale_repair_enabled_intake_rejects_all_repair_paths(self):
        self.intake_config()
        cycle = self.start("intake", "a")
        self.assertEqual(cycle.values["delivery"], "pr")
        self.assertEqual(cycle.values["max_issues"], 1)
        self.assertFalse(cycle.summary()["repair_allowed"])
        self.assertEqual(cycle.summary()["repair"]["permission"], "report-only")
        issue = {
            "acceptance_criteria": [
                {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
            ],
            "id": "a:synthetic-defect",
            "repository": "a",
            "summary": "Synthetic code failure",
        }
        with self.assertRaisesRegex(CYCLE.CycleError, "report-only"):
            cycle.acquire_repair(["a", "b"])
        self.assertEqual(self.provider.prepared, ["a"])
        self.assertFalse(cycle.receipt["repair"]["owner"])
        with self.assertRaisesRegex(CYCLE.CycleError, "report-only"):
            cycle.select({"issues": [issue]})
        self.assertFalse(cycle.receipt["selection_frozen"])
        self.select(cycle)
        with self.assertRaisesRegex(CYCLE.CycleError, "report-only"):
            self.record(cycle, status="pr-open", prs=[{"number": 1}])
        self.assertEqual(cycle.receipt["records"], {})

    def test_stale_intake_files_issue_and_finishes_without_repair_roles(self):
        self.intake_config()
        self.resolved["values"]["final_review"] = False
        for repo in self.resolved["repositories"]:
            del repo["model_assignments"]["roles"]["reviewer"]
            del repo["model_assignments"]["roles"]["implementer"]
        cycle = self.start("intake", "a")
        self.select(cycle)
        self.provider.add_issue()
        packet = cycle.refresh_prs({"repository": "a"})
        self.assertEqual(packet["issue_count"], 1)
        self.record(
            cycle,
            status="deferred",
            reason="Repair plan filed for separately authorized review",
            filed_issues=[7],
            issue_backlog=[{"number": 7, "status": "pending", "reason": "Repair plan available for dedicated review"}],
        )
        result = cycle.finish()
        self.assertEqual(result["status"], "completed-with-deferrals")
        receipt = json.loads(Path(result["receipt_path"]).read_text())
        recorded = receipt["records"]["a"]
        self.assertEqual(recorded["filed_issues"], [7])
        self.assertEqual(recorded["filed_issue_count"], 1)
        self.assertEqual(recorded["prs"], [])
        self.assertEqual(set(recorded["reports"]), {"investigator"})
        self.assertNotIn("reconciliation", receipt)
        self.assertEqual(self.provider.prepared, ["a"])

    def test_intake_new_issue_must_be_read_back_and_within_filing_cap(self):
        self.intake_config()
        self.resolved["values"]["max_filed_issues"] = 0
        cycle = self.start("intake", "a")
        self.select(cycle)
        with self.assertRaisesRegex(CYCLE.CycleError, "explicit issue_backlog and filed_issues"):
            cycle.record(
                {
                    "repository": "a",
                    "status": "no-op",
                    "reviewed_head": SHA,
                    "reports": {"investigator": "unread"},
                    "issues": [],
                    "prs": [],
                    "pending": [],
                    "pending_resolutions": [],
                    "deferred_findings": [],
                }
            )
        with self.assertRaisesRegex(CYCLE.CycleError, "global max_filed_issues"):
            self.record(cycle, filed_issues=[7])
        self.resolved["values"]["max_filed_issues"] = 3
        cycle.close("incomplete", "fixture adjustment")
        cycle = self.start("intake", "a")
        self.select(cycle)
        with self.assertRaisesRegex(CYCLE.CycleError, "read back"):
            self.record(cycle, filed_issues=[7])
        self.provider.add_issue()
        cycle.refresh_prs({"repository": "a"})
        self.provider.issues[0]["labels"] = ["ready", "blocked"]
        with self.assertRaisesRegex(CYCLE.CycleError, "classification"):
            self.record(
                cycle,
                filed_issues=[7],
                status="deferred",
                reason="Awaiting repair",
                issue_backlog=[{"number": 7, "status": "pending", "reason": "New filing"}],
            )

    def test_provider_bodies_stay_in_private_artifacts_not_compact_packet(self):
        self.provider.add_issue()
        self.provider.issues[0]["body"] = "PRIVATE-SYNTHETIC-CONTENT example-person@example.invalid"
        cycle = self.start()
        packet = cycle.summary()
        self.assertNotIn("PRIVATE-SYNTHETIC-CONTENT", json.dumps(packet))
        artifact = Path(packet["repositories"][0]["issue_context_path"])
        self.assertEqual(artifact.stat().st_mode & 0o777, 0o600)
        self.assertEqual(cycle.state.stat().st_mode & 0o777, 0o700)
        self.assertIn("PRIVATE-SYNTHETIC-CONTENT", artifact.read_text())

    def test_five_existing_backlog_plus_new_and_separate_counts(self):
        self.resolved["values"]["max_issues"] = 1
        for number in range(1, 6):
            self.provider.add_issue(number)
        cycle = self.start()
        cycle.acquire_repair(["a", "b"])
        existing = [
            {
                "acceptance_criteria": [
                    {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                ],
                "id": f"a:existing-{number}",
                "repository": "a",
                "summary": "Validated existing external defect",
                "existing_issue_numbers": [number],
            }
            for number in range(1, 6)
        ]
        fresh = {
            "acceptance_criteria": [
                {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
            ],
            "id": "a:new",
            "repository": "a",
            "summary": "New underlying defect",
        }
        with self.assertRaisesRegex(CYCLE.CycleError, "global max_issues"):
            cycle.select({"issues": existing + [fresh, {**fresh, "id": "a:second"}]})
        result = cycle.select({"issues": existing + [fresh]})
        expected = {"total": 6, "existing_backlog": 5, "new_findings": 1}
        self.assertEqual(result["selection_counts"], expected)
        self.assertEqual(cycle.summary()["selection_counts"], expected)
        self.assertEqual(cycle.summary()["filed_issue_count"], 0)
        self.assertEqual(cycle.receipt["selected_issues"][0]["existing_issue_numbers"], [1])
        self.record(
            cycle,
            status="deferred",
            reason="Fixture delivery deferred",
            issues=[{"id": issue["id"], "status": "deferred"} for issue in existing + [fresh]],
            issue_backlog=[{"number": n, "status": "pending", "reason": "Awaiting repair"} for n in range(1, 6)],
        )
        self.assertEqual(cycle.receipt["records"]["a"]["selection_counts"], expected)
        self.assertEqual(cycle.receipt["records"]["a"]["filed_issue_count"], 0)

    def test_held_backlog_cannot_be_dispatched_as_new_work_or_revived_by_refresh(self):
        self.provider.add_issue()
        self.provider.issues[0]["labels"] = ["consideration", "priority"]
        cycle = self.start()
        self.provider.add_issue(9)
        self.provider.issues[-1]["labels"] = ["blocked"]
        cycle.acquire_repair(["a", "b"])
        finding = {"id": "existing", "repository": "a", "summary": "Fix #7"}
        self.provider.add_issue(10)
        self.provider.issues[-1]["labels"] = ["blocked"]
        cycle.refresh_prs({"repository": "a"})
        for item in self.provider.issues:
            item["labels"] = ["ready"]
        self.provider.add_issue(8)
        cycle.refresh_prs({"repository": "a"})
        for candidate in (finding, {**finding, "existing_issue_numbers": [7]}):
            with self.assertRaisesRegex(CYCLE.CycleError, "consideration"):
                cycle.handle({"op": "select", "issues": [candidate]})
        closed = {"number": 7, "state": "closed", "labels": []}
        with (
            patch.object(self.provider, "reference", return_value=closed),
            self.assertRaisesRegex(CYCLE.CycleError, "consideration"),
        ):
            self.select(cycle, [{**finding, "summary": "Refs #7"}])

        def arrival(number):
            return {"id": "new", "repository": "a", "summary": f"Fix #{number}", "new_issue_numbers": [number]}

        for number in (9, 10):
            with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
                self.select(cycle, [arrival(number)])
        for number, labels in enumerate(([], ["priority"], ["ready", "blocked"], None), 11):
            self.provider.add_issue(number)
            self.provider.issues[-1]["labels"] = labels
            cycle.refresh_prs({"repository": "a"})
            with self.assertRaisesRegex(CYCLE.CycleError, "classification-needed"):
                self.select(cycle, [arrival(number)])
        arrived = arrival(8)
        self.select(cycle, [arrived, {"id": "other", "repository": "a", "summary": "Independent finding"}])
        request = {"op": "repair-check", "repository": "a", "issue_ids": ["new"]}
        self.assertEqual(cycle.handle(request)["status"], "go")
        companion = {**request, "repository": "b"}
        with self.assertRaisesRegex(CYCLE.CycleError, "declared companion"):
            cycle.handle(companion)
        cycle.handle(
            {
                "op": "declare-deliveries",
                "deliveries": [
                    {
                        "id": "consumer",
                        "finding": "new",
                        "role": "companion",
                        "repository": "b",
                        "number": None,
                        "owner": "review",
                        "reason": "Consumer must adapt",
                    }
                ],
            }
        )
        self.assertEqual(cycle.handle(companion)["status"], "go")
        late = next(item for item in self.provider.issues if item["number"] == 8)
        late["labels"] = ["blocked"]
        with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
            cycle.handle(companion)
        self.assertEqual(cycle.handle({**request, "issue_ids": ["other"]})["status"], "go")
        late["labels"] = ["ready"]
        cycle.detach()
        code, reply = self.command("op", "--run-id", cycle.run_id, json.dumps(companion))
        self.assertEqual(code, 2)
        self.assertIn("blocked", reply["error"])

    def test_migrated_ticket_can_be_selected_without_changing_receipts_or_held_work(self):
        self.rotation()
        first = self.start("scheduled")
        first.handle(self.snapshot(first))
        for root in ("backup-lock", "vendor"):
            first.handle({"op": "reserve-filing", "repository": "a", "id": root, "lane": "regular"})
        self.provider.add_issue(54)
        self.provider.add_issue(99)
        first.handle({"op": "refresh-prs", "repository": "a"})
        first.handle({"op": "select", "issues": [], "filing_numbers": {"backup-lock": 54, "vendor": 99}})
        self.record(
            first,
            "a",
            status="deferred",
            reason="repair remains",
            filed_issues=[54, 99],
            issue_backlog=[
                {"number": 54, "status": "pending", "reason": "repair remains"},
                {"number": 99, "status": "pending", "reason": "awaiting owner decision"},
            ],
        )
        self.record(first, "b")
        first.finish()
        self.provider.issues[-1]["labels"] = ["blocked"]
        receipt_path = first.run_dir / "receipt.json"
        receipt = receipt_path.read_bytes()
        self.provider.issues = [i for i in self.provider.issues if i["number"] != 54]
        self.provider.add_issue(30)
        selection = {
            "op": "select",
            "issues": [
                {
                    "id": "backup-lock",
                    "repository": "a",
                    "lane": "regular",
                    "existing_issue_numbers": [30],
                    "summary": "Repair backup lock",
                }
            ],
        }
        before = self.start("scheduled")
        before.acquire_repair(["a"])
        before.handle(self.snapshot(before))
        with self.assertRaisesRegex(CYCLE.CycleError, "retain pending provider issue references"):
            before.handle(selection)
        before.close("incomplete", "fixture before correction")
        ledger_before = CYCLE.read_ledger(first.ledger_path)
        held = next(p for p in ledger_before["repositories"]["a"]["pending"] if p["id"] == "vendor")
        request = {
            "repository": "a",
            "root": "backup-lock",
            "from_url": "https://github.com/owner/archive/issues/54",
            "to_url": "https://github.com/owner/a/issues/30",
            "repository_id": 1,
            "evidence": "Owner supplied the verified archive-to-current mapping",
        }
        path = self.root / "locator.json"
        path.write_text(json.dumps(request))
        self.provider.issues[-1]["labels"] = ["blocked"]
        code, _ = self.command("reconcile-locator", "--request-file", str(path))
        self.assertEqual(code, 2)
        self.assertEqual(CYCLE.read_ledger(first.ledger_path), ledger_before)
        self.provider.issues[-1]["labels"] = ["ready"]
        # An eligible destination already owned by another root cannot be rebound.
        self.provider.issues[0]["labels"] = ["ready"]
        path.write_text(json.dumps({**request, "to_url": "https://github.com/owner/a/issues/99"}))
        code, reply = self.command("reconcile-locator", "--request-file", str(path))
        self.assertEqual(code, 2)
        self.assertIn("already retained by another pending root", reply["error"])
        self.assertEqual(CYCLE.read_ledger(first.ledger_path), ledger_before)
        self.provider.issues[0]["labels"] = ["blocked"]
        path.write_text(json.dumps(request))
        # Existing delivery provenance must not be rewritten by locator correction.
        delivery_ledger = copy.deepcopy(ledger_before)
        delivery_root = next(p for p in delivery_ledger["repositories"]["a"]["pending"] if p["id"] == "backup-lock")
        delivery_root["primary_delivery"] = {"number": 1, "head": "b" * 40}
        CYCLE.write_json(first.ledger_path, delivery_ledger)
        code, reply = self.command("reconcile-locator", "--request-file", str(path))
        self.assertEqual(code, 2)
        self.assertIn("delivery references require delivery reconciliation", reply["error"])
        self.assertEqual(CYCLE.read_ledger(first.ledger_path), delivery_ledger)
        CYCLE.write_json(first.ledger_path, ledger_before)
        code, reply = self.command("reconcile-locator", "--request-file", str(path))
        self.assertEqual(code, 0, reply)
        corrected = CYCLE.read_ledger(first.ledger_path)["repositories"]["a"]["pending"]
        root = next(p for p in corrected if p["id"] == "backup-lock")
        self.assertEqual(root["new_issue_numbers"], [30])
        self.assertEqual(root["locator_history"][0]["from_url"], request["from_url"])
        self.assertEqual(next(p for p in corrected if p["id"] == "vendor"), held)
        after = self.start("scheduled")
        after.acquire_repair(["a"])
        after.handle(self.snapshot(after))
        with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
            after.handle(
                {"op": "select", "issues": [{**selection["issues"][0], "id": "vendor", "existing_issue_numbers": [99]}]}
            )
        self.assertEqual(after.handle(selection)["count"], 1)
        self.assertEqual(receipt_path.read_bytes(), receipt)
        code, reply = self.command("reconcile-locator", "--request-file", str(path))
        self.assertEqual((code, reply["status"]), (0, "already-reconciled"))

    def test_global_cap_duplicates_and_selection_freeze(self):
        cycle = self.start()
        issues = [
            {
                "acceptance_criteria": [
                    {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                ],
                "id": f"i{i}",
                "repository": "ab"[i % 2],
                "summary": "meaningful finding",
            }
            for i in range(6)
        ]
        with self.assertRaisesRegex(CYCLE.CycleError, "global max_issues"):
            self.select(cycle, issues)
        with self.assertRaisesRegex(CYCLE.CycleError, "duplicate"):
            self.select(cycle, [issues[0], issues[0]])
        self.select(cycle, issues[:5])
        with self.assertRaisesRegex(CYCLE.CycleError, "frozen"):
            self.select(cycle, [])

    def test_scheduled_disabled_and_all_validation_before_provider(self):
        with self.assertRaisesRegex(CYCLE.CycleError, "disabled"):
            self.start("scheduled")

        def invalid(path, job):
            raise ValueError("wrong remote on last repository")

        with self.assertRaisesRegex(ValueError, "last repository"):
            CYCLE.Cycle(
                self.config, "weekly", "manual", plugin_root=self.plugin, resolver=invalid, provider=self.provider
            )
        self.assertEqual(self.provider.prepared, [])

    def test_finish_requires_all_repositories_and_persona_reports(self):
        cycle = self.start()
        self.select(cycle)
        self.record(cycle, "a")
        with self.assertRaisesRegex(CYCLE.CycleError, "every selected repository"):
            cycle.finish()
        with self.assertRaisesRegex(CYCLE.CycleError, "every configured persona"):
            self.record(cycle, "b", reports={})
        with self.assertRaisesRegex(CYCLE.CycleError, "inside this run"):
            self.record(cycle, "b", reports={PERSONA: str(self.config)})
        self.record(cycle, "b")
        (cycle.run_dir / "b.md").write_text("Changed after review")
        with self.assertRaisesRegex(CYCLE.CycleError, "changed after recording"):
            cycle.finish()
        self.assertFalse(cycle.ledger_path.exists())

    def test_changed_selection_plugin_and_pr_context(self):
        first = self.start()
        self.complete_clean(first)
        second = self.start()
        self.assertFalse(any(repo["selected"] for repo in second.receipt["repositories"].values()))
        self.complete_clean(second)
        self.provider.add_pr()
        third = self.start()
        self.assertTrue(all(repo["selected"] for repo in third.receipt["repositories"].values()))
        self.complete_clean(third)
        # A plugin release alone is not a reason to review an unchanged repository again.
        (self.plugin / "skills" / PERSONA / "SKILL.md").write_text("New instructions")
        fourth = self.start()
        self.assertFalse(any(repo["selected"] for repo in fourth.receipt["repositories"].values()))
        self.assertNotEqual(fourth.receipt["pin"]["plugin_sha256"], third.receipt["pin"]["plugin_sha256"])
        self.complete_clean(fourth)
        self.resolved["values"]["max_issues"] = 4
        fifth = self.start()
        self.assertTrue(all(repo["selected"] for repo in fifth.receipt["repositories"].values()))

    def probe(self, body):
        script = self.root / f"probe-{len(list(self.root.glob('probe-*')))}.py"
        script.write_text(body)
        self.graph_probe = [sys.executable, str(script)]

    def test_graph_unavailable_marks_run_degraded_with_launcher_error_text(self):
        error = "no daemon holds a lifetime lock in /fixture/cbm-daemon-1, but it contains runtime records"
        self.probe(
            "import json, sys\n"
            'print(json.dumps({"state": "unavailable", "condition": "leftover-runtime-records", '
            f'"error": {error!r}}}))\n'
            "sys.exit(3)\n"
        )
        cycle = self.start()
        self.assertEqual(self.probe_exit(cycle), 3)
        self.select(cycle)
        self.record(cycle, "a")
        summary = cycle.summary()
        self.assertEqual(
            summary["graph"], {"state": "unavailable", "condition": "leftover-runtime-records", "error": error}
        )
        self.assertTrue(summary["degraded"])
        self.assertEqual(summary["degraded_reasons"], ["a: graph unavailable: " + error, "graph unavailable: " + error])
        self.assertEqual([item["graph"]["state"] for item in summary["repositories"]], ["unavailable"] * 2)
        self.record(cycle, "b")
        finished = cycle.finish()
        # Degraded is reported beside the outcome; it does not relabel a completed review.
        self.assertEqual((finished["status"], finished["degraded"]), ("completed", True))
        receipt = json.loads((cycle.run_dir / "receipt.json").read_text())
        self.assertEqual(receipt["records"]["a"]["graph"]["error"], error)
        self.assertEqual(len(receipt["degraded_reasons"]), 3)

    def test_blocked_graph_probe_never_blocks_the_run_and_is_unavailable_when_needed(self):
        self.probe("import signal\nsignal.pause()\n")  # A client that neither answers nor fails.
        cycle = self.start()
        summary = cycle.summary()
        self.assertEqual((summary["graph"], summary["degraded"]), ({"state": "checking"}, False))
        self.select(cycle)
        self.record(cycle, "a")
        self.assertEqual(
            cycle.receipt["records"]["a"]["graph"],
            {"state": "unavailable", "error": "graph probe had not exited when this repository was recorded"},
        )
        self.assertTrue(cycle.summary()["degraded"])
        self.assertEqual(os.waitpid(cycle.receipt["graph_probe_pid"], os.WNOHANG), (0, 0))
        self.record(cycle, "b")
        finished = cycle.finish()
        self.assertEqual(
            finished["graph"], {"state": "unavailable", "error": "graph probe had not exited when the run ended"}
        )
        self.assertEqual(len(finished["degraded_reasons"]), 3)
        self.assertEqual(self.probe_exit(cycle), -signal.SIGKILL)
        receipt = json.loads((cycle.run_dir / "receipt.json").read_text())
        self.assertEqual((receipt["status"], receipt["graph"]["state"]), ("completed", "unavailable"))

    def test_graph_cleanup_denial_does_not_abort_finished_review(self):
        self.probe("import signal\nsignal.pause()\n")
        cycle = self.start()
        try:
            self.select(cycle)
            self.record(cycle, "a")
            self.record(cycle, "b")
            denial = PermissionError(errno.EPERM, "Operation not permitted")
            with patch.object(CYCLE.os, "killpg", side_effect=denial):
                finished = cycle.finish()
            self.assertEqual((finished["status"], finished["degraded"]), ("completed", True))
            self.assertEqual(finished["graph"]["state"], "unavailable")
            self.assertIn(str(denial), finished["graph"]["error"])
            receipt = json.loads((cycle.run_dir / "receipt.json").read_text())
            self.assertEqual((receipt["status"], receipt["graph"]), ("completed", finished["graph"]))
        finally:
            # The refused cleanup leaves only this fixture's private process group alive.
            os.killpg(cycle.receipt["graph_probe_pid"], signal.SIGKILL)
            self.probe_exit(cycle)

    def test_default_graph_probe_is_the_pinned_launcher_preflight(self):
        self.assertEqual(
            CYCLE.graph_probe_argv("/pinned/plugin"),
            [sys.executable, "/pinned/plugin/scripts/code-graph.py", "launcher-preflight"],
        )
        (self.plugin / "scripts/code-graph.py").write_text(
            'import sys\nassert sys.argv[1:] == ["launcher-preflight"]\n'
            'print(__file__, file=sys.stderr)\nprint(\'{"state": "available"}\')\n'
        )
        self.graph_probe = None
        cycle = self.start()
        self.probe_exit(cycle)
        self.assertEqual(
            (cycle.run_dir / "graph-probe.err").read_text().strip(), str(cycle.run_dir / "plugin/scripts/code-graph.py")
        )
        self.assertEqual(cycle.summary()["graph"], {"state": "available"})

    def test_deferred_preparation_retries_without_advancing_baseline(self):
        first = self.start()
        self.complete_clean(first)
        original = json.loads(first.ledger_path.read_text())["repositories"]["b"]["fingerprint"]
        self.provider.failed.add("b")
        second = self.start()
        self.select(second)
        self.record(second, "b", status="deferred", reason="fetch failed", reports={})
        result = second.finish()
        self.assertEqual(result["status"], "completed-with-deferrals")
        ledger = json.loads(second.ledger_path.read_text())
        self.assertEqual(ledger["repositories"]["b"]["fingerprint"], original)
        self.provider.failed.clear()
        third = self.start()
        self.assertTrue(third.receipt["repositories"]["b"]["selected"])

    def test_pr_readback_final_review_and_closed_work_baseline(self):
        self.resolved["values"]["final_review"] = True
        cycle = self.start()
        self.select(
            cycle,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "one",
                    "repository": "a",
                    "summary": "fix a bug",
                }
            ],
        )
        self.provider.add_pr()
        final = cycle.run_dir / "final.md"
        final.write_text("Fresh exact-head review evidence")
        pr = {
            "number": 1,
            "expected_head": "c" * 40,
            "issue_ids": ["one"],
            "final_review": {"head": "b" * 40, "approved": True, "report": str(final)},
        }
        outcomes = [{"id": "one", "status": "pr-open"}]
        with self.assertRaisesRegex(CYCLE.CycleError, "head/base"):
            self.record(cycle, status="pr-open", issues=outcomes, prs=[pr])
        pr["expected_head"] = "b" * 40
        self.record(cycle, status="pr-open", issues=outcomes, prs=[pr])
        self.record(cycle, "b")
        self.reconcile_deferred(cycle)
        cycle.finish()
        ledger = json.loads(cycle.ledger_path.read_text())
        self.assertEqual(ledger["repositories"]["a"]["pending"], [])
        self.assertEqual(len(ledger["repositories"]["a"]["awaiting_prs"]), 1)
        self.assertEqual(ledger["repositories"]["a"]["awaiting_prs"][0]["delivery_state"], "ready-awaiting-release")
        second = self.start()
        self.assertFalse(second.receipt["repositories"]["a"]["selected"])
        self.complete_clean(second)
        self.provider.prs = []
        third = self.start()
        self.assertTrue(third.receipt["repositories"]["a"]["selected"])

    def test_pr_change_after_record_prevents_finish(self):
        cycle = self.start()
        self.select(
            cycle,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "one",
                    "repository": "a",
                    "summary": "fix",
                }
            ],
        )
        self.provider.add_pr()
        self.record(
            cycle,
            status="pr-open",
            issues=[{"id": "one", "status": "pr-open"}],
            prs=[{"number": 1, "expected_head": "b" * 40, "issue_ids": ["one"]}],
        )
        self.record(cycle, "b")
        self.reconcile_deferred(cycle)
        self.provider.prs[0]["head"] = "c" * 40
        with self.assertRaisesRegex(CYCLE.CycleError, "changed after recording"):
            cycle.finish()
        self.assert_baseline_not_advanced(cycle)

    def test_unfinished_draft_retains_reason_pending_work_and_retry(self):
        self.resolved["values"]["final_review"] = True
        cycle = self.start()
        self.select(
            cycle,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "one",
                    "repository": "a",
                    "summary": "fix",
                }
            ],
        )
        self.provider.add_pr(draft=True)
        pr = {"number": 1, "expected_head": "b" * 40, "issue_ids": ["one"], "delivery_state": "deferred-draft"}
        with self.assertRaisesRegex(CYCLE.CycleError, "requires reason"):
            self.record(cycle, status="pr-open", issues=[{"id": "one", "status": "deferred"}], prs=[pr])
        pr["reason"] = "Independent review found an unresolved regression; active owner retains WIP"
        cycle.values["max_prs"] = 0
        with self.assertRaisesRegex(CYCLE.CycleError, "max_prs exceeded"):
            self.record(cycle, status="pr-open", issues=[{"id": "one", "status": "deferred"}], prs=[pr])
        cycle.values.pop("max_prs")
        with self.assertRaisesRegex(CYCLE.CycleError, "drafts require deferred outcomes"):
            self.record(cycle, status="pr-open", issues=[{"id": "one", "status": "pr-open"}], prs=[pr])
        self.record(cycle, status="pr-open", issues=[{"id": "one", "status": "deferred"}], prs=[pr])
        self.record(cycle, "b")
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()["status"], "completed-with-deferrals")
        entry = json.loads(cycle.ledger_path.read_text())["repositories"]["a"]
        self.assertEqual(entry["awaiting_prs"][0]["reason"], pr["reason"])
        self.assertEqual(entry["awaiting_prs"][0]["delivery_state"], "deferred-draft")
        self.assertEqual(entry["pending"][0]["id"], "one")
        self.assertTrue(entry["retry_required"])
        self.assertTrue(self.start().receipt["repositories"]["a"]["selected"])

    def test_prior_pending_requires_explicit_accounting(self):
        cycle = self.start()
        self.select(
            cycle,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "later",
                    "repository": "a",
                    "summary": "needs work",
                }
            ],
        )
        self.record(
            cycle, status="deferred", reason="unable to fix now", issues=[{"id": "later", "status": "deferred"}]
        )
        self.record(cycle, "b")
        self.reconcile_deferred(cycle)
        cycle.finish()
        second = self.start()
        self.select(second)
        with self.assertRaisesRegex(CYCLE.CycleError, "every prior pending"):
            self.record(second)
        self.record(second, pending_resolutions=[{"id": "later", "reason": "Already corrected in refreshed source"}])
        second.finish()
        self.assertEqual(json.loads(second.ledger_path.read_text())["repositories"]["a"]["pending"], [])

    def test_over_budget_findings_are_retained_without_spending_cap(self):
        self.resolved["values"]["max_issues"] = 0
        cycle = self.start()
        self.select(cycle)
        self.record(
            cycle,
            "a",
            status="deferred",
            reason="No implementation allowance",
            deferred_findings=[{"id": "backlog", "summary": "Worthwhile bug outside allowance"}],
        )
        self.record(cycle, "b")
        self.reconcile_deferred(cycle)
        cycle.finish()
        second = self.start()
        self.assertEqual(second.receipt["repositories"]["a"]["prior_pending"][0]["id"], "backlog")
        self.select(second)
        self.record(second, "a", pending=["backlog"])
        self.assertEqual(second.finish()["status"], "completed-with-deferrals")

    def test_unchanged_carryover_skips_personas_and_checks_and_excludes_held_backlog(self):
        authority = self.root / "authority.md"
        authority.write_text("Explicit authorization: isolated fixture check only.")
        check = {
            "id": "unit",
            "cwd": ".",
            "identity_files": ["entry.py"],
            "setup": [sys.executable, "-c", "pass"],
            "test": [sys.executable, "-c", "pass"],
            "authorization": {
                "disposition": "authorized",
                "reason": "Verify unchanged carryover skips declared checks",
                "evidence": str(authority),
            },
        }
        self.resolved["repositories"][0]["values"]["checks"] = [check]

        def init_worktree(path):
            (path / "entry.py").write_text("ok = True\n")
            for args in (
                ["init"],
                ["config", "user.email", "fixture@example.invalid"],
                ["config", "user.name", "Fixture"],
                ["add", "entry.py"],
                ["commit", "-m", "Fixture commit"],
            ):
                subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)

        # 1. Complete review on both repos: `a` carries a pending finding; `b` has only held backlog.
        self.provider.add_issue(20)
        self.provider.issues[-1]["labels"] = ["consideration"]
        self.provider.add_issue(21)
        self.provider.issues[-1]["labels"] = ["blocked"]
        first = self.start()
        init_worktree(Path(first.receipt["repositories"]["a"]["worktree"]))
        self.assertEqual(first.handle({"op": "run-check", "repository": "a", "check": "unit"})["state"], "passed")
        self.select(first)
        held_backlog = [
            {"number": 20, "status": "pending", "reason": "consideration"},
            {"number": 21, "status": "pending", "reason": "blocked"},
        ]
        self.record(
            first,
            "a",
            status="deferred",
            reason="Worthwhile finding left unselected",
            deferred_findings=[{"id": "a:carry", "summary": "Carry forward"}],
            issue_backlog=held_backlog,
        )
        self.record(
            first,
            "b",
            status="deferred",
            reason="Only held backlog remains",
            issue_backlog=held_backlog,
        )
        self.assertEqual(first.finish()["status"], "completed-with-deferrals")
        ledger = json.loads(first.ledger_path.read_text())["repositories"]
        self.assertIsNotNone(ledger["a"]["fingerprint"])
        self.assertFalse(ledger["a"]["retry_required"])
        self.assertFalse(ledger["a"]["backlog_pending"])
        self.assertIsNotNone(ledger["b"]["fingerprint"])
        self.assertFalse(ledger["b"]["retry_required"])
        self.assertFalse(ledger["b"]["backlog_pending"])

        # 2. Second start on unchanged state: `a` is pending-work-only (no reports, no checks); `b` is skipped.
        second = self.start()
        a2, b2 = second.receipt["repositories"]["a"], second.receipt["repositories"]["b"]
        self.assertTrue(a2["selected"])
        self.assertEqual(a2["selection_reason"], CYCLE.PENDING_ONLY)
        self.assertEqual(second.required_reports(a2), [])
        self.assertFalse(second.checks_required(a2))
        summary_a2 = next(item for item in second.summary()["repositories"] if item["id"] == "a")
        self.assertEqual(summary_a2["required_reports"], [])
        self.assertNotIn("checks", summary_a2)
        self.assertFalse(b2["selected"])
        self.assertEqual(b2["selection_reason"], "unchanged-without-pending-work")
        # Carried pending item can still be selected for repair and recorded without persona reports or run-check.
        second.acquire_repair(["a"])
        second.select(
            {
                "issues": [
                    {
                        "id": "a:carry",
                        "repository": "a",
                        "summary": "Carry forward",
                        "acceptance_criteria": [{"id": "source", "description": "Fix carry", "scope": "source"}],
                    }
                ]
            }
        )
        self.record(
            second,
            "a",
            status="deferred",
            reason="Still waiting on owner decision",
            reports={},
            issues=[{"id": "a:carry", "status": "deferred"}],
            pending=["a:carry"],
            issue_backlog=held_backlog,
        )
        self.reconcile_deferred(second)
        # Reconciliation marked issues deferred, so clear via a non-repair carryover pass to test unchanged persistence.
        self.assertEqual(second.finish()["status"], "completed-with-deferrals")
        ledger_after_reconcile = json.loads(second.ledger_path.read_text())["repositories"]
        self.assertEqual(ledger_after_reconcile["a"]["fingerprint"], ledger["a"]["fingerprint"])
        self.assertTrue(ledger_after_reconcile["a"]["retry_required"])

        # 3. Clean complete review carrying `a:carry`, then verify non-repair carryover keeps retry_required False.
        third = self.start()
        self.assertEqual(third.receipt["repositories"]["a"]["selection_reason"], "review-required")
        init_worktree(Path(third.receipt["repositories"]["a"]["worktree"]))
        self.assertEqual(third.handle({"op": "run-check", "repository": "a", "check": "unit"})["state"], "passed")
        self.select(third)
        self.record(
            third,
            "a",
            status="deferred",
            reason="Still waiting on owner decision",
            pending=["a:carry"],
            issue_backlog=held_backlog,
        )
        self.assertEqual(third.finish()["status"], "completed-with-deferrals")
        fourth = self.start()
        self.assertEqual(fourth.receipt["repositories"]["a"]["selection_reason"], CYCLE.PENDING_ONLY)
        self.select(fourth)
        self.record(
            fourth,
            "a",
            status="deferred",
            reason="Still waiting on owner decision",
            reports={},
            pending=["a:carry"],
            issue_backlog=held_backlog,
        )
        self.assertEqual(fourth.finish()["status"], "completed-with-deferrals")
        ledger_fourth = json.loads(fourth.ledger_path.read_text())["repositories"]
        self.assertFalse(ledger_fourth["a"]["retry_required"])
        self.assertEqual(ledger_fourth["a"]["fingerprint"], ledger["a"]["fingerprint"])

        def discard_probe(probe):
            probe.close("incomplete", "probe cleanup")
            shutil.rmtree(probe.run_dir)
            CYCLE.write_json(fourth.last_cycle_path, {"run_id": fourth.run_id})

        # 4. Architecture rotation member still receives all configured personas and checks even when unchanged.
        self.resolved["values"]["architecture"] = {
            "max_issues": 4,
            "max_filed_issues": 4,
            "groups": {"delivery": {"repositories": ["a", "b"], "focus": "delivery handoff", "complexity": 5}},
        }
        arch = self.start()
        a_arch, b_arch = arch.receipt["repositories"]["a"], arch.receipt["repositories"]["b"]
        self.assertFalse(a_arch["incomplete_prior_cycle"])
        self.assertFalse(b_arch["incomplete_prior_cycle"])
        self.assertEqual(a_arch["selection_reason"], "architecture-snapshot")
        self.assertEqual(arch.required_reports(a_arch), [PERSONA])
        self.assertTrue(arch.checks_required(a_arch))
        self.assertEqual(b_arch["selection_reason"], "architecture-snapshot")
        self.assertEqual(arch.required_reports(b_arch), [PERSONA])
        discard_probe(arch)
        del self.resolved["values"]["architecture"]

        # 5. Any change (held -> ready, new PR, policy, or HEAD) triggers full review-required.
        self.provider.issues[0]["labels"] = ["ready"]
        changed_issue = self.start()
        for rid in ("a", "b"):
            repo = changed_issue.receipt["repositories"][rid]
            self.assertFalse(repo["incomplete_prior_cycle"])
            self.assertEqual(repo["selection_reason"], "review-required")
            self.assertEqual(changed_issue.required_reports(repo), [PERSONA])
        self.assertTrue(changed_issue.checks_required(changed_issue.receipt["repositories"]["a"]))
        discard_probe(changed_issue)
        self.provider.issues[0]["labels"] = ["consideration"]

        self.provider.add_pr()
        changed_pr = self.start()
        self.assertFalse(changed_pr.receipt["repositories"]["a"]["incomplete_prior_cycle"])
        self.assertEqual(changed_pr.receipt["repositories"]["a"]["selection_reason"], "review-required")
        self.assertTrue(changed_pr.checks_required(changed_pr.receipt["repositories"]["a"]))
        discard_probe(changed_pr)
        self.provider.prs.clear()

        self.resolved["values"]["max_issues"] = 9
        changed_policy = self.start()
        self.assertFalse(changed_policy.receipt["repositories"]["a"]["incomplete_prior_cycle"])
        self.assertEqual(changed_policy.receipt["repositories"]["a"]["selection_reason"], "review-required")
        self.assertTrue(changed_policy.checks_required(changed_policy.receipt["repositories"]["a"]))
        discard_probe(changed_policy)
        self.resolved["values"]["max_issues"] = 5

        with patch.object(
            self.provider,
            "prepare",
            side_effect=lambda repo, run_id, wt: {
                **FakeProvider.prepare(self.provider, repo, run_id, wt),
                "head": "c" * 40,
            },
        ):
            changed_head = self.start()
            self.assertFalse(changed_head.receipt["repositories"]["a"]["incomplete_prior_cycle"])
            self.assertEqual(changed_head.receipt["repositories"]["a"]["selection_reason"], "review-required")
            self.assertEqual(changed_head.required_reports(changed_head.receipt["repositories"]["a"]), [PERSONA])
            self.assertTrue(changed_head.checks_required(changed_head.receipt["repositories"]["a"]))
            discard_probe(changed_head)

    def test_review_only_without_fix_cap_and_compact_output(self):
        self.resolved["values"]["delivery"] = "review"
        del self.resolved["values"]["max_issues"]
        cycle = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, "review-only"):
            self.select(
                cycle,
                [
                    {
                        "acceptance_criteria": [
                            {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                        ],
                        "id": "one",
                        "repository": "a",
                        "summary": "fix",
                    }
                ],
            )
        packet = cycle.summary()
        self.assertNotIn("receipt", packet)
        self.assertNotIn("plugin_files", json.dumps(packet))
        self.assertTrue(Path(packet["repositories"][0]["pr_context_path"]).is_file())
        self.complete_clean(cycle)
        second = self.start()
        self.assertTrue(all(repo["worktree"] is None for repo in second.receipt["repositories"].values()))
        self.assertFalse((second.run_dir / "worktrees").exists())

    def test_disproved_candidate_can_finish_without_pr_or_pending(self):
        cycle = self.start()
        self.select(
            cycle,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "false-alarm",
                    "repository": "a",
                    "summary": "suspected bug",
                }
            ],
        )
        self.record(
            cycle,
            issues=[{"id": "false-alarm", "status": "not-actionable", "reason": "Regression fixture disproves claim"}],
        )
        self.record(cycle, "b")
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()["status"], "completed")
        self.assertEqual(json.loads(cycle.ledger_path.read_text())["repositories"]["a"]["pending"], [])

    def companion_fixture(self, draft=False, grouped=False):
        self.resolved["values"]["final_review"] = True
        cycle = self.start()
        selected = [
            {
                "acceptance_criteria": [
                    {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                ],
                "id": "canonical",
                "repository": "a",
                "summary": "one underlying defect",
            }
        ]
        if grouped:
            selected.append(
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "resolved",
                    "repository": "a",
                    "summary": "other fix in grouped primary",
                }
            )
        self.select(cycle, selected)
        self.provider.add_pr(1)
        self.provider.add_pr(2, head="c" * 40, draft=draft)
        self.provider.prs[1].update(base_repository="owner/b", url="https://github.com/owner/b/pull/2")
        self.provider.open_prs = lambda remote: copy.deepcopy(
            [
                pr
                for pr in self.provider.prs
                if pr["base_repository"] == remote.removeprefix("https://github.com/").removesuffix(".git")
            ]
        )
        final = cycle.run_dir / "independent.md"
        final.write_text("Independent reviews of each destination exact head and integration tests")
        primary = {
            "number": 1,
            "expected_head": "b" * 40,
            "issue_ids": ["canonical"],
            "final_review": {"head": "b" * 40, "approved": True, "report": str(final)},
        }
        if grouped:
            primary["issue_ids"].append("resolved")
        companion = {
            "number": 2,
            "expected_head": "c" * 40,
            "companion_issue_ids": ["canonical"],
            "final_review": {"head": "c" * 40, "approved": True, "report": str(final)},
        }
        if draft:
            companion.update(delivery_state="deferred-draft", reason="Consumer integration remains unfinished")
        return cycle, primary, companion

    def record_primary(self, cycle, primary):
        self.record(
            cycle,
            "a",
            status="pr-open",
            issues=[{"id": identity, "status": "pr-open"} for identity in primary["issue_ids"]],
            prs=[primary],
        )

    def test_cross_repository_companion_finish_and_ledger_restore(self):
        cycle, primary, companion = self.companion_fixture()
        # Destination may record first without manufacturing a local finding.
        self.record(cycle, "b", status="pr-open", prs=[companion])
        self.record_primary(cycle, primary)
        self.assertEqual(cycle.selection_counts(cycle.receipt["selected_issues"])["total"], 1)
        self.assertEqual(cycle.receipt["records"]["b"]["selection_counts"]["total"], 0)
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()["status"], "completed")
        ledger = json.loads(cycle.ledger_path.read_text())["repositories"]
        self.assertEqual(ledger["b"]["awaiting_prs"][0]["companion_issue_ids"], ["canonical"])
        restored = self.start()
        self.assertEqual(restored.receipt["repositories"]["b"]["prior_awaiting_prs"], ledger["b"]["awaiting_prs"])
        self.assertFalse(restored.receipt["repositories"]["b"]["selected"])

    def merged_resume_fixture(self, grouped=False):
        first, primary, companion = self.companion_fixture(draft=True, grouped=grouped)
        self.record_primary(first, primary)
        self.record(first, "b", status="pr-open", prs=[companion])
        self.reconcile_deferred(first)
        first.finish()
        merged = {**self.provider.prs[0], "state": "closed", "merged": True, "merge_commit": "d" * 40}
        self.provider.prs = self.provider.prs[1:]
        self.provider.merged_pr = lambda remote, number: copy.deepcopy(merged)
        second = self.start()
        self.select(
            second,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "canonical",
                    "repository": "a",
                    "summary": "one underlying defect",
                }
            ],
        )
        final = second.run_dir / "resume-final.md"
        final.write_text("Current independent exact-head primary and companion review")
        historical = {
            **primary,
            "issue_ids": ["canonical"],
            "delivery_state": "merged-primary",
            "final_review": {**primary["final_review"], "report": str(final)},
        }
        companion["final_review"]["report"] = str(final)
        return second, historical, companion, merged

    def record_historical_primary(self, cycle, historical):
        self.record(
            cycle,
            "a",
            status="pr-open",
            issues=[{"id": "canonical", "status": "pr-open"}],
            prs=[historical],
            pending_resolutions=[
                {"id": "canonical", "reason": "Verified historical primary; companion delivered or explicitly retained"}
            ],
        )

    def test_merged_primary_resumes_companion_across_repeated_deferrals(self):
        second, historical, companion, merged = self.merged_resume_fixture()
        self.record_historical_primary(second, historical)
        self.record(second, "b", status="pr-open", prs=[companion])
        self.reconcile_deferred(second)
        self.assertEqual(second.finish()["status"], "completed-with-deferrals")
        ledger = json.loads(second.ledger_path.read_text())["repositories"]
        self.assertEqual(ledger["a"]["awaiting_prs"], [])
        self.assertEqual(ledger["a"]["pending"][0]["primary_delivery"]["head"], historical["expected_head"])
        self.provider.prs[0]["draft"] = False
        third = self.start()
        self.select(
            third,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "canonical",
                    "repository": "a",
                    "summary": "one underlying defect",
                }
            ],
        )
        final = third.run_dir / "final.md"
        final.write_text("Independent final exact-head approvals")
        historical["final_review"]["report"] = str(final)
        companion["final_review"]["report"] = str(final)
        del companion["delivery_state"]
        del companion["reason"]
        self.record(third, "b", status="pr-open", prs=[companion])
        self.record_historical_primary(third, historical)
        self.reconcile_deferred(third)
        self.assertEqual(third.finish()["status"], "completed")
        ledger = json.loads(third.ledger_path.read_text())["repositories"]
        self.assertEqual(ledger["a"]["pending"], [])
        self.assertEqual(ledger["a"]["awaiting_prs"], [])
        self.assertEqual(len(ledger["b"]["awaiting_prs"]), 1)

    def merge_fixture(self, existing=False, startup_draft=False):
        self.resolved["values"].update(delivery="merge", final_review=True)
        if existing:
            self.provider.add_pr(draft=startup_draft)
        self.provider.open_prs = lambda remote: copy.deepcopy(
            [
                pr
                for pr in self.provider.prs
                if pr["base_repository"] == remote.removeprefix("https://github.com/").removesuffix(".git")
            ]
        )
        cycle = self.start()
        cycle.acquire_repair(["a", "b"])
        self.select(
            cycle,
            []
            if existing
            else [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "one",
                    "repository": "a",
                    "summary": "Fixture repair",
                }
            ],
        )
        report = cycle.run_dir / "merge.md"
        report.write_text(
            "Independent exact-head approval; focused tests, base and dependencies verified; guarded merge"
        )
        pr = {
            "number": 1,
            "expected_head": "b" * 40,
            "delivery_state": "merged-existing" if existing else "merged",
            "final_review": {"head": "b" * 40, "approved": True, "report": str(report)},
            "test_evidence": str(report),
        }
        if not existing:
            pr["issue_ids"] = ["one"]
        merged = {
            "number": 1,
            "head": "b" * 40,
            "base_ref": "main",
            "base_repository": "owner/a",
            "url": "https://github.com/owner/a/pull/1",
            "state": "closed",
            "draft": False,
            "merged": True,
            "merge_commit": "d" * 40,
        }
        self.provider.merged_pr = lambda remote, number: copy.deepcopy(merged)
        self.provider.prs = []
        return cycle, pr, merged

    def record_merge(self, cycle, pr, existing=False):
        return self.record(
            cycle, status="merged", issues=[] if existing else [{"id": "one", "status": "merged"}], prs=[pr]
        )

    def test_merge_delivery_lifecycle_and_reconciliation(self):
        cycle, pr, merged = self.merge_fixture()
        self.assertTrue(cycle.summary()["repair_allowed"])
        self.record_merge(cycle, pr)
        self.record(cycle, "b")
        with self.assertRaisesRegex(CYCLE.CycleError, "reconciliation"):
            cycle.finish()
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()["status"], "completed")
        ledger = json.loads(cycle.ledger_path.read_text())["repositories"]["a"]
        self.assertEqual(ledger["awaiting_prs"], [])
        self.assertEqual(ledger["pending"], [])
        self.assertEqual(cycle.receipt["records"]["a"]["prs"][0]["merge_commit"], merged["merge_commit"])

    def test_existing_pr_merge_without_findings_requires_snapshot_and_reconciliation(self):
        cycle, pr, merged = self.merge_fixture(existing=True)
        self.record_merge(cycle, pr, existing=True)
        self.record(cycle, "b")
        self.assertEqual(cycle.receipt["selected_issues"], [])
        with self.assertRaisesRegex(CYCLE.CycleError, "reconciliation"):
            cycle.finish()
        CYCLE.reconciliation.snapshot(cycle)
        for rid in ("a", "b"):
            CYCLE.reconciliation.record(
                cycle,
                {"repository": rid, "status": "reviewed", "report": str(cycle.run_dir / "merge.md"), "decisions": []},
            )
        self.assertEqual(cycle.finish()["status"], "completed")
        self.assertEqual(cycle.receipt["records"]["a"]["prs"][0]["delivery_state"], "merged-existing")

    def test_existing_merge_provenance_authority_and_pr_ceiling(self):
        cycle, pr, merged = self.merge_fixture(existing=True)
        for field, value, message in [("head", "e" * 40, "startup PR"), ("base_ref", "other", "startup PR")]:
            with patch.dict(cycle.receipt["repositories"]["a"]["open_prs"][0], {field: value}):
                with self.assertRaisesRegex(CYCLE.CycleError, message):
                    self.record_merge(cycle, pr, existing=True)
        with patch.dict(pr, {"issue_ids": ["made-up"]}):
            with self.assertRaisesRegex(CYCLE.CycleError, "invent canonical"):
                self.record_merge(cycle, pr, existing=True)
        with patch.dict(cycle.values, {"delivery": "pr"}):
            with self.assertRaisesRegex(CYCLE.CycleError, "merge authority"):
                self.record_merge(cycle, pr, existing=True)
        with patch.dict(cycle.values, {"max_prs": 0}):
            with self.assertRaisesRegex(CYCLE.CycleError, "max_prs"):
                self.record_merge(cycle, pr, existing=True)

    def test_merge_delivery_rejects_missing_test_evidence_stale_review_and_provider_evidence(self):
        cycle, pr, merged = self.merge_fixture()
        with patch.dict(pr, {"merge_gate": {"head": "b" * 40}}):
            with self.assertRaisesRegex(CYCLE.CycleError, "test_evidence"):
                self.record_merge(cycle, pr)
        without = {key: value for key, value in pr.items() if key != "test_evidence"}
        with self.assertRaisesRegex(CYCLE.CycleError, "test_evidence"):
            self.record_merge(cycle, without)
        with patch.dict(pr["final_review"], {"head": "e" * 40}):
            with self.assertRaisesRegex(CYCLE.CycleError, "final review"):
                self.record_merge(cycle, pr)
        for field, value, message in [
            ("head", "e" * 40, "head/base"),
            ("base_ref", "other", "head/base"),
            ("base_repository", "other/a", "identity"),
            ("merged", False, "provider-verified"),
            ("state", "open", "provider-verified"),
            ("draft", True, "provider-verified"),
            ("merge_commit", None, "provider-verified"),
        ]:
            with patch.dict(merged, {field: value}):
                with self.assertRaisesRegex(CYCLE.CycleError, message):
                    self.record_merge(cycle, pr)
        with patch.dict(cycle.values, {"delivery": "pr"}):
            with self.assertRaisesRegex(CYCLE.CycleError, "merge authority"):
                self.record_merge(cycle, pr)

    def squash_merged_run(self, criteria, assessed):
        """A repair squash-merged with an expected-head guard: the merge commit has one parent and
        the provider stub offers no commit lookup. The requests are written out as an agent sends them."""
        self.resolved["values"].update(delivery="merge", final_review=True)
        cycle = self.start()
        cycle.acquire_repair(["a"])
        issue = {
            "id": "a:restart-helper",
            "repository": "a",
            "summary": "Restart helper calls the guard with a removed signature",
            **criteria,
        }
        reply = cycle.handle({"op": "select", "issues": [issue]})
        cycle.handle(
            {
                "op": "declare-deliveries",
                "deliveries": [
                    {
                        "id": "primary",
                        "finding": "a:restart-helper",
                        "repository": "a",
                        "role": "primary",
                        "number": 1,
                        "owner": "review-and-repair",
                        "reason": "source repair",
                    }
                ],
            }
        )
        for name in ("discovery.md", "tests.md", "review.md", "acceptance.md", "reconciliation.md"):
            (cycle.run_dir / name).write_text("Fixture " + name)
        self.provider.merged_pr = lambda remote, number: {
            "number": 1,
            "head": "b" * 40,
            "base_ref": "main",
            "base_repository": "owner/a",
            "url": "https://github.com/owner/a/pull/1",
            "state": "closed",
            "draft": False,
            "merged": True,
            "merge_commit": "d" * 40,
        }
        record = {
            "op": "record",
            "repository": "a",
            "status": "merged",
            "reviewed_head": SHA,
            "reports": {PERSONA: "discovery.md"},
            "issues": [{"id": "a:restart-helper", "status": "merged"}],
            "prs": [
                {
                    "number": 1,
                    "expected_head": "b" * 40,
                    "issue_ids": ["a:restart-helper"],
                    "delivery_state": "merged",
                    "test_evidence": "tests.md",
                    "final_review": {"head": "b" * 40, "approved": True, "report": "review.md"},
                }
            ],
            "pending": [],
            "pending_resolutions": [],
            "deferred_findings": [],
            "issue_backlog": [],
            "filed_issues": [],
            "completion_assessments": [
                {
                    "finding": "a:restart-helper",
                    "authority": "Authorized source repair",
                    "report": "acceptance.md",
                    "criteria": assessed,
                    "review": {"reviewer": "Independent reviewer", "independent": True, "approved": True},
                }
            ],
        }
        self.assertEqual(cycle.handle(record), {"status": "recorded", "repository": "a", "outcome": "merged"})
        self.record(cycle, "b")
        self.assertEqual(cycle.handle({"op": "reconciliation-snapshot"})["status"], "frozen")
        self.assertEqual(
            cycle.handle(
                {
                    "op": "reconcile",
                    "repository": "a",
                    "status": "reviewed",
                    "report": "reconciliation.md",
                    "decisions": [],
                }
            )["status"],
            "reconciled",
        )
        return cycle, reply, cycle.handle({"op": "finish"})

    def test_ready_check_prints_the_ready_command_or_what_differs_and_changes_nothing(self):
        self.provider.add_pr(draft=True)
        cycle = self.start()
        request = {"op": "ready-check", "repository": "a", "number": 1, "expected_head": "b" * 40, "issue_ids": []}
        with self.assertRaisesRegex(CYCLE.CycleError, "authorized repair owner"):
            cycle.handle(request)
        cycle.handle({"op": "acquire-repair", "repositories": ["a"]})
        self.select(cycle)
        before = (json.loads((cycle.run_dir / "receipt.json").read_text()), copy.deepcopy(self.provider.prs))
        self.assertEqual(
            cycle.handle(request),
            {
                "status": "go",
                "command": "gh pr ready 1 --repo github.com/owner/a",
                "verified": {"head": "b" * 40, "base_ref": "main"},
            },
        )
        for field, value, differs in [
            ("head", "c" * 40, {"field": "head", "expected": "b" * 40, "actual": "c" * 40}),
            ("base_ref", "release", {"field": "base_ref", "expected": "main", "actual": "release"}),
            ("base_repository", "other/a", {"field": "repository", "expected": "owner/a", "actual": "other/a"}),
            ("head_repository", "fork/a", {"field": "head_repository", "expected": "owner/a", "actual": "fork/a"}),
            ("draft", False, {"field": "draft", "expected": True, "actual": False}),
        ]:
            with self.subTest(field=field), patch.dict(self.provider.prs[0], {field: value}):
                reply = cycle.handle(request)
                self.assertEqual((reply["status"], differs in reply["differs"]), ("stop", True))
                self.assertNotIn("command", reply)
        self.assertEqual(
            cycle.handle({**request, "number": 2}),
            {"status": "stop", "differs": [{"field": "state", "expected": "open", "actual": "not open"}]},
        )
        for invalid in (
            {**request, "expected_head": "b" * 7},
            {**request, "number": "1"},
            {**request, "tested_base": SHA},
            {**request, "repository": "b"},
            {"op": "ready-check", "repository": "a", "number": 1},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(CYCLE.CycleError):
                cycle.handle(invalid)
        after = json.loads((cycle.run_dir / "receipt.json").read_text())
        self.assertEqual(
            ({key: value for key, value in after.items() if key != "progress"}, self.provider.prs),
            ({key: value for key, value in before[0].items() if key != "progress"}, before[1]),
        )

    def merge_check_fixture(self):
        self.resolved["values"].update(delivery="merge", final_review=True)
        self.provider.add_pr()
        cycle = self.start()
        cycle.handle({"op": "acquire-repair", "repositories": ["a"]})
        self.select(cycle)
        for name in ("tests.md", "review.md"):
            (cycle.run_dir / name).write_text(f"Fixture {name} for head " + "b" * 40)
        live = {
            "number": 1,
            "head": "b" * 40,
            "base_ref": "main",
            "base_repository": "owner/a",
            "url": "https://github.com/owner/a/pull/1",
            "state": "open",
            "draft": False,
            "merged": False,
            "merge_commit": None,
            "mergeable": True,
            "mergeable_state": "clean",
        }
        self.provider.merged_pr = lambda remote, number: copy.deepcopy(live)
        self.provider.checks = [{"name": "unit", "state": "success"}, {"name": "docs", "state": "skipped"}]
        request = {
            "op": "merge-check",
            "issue_ids": [],
            "repository": "a",
            "number": 1,
            "expected_head": "b" * 40,
            "tested_base": SHA,
            "test_evidence": "tests.md",
            "review": "review.md",
        }
        return cycle, request, live

    def test_merge_check_prints_the_guarded_squash_merge_for_the_head_it_verified(self):
        cycle, request, live = self.merge_check_fixture()
        before = json.loads((cycle.run_dir / "receipt.json").read_text())
        self.assertEqual(
            cycle.handle(request),
            {
                "status": "go",
                "command": "gh pr merge 1 --repo github.com/owner/a --squash --delete-branch --match-head-commit "
                + "b" * 40,
                "verified": {
                    "head": "b" * 40,
                    "base_ref": "main",
                    "default_head": SHA,
                    "mergeable_state": "clean",
                    "checks": 2,
                    "checks_not_passed": [],
                },
            },
        )
        self.provider.checks = []  # A repository with no checks at all is go.
        self.assertEqual((cycle.handle(request)["status"], cycle.handle(request)["verified"]["checks"]), ("go", 0))
        # A check the provider does not require is reported and never stops.
        failing = [
            {"name": "unit", "state": "success"},
            {"name": "preview", "state": "failure"},
            {"name": "slow", "state": "in_progress"},
        ]
        with patch.object(self.provider, "checks", failing), patch.dict(live, {"mergeable_state": "unstable"}):
            reply = cycle.handle(request)
            self.assertEqual((reply["status"], reply["verified"]["checks_not_passed"]), ("go", failing[1:]))
        # tested_base is optional. A default branch that moved since is a note on a go reply, naming both commits.
        without = {key: value for key, value in request.items() if key != "tested_base"}
        with patch.object(self.provider, "default_head", "e" * 40):
            self.assertEqual((cycle.handle(without)["status"], "note" in cycle.handle(without)), ("go", False))
            moved = cycle.handle(request)
            self.assertEqual(
                (moved["status"], moved["command"], moved["note"]),
                ("go", cycle.handle(without)["command"], f"default branch moved from tested base {SHA} to {'e' * 40}"),
            )
        # The evidence files exist and are nonempty; what they say is the agent's.
        (cycle.run_dir / "plain.md").write_text("Independent review")
        self.assertEqual(cycle.handle({**request, "review": "plain.md", "test_evidence": "plain.md"})["status"], "go")
        after = json.loads((cycle.run_dir / "receipt.json").read_text())
        self.assertEqual(
            {key: value for key, value in after.items() if key != "progress"},
            {key: value for key, value in before.items() if key != "progress"},
        )

    def test_existing_pr_cannot_advance_after_linked_issue_is_put_on_hold(self):
        self.provider.add_issue()
        cycle, merge, _ = self.merge_check_fixture()
        self.provider.prs[0]["draft"] = True
        ready = {**{k: merge[k] for k in ("repository", "number", "expected_head", "issue_ids")}, "op": "ready-check"}
        self.provider.prs[0]["body"] = "Refs #7"
        self.assertEqual(cycle.handle(ready)["status"], "go")
        closed = {"number": 11, "state": "closed", "labels": []}
        with patch.object(self.provider, "reference", return_value=closed):
            self.provider.prs[0]["body"] = "Historical behavior predates #11"
            self.assertEqual(cycle.handle(merge)["status"], "go")
            self.provider.prs[0]["body"] = "Refs owner/a#11"
            with self.assertRaisesRegex(CYCLE.CycleError, "classification-needed"):
                cycle.handle(merge)
        self.provider.prs[0]["body"] = "Refs #7"
        self.provider.issues[0]["labels"] = ["blocked"]
        with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
            cycle.handle(ready)
        self.provider.prs[0].update(draft=False, body="Refs owner/a#7")
        with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
            cycle.handle(merge)
        self.provider.prs[0]["body"] = (
            'Context only: #7\n<a href="https://redirect.github.com/actions/checkout/issues/7">#7</a>'
        )
        self.assertEqual(cycle.handle(merge)["status"], "go")
        # The provider's manual link still binds when no implementation link is in the description.
        with patch.object(self.provider, "pr_links", return_value=("Fixture", "", {("owner/a", 7)})):
            with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
                cycle.handle(merge)
            self.provider.issues_failed = True
            with self.assertRaisesRegex(CYCLE.CycleError, "provider failure"):
                cycle.handle(merge)

    def test_refs_to_pull_request_do_not_hold_repair_ready_or_merge_checks(self):
        pr_response = json.dumps(
            {
                "number": 44,
                "state": "closed",
                "html_url": "https://github.com/owner/a/pull/44",
                "pull_request": {"url": "https://api.github.com/repos/owner/a/pulls/44"},
            }
        )
        with patch.object(CYCLE, "command", return_value=pr_response):
            self.assertIsNone(CYCLE.Provider().reference("github.com", "owner/a", 44))

        self.resolved["values"].update(delivery="merge", final_review=True)
        self.provider.add_issue(7)
        self.provider.add_issue(9)
        self.provider.issues[-1]["labels"] = ["blocked"]
        self.provider.add_pr(number=1, head="b" * 40, draft=True)
        self.provider.prs[0]["body"] = "Refs #7\nRefs #44\nDepends on owner/a#45"
        real_reference = self.provider.reference

        def reference(host, slug, number):
            if number in (44, 45):
                return None
            return real_reference(host, slug, number)

        with patch.object(self.provider, "reference", side_effect=reference):
            cycle = self.start()
            cycle.handle({"op": "acquire-repair", "repositories": ["a"]})
            with self.assertRaisesRegex(CYCLE.CycleError, "owner/a#44 is a PR, expected an issue"):
                CYCLE.gate.selection(
                    cycle,
                    {"id": "bad-pr-issue", "repository": "a", "summary": "Fix #44", "existing_issue_numbers": [44]},
                    merged=False,
                )
            self.select(
                cycle,
                [
                    {
                        "id": "fix-7",
                        "repository": "a",
                        "summary": "Refs #44",
                        "existing_issue_numbers": [7],
                    }
                ],
            )
            for name in ("tests.md", "review.md"):
                (cycle.run_dir / name).write_text(f"Fixture {name} for head " + "b" * 40)
            live = {
                "number": 1,
                "head": "b" * 40,
                "base_ref": "main",
                "base_repository": "owner/a",
                "url": "https://github.com/owner/a/pull/1",
                "state": "open",
                "draft": False,
                "merged": False,
                "merge_commit": None,
                "mergeable": True,
                "mergeable_state": "clean",
            }
            self.provider.merged_pr = lambda remote, number: copy.deepcopy(live)
            base = {"repository": "a", "number": 1, "expected_head": "b" * 40, "issue_ids": ["fix-7"]}
            self.assertEqual(cycle.handle({**base, "op": "repair-check"})["status"], "go")
            self.assertEqual(cycle.handle({**base, "op": "ready-check"})["status"], "go")
            self.provider.prs[0].update(draft=False, body="Refs #7\nRefs #44\nFixes #45")
            merge = {**base, "op": "merge-check", "test_evidence": "tests.md", "review": "review.md"}
            self.assertEqual(cycle.handle(merge)["status"], "go")
            # Explicit GitHub closing links still require real issues.
            with patch.object(
                self.provider, "pr_links", return_value=("Fixture", "Refs #7", {("owner/a", 7), ("owner/a", 44)})
            ):
                with self.assertRaisesRegex(CYCLE.CycleError, "owner/a#44 is a PR, expected an issue"):
                    cycle.handle(merge)
            # Held issues on a Refs line alongside a PR reference still hold delivery.
            self.provider.prs[0]["body"] = "Refs #7\nRefs #44\nRefs #9"
            with self.assertRaisesRegex(CYCLE.CycleError, "blocked"):
                cycle.handle(merge)

    def test_merge_check_stops_on_each_difference_and_prints_no_command(self):
        cycle, request, live = self.merge_check_fixture()
        for field, value, differs in [
            ("head", "c" * 40, {"field": "head", "expected": "b" * 40, "actual": "c" * 40}),
            ("base_ref", "release", {"field": "base_ref", "expected": "main", "actual": "release"}),
            ("base_repository", "other/a", {"field": "repository", "expected": "owner/a", "actual": "other/a"}),
            ("draft", True, {"field": "draft", "expected": False, "actual": True}),
            ("state", "closed", {"field": "state", "expected": "open", "actual": "closed"}),
            ("merged", True, {"field": "merged", "expected": False, "actual": True}),
            ("mergeable", False, {"field": "mergeable", "expected": True, "actual": False}),
            ("mergeable", None, {"field": "mergeable", "expected": True, "actual": None}),
            (
                "mergeable_state",
                "dirty",
                {
                    "field": "mergeable_state",
                    "expected": "none of blocked, behind, dirty",
                    "actual": "dirty",
                    "checks_not_passed": [],
                },
            ),
        ]:
            with self.subTest(field=field, value=value), patch.dict(live, {field: value}):
                self.assertEqual(cycle.handle(request), {"status": "stop", "differs": [differs]})
        # A required check that is failing or pending: the provider reports the PR blocked,
        # and the reply names the checks.
        for state in ("failure", "in_progress"):
            required = [{"name": "unit", "state": "success"}, {"name": "integration", "state": state}]
            with (
                self.subTest(check=state),
                patch.object(self.provider, "checks", required),
                patch.dict(live, {"mergeable_state": "blocked"}),
            ):
                self.assertEqual(
                    cycle.handle(request),
                    {
                        "status": "stop",
                        "differs": [
                            {
                                "field": "mergeable_state",
                                "expected": "none of blocked, behind, dirty",
                                "actual": "blocked",
                                "checks_not_passed": required[1:],
                            }
                        ],
                    },
                )
        with patch.dict(live, {"head": "c" * 40, "draft": True}):
            self.assertEqual([item["field"] for item in cycle.handle(request)["differs"]], ["draft", "head"])
        self.assertEqual(cycle.handle(request)["status"], "go")

    def test_merge_check_requires_merge_authority_ownership_and_named_evidence_files(self):
        cycle, request, live = self.merge_check_fixture()
        (cycle.run_dir / "empty.md").write_text("")
        for invalid, message in (
            ({**request, "review": "missing.md"}, None),
            ({**request, "test_evidence": "empty.md"}, "must not be empty"),
            ({**request, "repository": "b"}, "repair ownership"),
            ({key: value for key, value in request.items() if key != "review"}, "missing: review"),
            ({**request, "extra": 1}, "takes repository"),
            ({**request, "expected_head": "b" * 12}, "full commit SHA"),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex((CYCLE.CycleError, OSError), message or ""):
                cycle.handle(invalid)
        with patch.dict(cycle.values, {"delivery": "pr"}), self.assertRaisesRegex(CYCLE.CycleError, "merge authority"):
            cycle.handle(request)
        unowned = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, "authorized repair owner"):
            unowned.handle(request)

    def test_squash_merged_repair_with_outside_authority_criterion_finishes_with_that_deferral(self):
        """The selection shape of run 238879a7db724d5a887bc53829eff6e9, which could only abort."""
        criteria = [
            {
                "id": "A",
                "description": "The helper uses the guard maintenance block and a test runs it",
                "scope": "source",
            },
            {"id": "B", "description": "Observed on a scheduled run after installation", "scope": "outside-authority"},
        ]
        waiting = {
            "id": "B",
            "status": "unresolved",
            "evidence": ["acceptance.md"],
            "blocker_kind": "authority",
            "blocker": "Installation and scheduled runs belong to release",
            "why_stop": "This run has source authority only",
            "next_condition": "A scheduled run after installation",
            "alternatives": [{"approach": "Run the installed job here", "result": "Outside source authority"}],
        }
        cycle, _, summary = self.squash_merged_run(
            {"acceptance_criteria": criteria}, [{"id": "A", "status": "satisfied", "evidence": ["tests.md"]}, waiting]
        )
        self.assertEqual(summary["status"], "completed-with-deferrals")
        assessment = cycle.receipt["records"]["a"]["completion_assessments"][0]
        self.assertEqual(
            (assessment["source_status"], assessment["operational_status"]), ("source_complete", "outside-authority")
        )
        ledger = json.loads(cycle.ledger_path.read_text())["repositories"]["a"]
        self.assertEqual((ledger["retry_required"], ledger["pending"], ledger["awaiting_prs"]), (False, [], []))


class CommandTests(unittest.TestCase):
    """The real main: each command loads the run from its receipt, performs one step, prints one result and exits."""

    def setUp(self):
        self.fixture = CycleTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def record_request(self, packet, rid, **extra):
        report = Path(packet["run_directory"]) / f"{rid}.md"
        report.write_text(f"Evidence review for {rid} 漢🙂")
        return {
            "op": "record",
            "repository": rid,
            "status": "no-op",
            "reviewed_head": SHA,
            "reports": {PERSONA: str(report)},
            "issues": [],
            "prs": [],
            "pending": [],
            "pending_resolutions": [],
            "deferred_findings": [],
            "issue_backlog": [],
            "filed_issues": [],
            "completion_assessments": [],
            **extra,
        }

    def test_start_then_inline_and_file_requests_malformed_input_and_finish(self):
        code, packet = self.fixture.command("manual")
        self.assertEqual((code, packet["status"], packet["next"]), (0, "active", {"op": "select"}))
        run_id, receipt_path = packet["run_id"], Path(packet["receipt_path"])
        # No process holds the run once the start command has returned.
        CYCLE.acquire_lock(Path(packet["run_directory"]) / "active.lock").close()
        before = receipt_path.read_bytes()
        for argv in (
            ["{bad json}"],
            ['{"op":'],
            [],
            ['{"op":"summary"}', "--request-file", str(receipt_path)],
            ['{"op":"unknown"}'],
        ):
            code, reply = self.fixture.command("op", "--run-id", run_id, *argv)
            self.assertEqual((code, reply["status"]), (2, "error"), argv)
        self.assertEqual(receipt_path.read_bytes(), before)
        self.assertEqual(
            self.fixture.command("op", "--run-id", run_id, '{"op":"select","issues":[]}'),
            (
                0,
                {
                    "status": "selected",
                    "count": 0,
                    "selection_counts": {"total": 0, "existing_backlog": 0, "new_findings": 0},
                    "acceptance_criteria": {},
                    "max_issues": 5,
                },
            ),
        )
        reason = "Verified fixture disproof 漢🙂 " * 600
        request_file = Path(packet["run_directory"]) / "request.json"
        for rid in ("a", "b"):
            request = self.record_request(packet, rid, reason=reason)
            if rid == "a":
                absent = ("status", "reports", "completion_assessments")
                missing = {key: value for key, value in request.items() if key not in absent}
                before = receipt_path.read_bytes()
                code, rejected = self.fixture.command("op", "--run-id", run_id, json.dumps(missing))
                self.assertEqual(code, 2)
                for field in absent:
                    self.assertIn(field, rejected["error"])
                self.assertEqual(receipt_path.read_bytes(), before)
            request_file.write_text(json.dumps(request, ensure_ascii=rid == "a"))
            self.assertEqual(
                self.fixture.command("op", "--run-id", run_id, "--request-file", str(request_file)),
                (0, {"status": "recorded", "repository": rid, "outcome": "no-op"}),
            )
            self.assertEqual(json.loads(receipt_path.read_text())["records"][rid]["reason"], reason)
        code, finished = self.fixture.command("op", "--run-id", run_id, '{"op":"finish"}')
        self.assertEqual((code, finished["status"], finished["next"]), (0, "completed", None))
        self.assertEqual(json.loads(receipt_path.read_text())["status"], "completed")
        code, reply = self.fixture.command("op", "--run-id", run_id, '{"op":"summary"}')
        self.assertEqual((code, reply["error"]), (2, "cannot continue: run already finished"))

    def test_status_on_a_job_with_no_state_directory_returns_an_empty_run_list(self):
        # The skill runs status first; on a job's first run the launcher has not yet created state_dir.
        state = self.fixture.root / "state"
        self.assertFalse(os.path.lexists(state))
        self.assertEqual(self.fixture.command("status"), (0, {"job": "weekly", "runs": []}))
        # Only that listing changes: a named run still needs recorded runs, and a shared directory is refused.
        self.assertEqual(self.fixture.command("status", "--run-id", "0" * 32)[0], 2)
        state.mkdir(mode=0o755)
        state.chmod(0o755)
        self.assertEqual(self.fixture.command("status")[0], 2)

    def test_abort_ends_the_run_and_later_commands_are_refused(self):
        _, packet = self.fixture.command("manual")
        code, reply = self.fixture.command("op", "--run-id", packet["run_id"], '{"op":"abort"}')
        self.assertEqual((code, reply["status"]), (0, "incomplete"))
        receipt = json.loads(Path(packet["receipt_path"]).read_text())
        self.assertEqual((receipt["status"], receipt["end_reason"]), ("incomplete", CYCLE.ABORTED))
        self.assertFalse(list((self.fixture.root / "state").glob("ledger-*.json")))
        code, reply = self.fixture.command("op", "--run-id", packet["run_id"], '{"op":"select","issues":[]}')
        self.assertEqual((code, reply["error"]), (2, "cannot continue: run was explicitly aborted"))
        self.assertEqual(self.fixture.command("manual")[0], 0)

    def test_second_command_on_a_run_with_an_operation_in_progress_reports_busy(self):
        cycle = self.fixture.start()  # This object holds the run as a command does while it works.
        before = (cycle.run_dir / "receipt.json").read_bytes()
        self.assertEqual(
            self.fixture.command("op", "--run-id", cycle.run_id, '{"op":"summary"}'),
            (75, {"status": "busy", "error": "another operation of this run is in progress"}),
        )
        self.assertEqual((cycle.run_dir / "receipt.json").read_bytes(), before)
        cycle.detach()
        self.assertEqual(self.fixture.command("op", "--run-id", cycle.run_id, '{"op":"summary"}')[0], 0)

    def test_whole_repair_cycle_runs_as_separate_processes(self):
        root = self.fixture.root / "separate"

        def run(*argv):
            result = subprocess.run(
                [sys.executable, __file__, "--command-fixture", str(root), *argv], capture_output=True, text=True
            )
            replies = result.stdout.splitlines()
            self.assertEqual(len(replies), 1, result.stderr)
            return result.returncode, json.loads(replies[0])

        code, packet = run("manual", "--host-application", "claude")
        self.assertEqual(
            (code, packet["status"], packet["next"], packet["host_application"]["value"]),
            (0, "active", {"op": "select"}, "claude"),
        )
        run_dir, receipt_path = Path(packet["run_directory"]), Path(packet["receipt_path"])

        def op(request):
            (run_dir / "request.json").write_text(json.dumps(request))
            code, reply = run("op", "--run-id", packet["run_id"], "--request-file", str(run_dir / "request.json"))
            self.assertEqual(code, 0, reply)
            return reply

        # The probe started by the start command outlives it; wait for its exit the way a later command detects it.
        with open(run_dir / "graph-probe.lock") as probe:
            fcntl.flock(probe, fcntl.LOCK_EX)
        issue = {
            "id": "fix",
            "repository": "a",
            "summary": "Fixture repair",
            "acceptance_criteria": [
                {"id": "source", "scope": "source", "description": "Resolve the synthetic source defect"}
            ],
        }
        self.assertTrue(op({"op": "acquire-repair", "repositories": ["a"]})["owner"])
        repair = json.loads(receipt_path.read_text())["repair"]
        self.assertEqual((repair["owner"], repair["owner_run"]), (True, packet["run_id"]))
        self.assertEqual(op({"op": "select", "issues": [issue]})["count"], 1)
        # The fixture PR is already ready: the check stops, exits 0 and prints no command.
        self.assertEqual(
            op({"op": "ready-check", "repository": "a", "number": 1, "expected_head": "b" * 40, "issue_ids": ["fix"]}),
            {"status": "stop", "differs": [{"field": "draft", "expected": True, "actual": False}]},
        )

        def completed(template, **judgments):
            """Edit the request file the launcher wrote and send that file back, as an agent does."""
            printed = op({"op": template, "repository": judgments.pop("repository")})
            path = Path(printed["request_file"])
            self.assertEqual(json.loads(path.read_text()), printed["request"])
            path.write_text(json.dumps({**printed["request"], **judgments}))
            code, reply = run("op", "--run-id", packet["run_id"], "--request-file", str(path))
            self.assertEqual(code, 0, reply)
            return reply

        for rid in ("a", "b"):
            (run_dir / f"{rid}.md").write_text(f"Evidence review for {rid}")
        self.assertEqual(
            completed(
                "record-template",
                repository="a",
                status="pr-open",
                reports={PERSONA: "a.md"},
                issues=[{"id": "fix", "status": "pr-open"}],
                prs=[{"number": 1, "expected_head": "b" * 40, "issue_ids": ["fix"]}],
                completion_assessments=[
                    {
                        "finding": "fix",
                        "authority": "Synthetic source repair",
                        "report": "a.md",
                        "criteria": [{"id": "source", "status": "satisfied", "evidence": ["a.md"]}],
                    }
                ],
            )["outcome"],
            "pr-open",
        )
        self.assertEqual(
            completed("record-template", repository="b", status="no-op", reports={PERSONA: "b.md"})["outcome"], "no-op"
        )
        self.assertEqual(op({"op": "summary"})["next"], {"op": "reconciliation-snapshot"})
        self.assertEqual(set(op({"op": "reconciliation-snapshot"})["repositories"]), {"a"})
        self.assertFalse(json.loads(receipt_path.read_text())["repair"]["owner"])
        report = run_dir / "reconciliation.md"
        report.write_text("Owned source and open PRs checked; no open issue needs a disposition.")
        self.assertEqual(
            completed("reconcile-template", repository="a", status="reviewed", report="reconciliation.md"),
            {"status": "reconciled", "repository": "a"},
        )
        finished = op({"op": "finish"})
        self.assertEqual(
            (finished["status"], finished["next"], finished["graph"]), ("completed", None, {"state": "available"})
        )
        receipt = json.loads(receipt_path.read_text())
        self.assertEqual((receipt["status"], receipt["end_reason"]), ("completed", "explicit finish"))
        self.assertEqual(
            {rid: record["graph"] for rid, record in receipt["records"].items()},
            {"a": {"state": "available"}, "b": {"state": "available"}},
        )
        # The graph was probed once, by the start command, however many processes followed.
        self.assertEqual((root / "probes").read_text(), "probe\n")
        self.assertEqual(run("status"), (0, {"job": "weekly", "runs": []}))
        self.assertEqual(run("op", "--run-id", packet["run_id"], '{"op":"summary"}')[0], 2)

    def test_manual_start_records_antigravity_host_application(self):
        root = self.fixture.root / "antigravity"
        result = subprocess.run(
            [
                sys.executable,
                __file__,
                "--command-fixture",
                str(root),
                "manual",
                "--host-application",
                "antigravity",
            ],
            capture_output=True,
            text=True,
        )
        replies = result.stdout.splitlines()
        self.assertEqual(len(replies), 1, result.stderr)
        packet = json.loads(replies[0])
        self.assertEqual(
            (result.returncode, packet["status"], packet["host_application"]),
            (0, "active", {"value": "antigravity", "source": "argument"}),
        )
        abort = subprocess.run(
            [
                sys.executable,
                __file__,
                "--command-fixture",
                str(root),
                "op",
                "--run-id",
                packet["run_id"],
                '{"op":"abort"}',
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(abort.returncode, 0, abort.stderr)

    def test_probe_started_by_a_command_still_reports_after_that_commands_process_group_is_killed(self):
        # Some hosts end a tool command by killing its whole process group as soon as the command returns.
        root, gate = self.fixture.root / "separate", self.fixture.root / "gate"
        probe = self.fixture.root / "gated-probe.py"
        probe.write_text(
            "import fcntl, sys\n"
            "with open(sys.argv[1]) as gate:\n"
            "    fcntl.flock(gate, fcntl.LOCK_EX)\n"
            'print(\'{"state": "available"}\')\n'
        )
        gate.touch()

        def run(*argv, **options):
            result = subprocess.run(
                [sys.executable, __file__, "--command-fixture", str(root), *argv],
                capture_output=True,
                text=True,
                **options,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        # A stand-in for the host's tool shell. The launcher command joins its process group, not the test runner's.
        with (
            subprocess.Popen(
                [sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE, process_group=0
            ) as host,
            open(gate) as held,
        ):
            # The probe cannot report until the test lets go of the gate, after the group is gone.
            fcntl.flock(held, fcntl.LOCK_EX)
            packet = run(
                "manual",
                process_group=host.pid,
                env={**os.environ, "COMMAND_FIXTURE_PROBE": json.dumps([sys.executable, str(probe), str(gate)])},
            )
            os.killpg(host.pid, signal.SIGKILL)
        # Returns once no probe holds the lock: it reported and exited, or it was killed.
        with open(Path(packet["run_directory"]) / "graph-probe.lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
        summary = run("op", "--run-id", packet["run_id"], '{"op":"summary"}')
        self.assertEqual((summary["graph"], summary["degraded"]), ({"state": "available"}, False))


class RealGitTests(unittest.TestCase):
    def test_remote_refresh_preserves_dirty_source_and_fetch_head(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            remote, source = root / "remote.git", root / "source"

            def git(path, *args):
                return CYCLE.command(["git", "-C", str(path), *args])

            CYCLE.command(["git", "init", "--bare", str(remote)])
            CYCLE.command(["git", "clone", str(remote), str(source)])
            git(source, "config", "user.email", "fixture@example.invalid")
            git(source, "config", "user.name", "Fixture")
            (source / "file").write_text("committed\n")
            git(source, "add", "file")
            git(source, "commit", "-m", "fixture")
            git(source, "branch", "-M", "main")
            git(source, "push", "origin", "main")
            git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
            (source / "file").write_text("uncommitted\n")
            (source / "untracked").write_text("preserve me\n")
            fetch_head = source / ".git" / "FETCH_HEAD"
            fetch_head.write_text("sentinel\n")
            hooks = root / "hooks"
            hooks.mkdir()
            marker = root / "hook-ran"
            (hooks / "post-checkout").write_text("#!/bin/sh\ntouch " + str(marker) + "\n")
            (hooks / "post-checkout").chmod(0o700)
            git(source, "config", "core.hooksPath", str(hooks))
            before = git(source, "status", "--porcelain=v1")
            head = git(source, "rev-parse", "HEAD")
            provider = CYCLE.Provider()
            with (
                patch.object(provider, "open_prs", return_value=[]),
                patch.object(provider, "open_issues", return_value=[]),
                patch.object(
                    provider,
                    "repository_identity",
                    return_value={"host": "github.com", "id": 1, "name": "fixture/source"},
                ),
            ):
                prepared = provider.prepare(
                    {"id": "fixture", "values": {"path": str(source), "remote": str(remote)}},
                    "fixture",
                    root / "isolated",
                )
                provider.create_worktree({"values": {"path": str(source)}}, prepared)
            self.assertFalse(marker.exists())
            self.assertEqual(prepared["head"], head)
            self.assertEqual(git(source, "rev-parse", "HEAD"), head)
            self.assertEqual(git(source, "status", "--porcelain=v1"), before)
            self.assertEqual((source / "file").read_text(), "uncommitted\n")
            self.assertEqual((source / "untracked").read_text(), "preserve me\n")
            self.assertEqual(fetch_head.read_text(), "sentinel\n")
            self.assertEqual((root / "isolated" / "file").read_text(), "committed\n")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--command-fixture":
        # One launcher command in this process, against the fixture provider with
        # one open PR; every invocation shares the state kept under the given directory.
        fixture = CycleTests()
        fixture.setUp(root=sys.argv[2])
        fixture.provider.add_pr()
        if "COMMAND_FIXTURE_PROBE" in os.environ:
            # A test's own stand-in probe, as a JSON argument list.
            fixture.graph_probe = json.loads(os.environ["COMMAND_FIXTURE_PROBE"])
        else:
            fixture.graph_probe = [
                sys.executable,
                "-c",
                'import sys\nopen(sys.argv[1], "a").write("probe\\n")\nprint(\'{"state": "available"}\')',
                str(fixture.root / "probes"),
            ]
        code, reply = fixture.command(*sys.argv[3:])
        print(json.dumps(reply))
        sys.exit(code)
    else:
        unittest.main()
