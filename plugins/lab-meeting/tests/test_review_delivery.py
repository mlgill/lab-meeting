# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Deterministic receipt handoffs; no live provider or operational effects."""

import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


DELIVERY = module("review_delivery", ROOT / "scripts/review-delivery.py")
CYCLE_TESTS = module("delivery_cycle_tests", ROOT / "tests/test_review_cycle.py")
ORIGIN = {"host": "github.com", "id": 101, "name": "example/source"}
TARGET = {"host": "github.com", "id": 102, "name": "example/consumer"}
HEAD, BASE, MERGE = "a" * 40, "b" * 40, "c" * 40


def fixture(root, run="one", *, completed=True, companion=False, previous=None):
    directory = root / run
    directory.mkdir()
    report = directory / "report.md"
    report.write_text("Independent review and source-linked test evidence")
    atom = {"path": "report.md", "sha256": hashlib.sha256(report.read_bytes()).hexdigest()}
    gate = {
        "head": HEAD,
        "base_head": BASE,
        "tests_passed": True,
        "dependencies_ready": True,
        "base_reassessed": True,
        "expected_head_guard": True,
        "report": atom,
    }
    pr = {
        "number": 1,
        "head": HEAD,
        "url": "https://github.com/example/source/pull/1",
        "issue_ids": ["finding"],
        "draft": False,
        "delivery_state": "merged",
        "merge_commit": MERGE,
        "merge_gate": gate,
        "final_review": {"head": HEAD, "approved": True, "report": atom},
    }
    requirements = [
        {
            "id": "source",
            "finding": "finding",
            "repository": "source",
            "role": "primary",
            "number": 1,
            "owner": "review-and-repair",
            "reason": "source repair",
            "origin_identity": ORIGIN,
            "repository_identity": ORIGIN,
        },
        {
            "id": "catalog",
            "finding": "finding",
            "repository": "consumer",
            "role": "companion",
            "number": 2 if companion else None,
            "owner": "review-and-repair",
            "reason": "pin approved source",
            "origin_identity": ORIGIN,
            "repository_identity": TARGET,
        },
    ]
    value = {
        "schema_version": 1,
        "delivery_contract_version": 1,
        "run_id": run,
        "started_at": run,
        "status": "completed" if completed else "incomplete",
        "selected_issues": [
            {
                "acceptance_criteria": [
                    {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                ],
                "id": "finding",
                "repository": "source",
                "summary": "canonical defect",
            }
        ],
        "delivery_requirements": requirements,
        "repositories": {"source": {"repository_identity": ORIGIN}, "consumer": {"repository_identity": TARGET}},
        "records": {"source": {"prs": [pr]}, "consumer": {"prs": []}},
    }
    if companion:
        other = copy.deepcopy(pr)
        other.update(number=2, url="https://github.com/example/consumer/pull/2", companion_issue_ids=["finding"])
        del other["issue_ids"]
        value["records"]["consumer"]["prs"] = [other]
    path = directory / "receipt.json"
    path.write_text(json.dumps(value))
    return path, value


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_missing_companion_and_multi_run_resume_preserve_requirement(self):
        first, _ = fixture(self.root)
        initial = DELIVERY.export([first])
        self.assertEqual(initial["findings"][0]["state"], "pending")
        self.assertIn("no recorded PR", next(d["reason"] for d in initial["deliveries"] if d["role"] == "companion"))
        second, _ = fixture(self.root, "two", companion=True)
        final = DELIVERY.export([first, second])
        self.assertEqual(final["findings"][0]["state"], "source-verified")
        self.assertEqual(DELIVERY.validate(final), final)
        self.assertEqual(DELIVERY.export([first, second]), final)
        # A later run cannot erase a required companion by omitting it.
        third, raw = fixture(self.root, "zzz", completed=False)
        raw["delivery_requirements"] = []
        third.write_text(json.dumps(raw))
        pending = DELIVERY.export([first, second, third])
        self.assertEqual(len(pending["deliveries"]), 2)
        self.assertEqual(pending["findings"][0]["state"], "pending")
        self.assertIn("interrupted", next(d["reason"] for d in pending["deliveries"] if d["role"] == "primary"))

    def test_externally_completed_release_leaves_backlog_only_with_unchanged_verified_evidence(self):
        for condition in ("verified", "unfinished", "changed", "unverified"):
            with self.subTest(condition=condition):
                case = CYCLE_TESTS.CycleTests("runTest")
                case.setUp()
                self.addCleanup(case.doCleanups)
                first, primary, source_merge = case.merge_fixture()
                declarations = [
                    {
                        "id": "source",
                        "finding": "one",
                        "repository": "a",
                        "role": "primary",
                        "number": 1,
                        "owner": "review-and-repair",
                        "reason": "source repair",
                    },
                    {
                        "id": "catalog",
                        "finding": "one",
                        "repository": "b",
                        "role": "companion",
                        "number": None,
                        "owner": "release",
                        "reason": "catalog delivered separately",
                    },
                ]
                first.handle({"op": "declare-deliveries", "deliveries": declarations})
                case.record_merge(first, primary)
                case.record(first, "b")
                case.reconcile_deferred(first)
                self.assertEqual(first.finish()["status"], "completed-with-deferrals")
                original = (first.run_dir / "receipt.json").read_bytes()
                companion_merge = {
                    **source_merge,
                    "number": 2,
                    "head": "c" * 40,
                    "base_repository": "owner/b",
                    "url": "https://github.com/owner/b/pull/2",
                    "merge_commit": "e" * 40,
                }
                case.provider.merged_pr = lambda remote, number: copy.deepcopy(
                    source_merge if number == 1 else companion_merge
                )
                second = case.start()
                case.select(second)
                report = second.run_dir / "release-completion.md"
                report.write_text(
                    "Release verified the original source and catalog delivery; target evidence inspected."
                )
                proofs = [
                    {
                        "id": item["id"],
                        "finding": "one",
                        "repository": item["repository"],
                        "number": 1 if item["role"] == "primary" else 2,
                        "expected_head": "b" * 40 if item["role"] == "primary" else "c" * 40,
                        "report": str(report),
                    }
                    for item in declarations
                ]
                if condition == "unverified":
                    case.provider.merged_pr = lambda remote, number: (_ for _ in ()).throw(
                        CYCLE_TESTS.CYCLE.CycleError("provider unavailable")
                    )
                second.handle(
                    {"op": "settle-deliveries", "deliveries": proofs[:1] if condition == "unfinished" else proofs}
                )
                if condition == "changed":
                    companion_merge["head"] = "f" * 40
                case.record(second, "a", pending_resolutions=[{"id": "one", "reason": "Prior finding accounted for"}])
                case.record(second, "b")
                result = second.handle({"op": "finish"})
                ledger = json.loads(second.ledger_path.read_text())["repositories"]
                verified = condition == "verified"
                self.assertEqual(result["status"], "completed" if verified else "completed-with-deferrals")
                self.assertEqual(bool(ledger["b"]["delivery_requirements"]), not verified)
                self.assertEqual(ledger["b"]["retry_required"], not verified)
                self.assertEqual((first.run_dir / "receipt.json").read_bytes(), original)
                self.assertIsNone(second.receipt["delivery_requirements"][1]["number"])
                paths = [first.run_dir / "receipt.json", second.run_dir / "receipt.json"]
                exported = DELIVERY.export(paths)
                self.assertEqual(exported["findings"][0]["state"], "source-verified" if verified else "pending")
                self.assertEqual(DELIVERY.validate(exported), exported)
                if verified:
                    self.assertTrue(all(item["state"] == "externally-completed" for item in exported["deliveries"]))
                    self.assertFalse(any("reviewed_head" in item["evidence"] for item in exported["deliveries"]))
                    third = case.start()
                    self.assertFalse(third.receipt["delivery_requirements"])
                    self.assertFalse(any(repo["selected"] for repo in third.receipt["repositories"].values()))
                    case.select(third)
                    third.finish()
                    paths.append(third.run_dir / "receipt.json")
                    self.assertEqual(DELIVERY.export(paths)["findings"][0]["state"], "source-verified")

    def test_repository_provider_rejects_archived_or_renamed_identity_with_reads_only(self):
        provider = CYCLE_TESTS.CYCLE.Provider()
        for value in (
            {"id": 101, "full_name": "example/source", "archived": True},
            {"id": 101, "full_name": "example/archive", "archived": False},
        ):
            with patch.object(CYCLE_TESTS.CYCLE, "command", return_value=json.dumps(value)):
                with self.assertRaisesRegex(CYCLE_TESTS.CYCLE.CycleError, "identity"):
                    provider.repository_identity("https://github.com/example/source.git")
        with patch.object(
            CYCLE_TESTS.CYCLE,
            "command",
            return_value=json.dumps({"id": 101, "full_name": "example/source", "archived": False}),
        ) as command:
            self.assertEqual(provider.repository_identity("https://github.com/example/source.git"), ORIGIN)
            self.assertEqual(
                command.call_args.args[0], ["gh", "api", "--hostname", "github.com", "repos/example/source"]
            )

    def test_real_launcher_missing_companion_then_continuation_then_settled_noop(self):
        case = CYCLE_TESTS.CycleTests("runTest")
        case.setUp()
        case.provider.identities = {"a": ORIGIN, "b": TARGET}
        self.addCleanup(case.doCleanups)
        identities = {"a": {**ORIGIN, "name": "owner/a"}, "b": {**TARGET, "name": "owner/b"}}
        case.resolved["values"]["max_filed_issues"] = 0
        for repo in case.resolved["repositories"]:
            repo["model_assignments"]["roles"]["investigator"] = {"model": "fixture", "reasoning_effort": "medium"}
        prepare = case.provider.prepare
        case.provider.prepare = lambda repo, run, path: {
            **prepare(repo, run, path),
            "repository_identity": identities[repo["id"]],
        }
        first, primary, source_merge = case.merge_fixture()
        declarations = [
            {
                "id": "primary",
                "finding": "one",
                "repository": "a",
                "role": "primary",
                "number": 1,
                "owner": "review-and-repair",
                "reason": "source repair",
            },
            {
                "id": "catalog",
                "finding": "one",
                "repository": "b",
                "role": "companion",
                "number": None,
                "owner": "review-and-repair",
                "reason": "catalog missing",
            },
        ]
        first.declare_deliveries({"deliveries": declarations})
        case.record_merge(first, primary)
        case.record(first, "b")
        case.reconcile_deferred(first)
        self.assertEqual(first.finish()["status"], "completed-with-deferrals")
        first_path = first.run_dir / "receipt.json"
        self.assertEqual(DELIVERY.export([first_path])["findings"][0]["state"], "pending")
        intake = case.start(mode="intake", repository="b")
        case.select(intake)
        case.record(intake, "b")
        self.assertEqual(intake.finish()["status"], "completed-with-deferrals")
        self.assertEqual(
            len(json.loads(intake.ledger_path.read_text())["repositories"]["b"]["delivery_requirements"]), 1
        )
        second = case.start()
        case.select(
            second,
            [
                {
                    "acceptance_criteria": [
                        {"id": "source", "description": "Resolve the synthetic source defect", "scope": "source"}
                    ],
                    "id": "one",
                    "repository": "a",
                    "summary": "resume catalog",
                }
            ],
        )
        second.declare_deliveries({"deliveries": [{**declarations[1], "number": 2}]})
        report = second.run_dir / "resume.md"
        report.write_text("Independent current head review and test evidence")
        historical = {
            **primary,
            "delivery_state": "merged-primary",
            "final_review": {**primary["final_review"], "report": str(report)},
        }
        companion = {
            **primary,
            "number": 2,
            "expected_head": "c" * 40,
            "companion_issue_ids": ["one"],
            "test_evidence": str(report),
            "final_review": {"head": "c" * 40, "approved": True, "report": str(report)},
        }
        del companion["issue_ids"]
        companion_merge = {
            **source_merge,
            "number": 2,
            "head": "c" * 40,
            "base_repository": "owner/b",
            "url": "https://github.com/owner/b/pull/2",
            "merge_commit": "e" * 40,
        }
        case.provider.merged_pr = lambda remote, number: copy.deepcopy(source_merge if number == 1 else companion_merge)
        case.record(
            second,
            "a",
            status="pr-open",
            issues=[{"id": "one", "status": "pr-open"}],
            prs=[historical],
            pending_resolutions=[{"id": "one", "reason": "source verified; companion completed"}],
        )
        case.record(second, "b", status="merged", prs=[companion])
        case.reconcile_deferred(second)
        self.assertEqual(second.finish()["status"], "completed")
        second_path = second.run_dir / "receipt.json"
        delivered = DELIVERY.export([first_path, second_path])
        self.assertEqual(delivered["findings"][0]["state"], "source-verified")
        source = next(item for item in delivered["deliveries"] if item["role"] == "primary")
        self.assertEqual(source["evidence"]["run_id"], first.run_id)
        third = case.start()
        self.assertFalse(third.receipt["delivery_requirements"])
        self.assertFalse(any(repo["selected"] for repo in third.receipt["repositories"].values()))
        case.select(third)
        self.assertEqual(third.finish()["status"], "completed")
        self.assertEqual(
            DELIVERY.export([first_path, second_path, third.run_dir / "receipt.json"])["findings"][0]["state"],
            "source-verified",
        )
        settled_intake = case.start(mode="intake", repository="b")
        self.assertFalse(settled_intake.receipt["delivery_requirements"])
        case.select(settled_intake)
        case.record(settled_intake, "b")
        self.assertEqual(settled_intake.finish()["status"], "completed")


if __name__ == "__main__":
    unittest.main()
