# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Black-box contract checks against isolated real Git checkouts."""

import copy
import importlib.util
import json
import platform
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling test modules load by bare name
import isolated_git  # noqa: E402,F401  (empty global Git configuration)
from test_review_cycle import CYCLE, FakeProvider  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review-run.py"
PERSONA = "structural-review"
REMOTE = "https://example.invalid/owner/repository.git"
SPEC = importlib.util.spec_from_file_location("review_run", SCRIPT)
REVIEW_RUN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REVIEW_RUN)


class ReviewRunTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "checkout with spaces"
        self.repo.mkdir()
        for args in (
            ["init"],
            ["config", "user.email", "test@example.invalid"],
            ["config", "user.name", "Test"],
            ["commit", "--allow-empty", "-m", "Fixture"],
            ["remote", "add", "origin", REMOTE],
        ):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)
        self.config = self.root / "central.toml"
        self.base = f'''schema_version = 1
machine = {json.dumps(platform.node())}
[repositories.example]
path = {json.dumps(str(self.repo))}
remote = {json.dumps(REMOTE)}
personas = ["{PERSONA}", "testing-integration-review"]
exclude = ["vendor/"]
[jobs.inspect]
repository = "example"
scope = "package integration"
delivery = "review"
'''
        self.config.write_text(self.base)

    def call(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root, text=True, capture_output=True)

    def resolve(self, *args):
        return self.call("resolve", "--config", str(self.config), "--job", "inspect", *args)

    def success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def failure(self, result, expected):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(expected, result.stderr)

    def test_weekly_personas_do_not_leak_into_other_jobs(self):
        self.config.write_text(
            self.base
            + """
[jobs.inspect.repository_personas]
example = ["structural-review", "lab-technician"]
[jobs.inspect.model_policy.roles.comprehension-reader]
model = "reader-model"
reasoning_effort = "low"
[jobs.pilot]
repository = "example"
scope = "unchanged pilot"
delivery = "review"
"""
        )
        weekly = self.success(self.resolve())
        self.assertEqual(weekly["values"]["personas"], ["structural-review", "lab-technician"])
        self.assertEqual(
            weekly["model_assignments"]["roles"]["comprehension-reader"]["values"],
            {"model": "reader-model", "reasoning_effort": "low"},
        )
        pilot = self.success(self.call("resolve", "--config", str(self.config), "--job", "pilot"))
        self.assertEqual(pilot["values"]["personas"], [PERSONA, "testing-integration-review"])
        self.assertNotIn("comprehension-reader", pilot["model_assignments"]["roles"])
        repo = self.success(
            self.call(
                "resolve",
                "--config",
                str(self.config),
                "--repo",
                "example",
                "--scope",
                "shared",
                "--delivery",
                "review",
            )
        )
        self.assertEqual(repo["values"]["personas"], pilot["values"]["personas"])

    def test_direct_review_without_config_or_budget(self):
        self.config.unlink()
        output = self.success(
            self.call(
                "resolve",
                "--path",
                str(self.repo),
                "--persona",
                PERSONA,
                "--scope",
                "all tracked source",
                "--delivery",
                "review",
            )
        )
        self.assertEqual(output["selection"]["config"], None)
        self.assertNotIn("max_issues", output["values"])
        self.assertIn("final_review", output["unspecified"])
        self.assertEqual(output["verification"]["checkout"], str(self.repo))

    def test_explicit_combined_run_and_transient_zero_budget(self):
        original = self.config.read_bytes()
        output = self.success(self.resolve("--delivery", "fix", "--max-issues", "0", "--max-prs", "0"))
        self.assertEqual(len(output["values"]["personas"]), 2)
        self.assertEqual(output["values"]["max_issues"], 0)
        self.assertEqual(output["values"]["max_prs"], 0)
        self.assertEqual(output["sources"]["max_issues"], "invocation:--max-issues")
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.success(self.resolve())["values"]["delivery"], "review")

    def test_fix_and_merge_require_explicit_contract(self):
        self.failure(self.resolve("--delivery", "commit"), "explicit max_issues")
        self.failure(self.resolve("--delivery", "merge", "--max-issues", "1"), "explicit final_review")
        self.failure(
            self.resolve("--delivery", "merge", "--max-issues", "1", "--no-final-review"), "explicit final_review"
        )
        output = self.success(self.resolve("--delivery", "merge", "--max-issues", "1", "--final-review"))
        self.assertTrue(output["values"]["final_review"])
        self.assertNotIn("max_prs", output["values"])

    def test_misspelled_keys_and_missing_machine_or_remote_binding_fail_validation(self):
        # A misspelled key must fail, not be dropped: a dropped cap or exclusion widens what the job may do.
        cases = [
            (self.base.replace('exclude = ["vendor/"]', 'excluded = ["vendor/"]'), "unknown keys"),
            (self.base + "max_issue = 1\n", "unknown keys"),
            (self.base + "max_prs = -1\n", "nonnegative integer"),
            (self.base.replace('repository = "example"', 'repository = "missing"'), "unknown repository"),
            (self.base.replace(f"machine = {json.dumps(platform.node())}\n", ""), "machine binding"),
            (self.base.replace(f"remote = {json.dumps(REMOTE)}\n", ""), "repository remote"),
        ]
        for source, message in cases:
            with self.subTest(message=message, source=source):
                self.config.write_text(source)
                self.failure(self.call("validate", "--config", str(self.config)), message)

    def test_wrong_machine_remote_and_nested_checkout_fail(self):
        self.config.write_text(self.base.replace(json.dumps(platform.node()), '"different-machine"'))
        self.failure(self.resolve(), "does not match this host")
        self.config.write_text(self.base.replace(REMOTE, "https://example.invalid/other.git"))
        self.failure(self.resolve(), "configured URL")
        nested = self.repo / "nested"
        nested.mkdir()
        self.config.write_text(self.base.replace(str(self.repo), str(nested)))
        self.failure(self.resolve(), "checkout root")

    def cycle_config(self):
        second = self.root / "second checkout"
        subprocess.run(["git", "clone", str(self.repo), str(second)], check=True, capture_output=True)
        subprocess.run(
            ["git", "-C", str(second), "remote", "set-url", "origin", REMOTE + "-second"],
            check=True,
            capture_output=True,
        )
        source = self.base.replace(
            "schema_version = 1", f"schema_version = 1\nstate_dir = {json.dumps(str(self.root / 'state'))}"
        )
        source = source.replace(
            "[jobs.inspect]",
            f"""[repositories.second]
path = {json.dumps(str(second))}
remote = {json.dumps(REMOTE + "-second")}
personas = ["research-code-review"]
[jobs.inspect]""",
        )
        source = source.replace('repository = "example"', 'repositories = ["example", "second"]')
        source = source.replace(
            'delivery = "review"',
            '''delivery = "pr"
max_issues = 5
selection = "changed-or-pending"
refresh = "remote-default"''',
        )
        self.config.write_text(source)
        return source, second

    def registered_job(self):
        source, _ = self.cycle_config()
        self.config.write_text(
            'model_registry = "scheduled-models.json"\n'
            + source
            + """
[jobs.inspect.schedule]
enabled = true
[model_policy.roles]
reviewer = {profile = "normal"}
implementer = {profile = "normal"}
investigator = {profile = "normal"}
organizer = {profile = "normal"}
[repositories.example.model_policy.roles]
implementer = {profile = "deep"}
[jobs.inspect.model_policy.roles]
comprehension-reader = {profile = "normal"}
[jobs.inspect.model_policy.personas]
structural-review = {profile = "normal"}
[jobs.inspect.repository_model_profiles.example]
structural-review = "deep"
"""
        )
        hosts = ("codex", "claude", "antigravity")
        levels = {"normal": "medium", "deep": "high"}
        registry = {
            "version": 1,
            "shared_host": "codex",
            "catalog": {host: {f"{host}-model": list(levels.values())} for host in hosts},
            "choices": {
                f"{host}-{name}": {"provider": host, "model": f"{host}-model", "reasoning_effort": effort}
                for host in hosts
                for name, effort in levels.items()
            },
            "profiles": {name: {host: f"{host}-{name}" for host in hosts} for name in levels},
            "jobs": {"private-scheduler-id": {}},
        }
        registry["profiles"]["unrelated"] = {"codex": "codex-normal"}
        path = self.root / "scheduled-models.json"
        path.write_text(json.dumps(registry))
        return path, registry

    def test_scheduled_review_uses_its_own_provider_and_keeps_that_choice_across_resume(self):
        path, registry = self.registered_job()
        baseline = REVIEW_RUN.resolve_cycle(self.config, "inspect")["repositories"]
        for host in ("codex", "claude", "antigravity"):
            result = self.success(self.resolve("--host-application", host))
            for repo, shared in zip(result["repositories"], baseline, strict=True):
                self.assertEqual(repo["model_assignments_shared"], shared["model_assignments"])
                for group, assignments in repo["model_assignments"].items():
                    for name, assignment in assignments.items():
                        deep = repo["id"] == "example" and name in ("implementer", PERSONA)
                        self.assertEqual(assignment["provider"], host)
                        self.assertEqual(
                            assignment["values"],
                            {"model": f"{host}-model", "reasoning_effort": "high" if deep else "medium"},
                            (host, group, name),
                        )
        provider = FakeProvider()
        provider.identities = dict(zip(("example", "second"), provider.identities.values(), strict=True))
        options = {"provider": provider, "graph_probe": [sys.executable, "-c", 'print(\'{"state":"available"}\')']}
        with self.assertRaises(CYCLE.CycleError):
            CYCLE.Cycle(self.config, "inspect", "scheduled", **options)
        cycle = CYCLE.Cycle(
            self.config, "inspect", "scheduled", host_application=CYCLE.host_identity("claude", {}), **options
        )
        try:
            first = cycle.summary()
            self.assertEqual(first["repositories"][0]["preparation"], "ready")
            self.assertNotIn("private-scheduler-id", json.dumps(cycle.receipt))
        finally:
            cycle.detach()
        registry["profiles"]["deep"]["claude"] = "claude-normal"
        path.write_text(json.dumps(registry))
        fresh = REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="claude")
        self.assertEqual(
            fresh["repositories"][0]["model_assignments"]["personas"][PERSONA]["values"]["reasoning_effort"], "medium"
        )
        self.assertNotEqual(fresh["model_registry"]["sha256"], first["model_registry"]["sha256"])
        resumed = CYCLE.Cycle.load(self.config, "inspect", cycle.run_id, provider=provider)
        try:
            packet = resumed.summary()
            self.assertEqual(packet["model_registry"], first["model_registry"])
            self.assertEqual(
                packet["repositories"][0]["model_assignments"]["personas"][PERSONA]["values"],
                {"model": "claude-model", "reasoning_effort": "high"},
            )
        finally:
            resumed.detach()
        # A changed private dispatch packet must fail before a different provider can receive a review.
        receipt_path = Path(first["receipt_path"])
        damaged = json.loads(receipt_path.read_text())
        damaged["repositories"]["example"]["configuration"]["model_assignments"]["personas"][PERSONA]["provider"] = (
            "codex"
        )
        receipt_path.write_text(json.dumps(damaged))
        with self.assertRaises(CYCLE.CycleError):
            CYCLE.Cycle.load(self.config, "inspect", cycle.run_id, provider=provider)

    def test_invalid_routes_and_overrides_cannot_send_review_to_another_provider(self):
        path, registry = self.registered_job()
        bad = copy.deepcopy(registry)
        del bad["profiles"]["deep"]["claude"]
        foreign = copy.deepcopy(registry)
        foreign["profiles"]["deep"]["claude"] = "codex-normal"
        unknown = copy.deepcopy(registry)
        unknown["choices"]["claude-deep"]["model"] = "unapproved"
        for invalid in (bad, foreign, unknown):
            path.write_text(json.dumps(invalid))
            with self.assertRaises(REVIEW_RUN.ConfigError):
                REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="claude")
        path.write_text(json.dumps(registry))
        with self.assertRaises(REVIEW_RUN.ConfigError):
            REVIEW_RUN.resolve_cycle(
                self.config,
                "inspect",
                model_policy={"roles": {"reviewer": {"model": "codex-model"}}},
                host_application="claude",
            )
        source = self.config.read_text()
        for malformed in (
            '[jobs.inspect.model_policy.hosts.claude.roles.reviewer]\nprofile = "deep"',
            '[repositories.example.model_policy.roles.reviewer]\nmodel = "codex-model"',
        ):
            self.config.write_text(source + malformed)
            with self.assertRaises(REVIEW_RUN.ConfigError):
                REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="claude")

    def test_model_hierarchy_and_task_overrides(self):
        source, _ = self.cycle_config()
        source += """
[model_policy.roles.reviewer]
model = "review-model"
reasoning_effort = "medium"
[model_policy.roles.implementer]
model = "implementation-model"
reasoning_effort = "medium"
[model_policy.roles.investigator]
model = "investigator-model"
reasoning_effort = "medium"
[repositories.example.model_policy.roles.reviewer]
model = "repo-model"
[repositories.example.model_policy.personas.structural-review]
reasoning_effort = "high"
[jobs.inspect.model_policy.roles.organizer]
model = "organizer-model"
reasoning_effort = "medium"
"""
        self.config.write_text(source)
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        first, second = [repo["model_assignments"] for repo in output["repositories"]]
        assignment = first["personas"][PERSONA]
        self.assertEqual(assignment["values"], {"model": "repo-model", "reasoning_effort": "high"})
        self.assertTrue(
            assignment["sources"]["model"].endswith("repositories.example.model_policy.roles.reviewer.model")
        )
        self.assertTrue(
            assignment["sources"]["reasoning_effort"].endswith("personas.structural-review.reasoning_effort")
        )
        self.assertEqual(second["personas"]["research-code-review"]["values"]["model"], "review-model")
        self.assertEqual(first["roles"]["implementer"]["values"]["model"], "implementation-model")
        self.assertEqual(
            first["roles"]["investigator"]["values"], {"model": "investigator-model", "reasoning_effort": "medium"}
        )
        override = {"roles": {"reviewer": {"reasoning_effort": "low"}}, "personas": {PERSONA: {"model": "task-model"}}}
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect", model_policy=override)
        assignment = output["repositories"][0]["model_assignments"]["personas"][PERSONA]
        self.assertEqual(assignment["values"], {"model": "task-model", "reasoning_effort": "low"})
        self.assertEqual(
            assignment["sources"]["reasoning_effort"], "invocation:model_policy.roles.reviewer.reasoning_effort"
        )
        cli = self.success(self.resolve("--model-policy", json.dumps(override), "--persona", PERSONA))
        self.assertEqual(cli["repositories"][0]["model_assignments"]["personas"][PERSONA], assignment)
        self.assertEqual(list(cli["repositories"][1]["model_assignments"]["personas"]), [PERSONA])

    def test_filing_ceiling_is_separate_and_optional(self):
        self.config.write_text(self.base + "max_issues = 0\nmax_filed_issues = 3\n")
        output = self.success(self.resolve())
        self.assertEqual(output["values"]["max_issues"], 0)
        self.assertEqual(output["values"]["max_filed_issues"], 3)
        output = self.success(self.resolve("--max-filed-issues", "1"))
        self.assertEqual(output["values"]["max_filed_issues"], 1)
        self.failure(self.resolve("--max-filed-issues", "-1"), "nonnegative integer")
        source, _ = self.cycle_config()
        self.config.write_text(source + "max_filed_issues = 2\n")
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(output["values"]["max_filed_issues"], 2)
        self.assertNotIn("max_filed_issues", output["repositories"][0]["values"])

    def test_both_review_hosts_require_complete_related_groups_for_extra_slots(self):
        source, _ = self.cycle_config()
        policy = (
            source
            + """max_filed_issues = 5
[jobs.inspect.architecture]
max_filed_issues = 4
max_issues = 4
[jobs.inspect.architecture.groups.delivery]
repositories = ["example", "second"]
focus = "delivery and replay"
complexity = 4
"""
        )
        self.config.write_text(policy + self.HOSTED + self.HOST_OVERRIDES)
        for host in ("codex", "claude"):
            result = REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application=host)
            self.assertEqual(
                result["values"]["architecture"]["groups"]["delivery"]["repositories"], ["example", "second"]
            )
        self.config.write_text(policy.replace('["example", "second"]\nfocus', '["example"]\nfocus'))
        with self.assertRaises(REVIEW_RUN.ConfigError):
            REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="claude")

    def test_cycle_global_budget_and_repository_personas(self):
        self.cycle_config()
        original = self.config.read_bytes()
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(output["values"]["max_issues"], 5)
        self.assertEqual(output["values"]["delivery"], "pr")
        self.assertNotIn("max_prs", output["values"])
        self.assertIn("max_prs", output["unspecified"])
        self.assertEqual([repo["id"] for repo in output["repositories"]], ["example", "second"])
        self.assertEqual(output["repositories"][1]["values"]["personas"], ["research-code-review"])
        for repo in output["repositories"]:
            self.assertNotIn("max_issues", repo["values"])
            self.assertNotIn("delivery", repo["values"])
            self.assertEqual(repo["verification"]["push_origin"], repo["values"]["remote"])
        self.assertEqual(self.success(self.resolve()), output)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse((self.root / "state").exists())

    def test_cycle_verifies_all_machine_fetch_and_push_identities(self):
        source, second = self.cycle_config()
        for value, message in [
            (source.replace(json.dumps(platform.node()), '"wrong-machine"'), "does not match this host"),
            (source.replace(REMOTE + "-second", REMOTE + "-wrong"), "configured URL"),
        ]:
            self.config.write_text(value)
            with self.assertRaisesRegex(REVIEW_RUN.ConfigError, message):
                REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.config.write_text(source)
        subprocess.run(
            ["git", "-C", str(second), "remote", "set-url", "--push", "origin", REMOTE + "-wrong"],
            check=True,
            capture_output=True,
        )
        with self.assertRaisesRegex(REVIEW_RUN.ConfigError, "push URL"):
            REVIEW_RUN.resolve_cycle(self.config, "inspect")

    OUTCOME = "operational-outcome-review"

    def outcome_config(self, sources=None, personas=True):
        """The lifecycle fixture with the outcome persona and its sources on the first repository."""
        if not hasattr(self, "lifecycle_source"):
            self.lifecycle_source, _ = self.cycle_config()
        source = self.lifecycle_source
        if personas:
            source = source.replace(
                f'personas = ["{PERSONA}", "testing-integration-review"]', f'personas = ["{PERSONA}", "{self.OUTCOME}"]'
            )
        declared = (
            sources
            if sources is not None
            else f"""
[repositories.example.outcome_sources]
window_days = 14
[[repositories.example.outcome_sources.paths]]
id = "run-history"
path = {json.dumps(str(self.root / "history.json"))}
[[repositories.example.outcome_sources.paths]]
id = "run-reports"
path = {json.dumps(str(self.root / "runs" / "*" / "report.md"))}
[[repositories.example.outcome_sources.commands]]
id = "health-audit"
argv = ["tool", "audit", "--json", "--json"]
read_only = true
"""
        )
        source = source.replace("[repositories.second]", declared + "[repositories.second]")
        self.config.write_text(source)
        return source

    def test_outcome_sources_resolve_without_reading_or_running_them(self):
        self.outcome_config()
        self.success(self.call("validate", "--config", str(self.config)))
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        first, second = output["repositories"]
        sources = first["values"]["outcome_sources"]
        self.assertEqual(sources["window_days"], 14)
        self.assertEqual([item["id"] for item in sources["paths"]], ["run-history", "run-reports"])
        self.assertEqual(
            sources["commands"],
            [{"id": "health-audit", "argv": ["tool", "audit", "--json", "--json"], "read_only": True}],
        )
        self.assertTrue(first["sources"]["outcome_sources"].endswith("repositories.example.outcome_sources"))
        self.assertNotIn("outcome_sources", second["values"])
        # Declared sources need not exist, and no default priorities path is supplied.
        self.assertFalse((self.root / "history.json").exists())
        self.assertNotIn("priorities", output["values"])
        self.assertIn("priorities", output["unspecified"])

    def test_outcome_command_is_rejected_unless_declared_read_only(self):
        head = "[repositories.example.outcome_sources]\nwindow_days = 7\n"
        command = '[[repositories.example.outcome_sources.commands]]\nid = "audit"\nargv = ["tool"]\n'
        cases = [
            (head + command, "missing keys: ['read_only']"),
            (head + command + "read_only = false\n", "read_only: expected explicit true"),
        ]
        for sources, message in cases:
            with self.subTest(message=message, sources=sources):
                self.outcome_config(sources)
                self.failure(self.call("validate", "--config", str(self.config)), message)

    def test_priorities_path_is_explicit_and_job_replaces_root(self):
        source = self.outcome_config()
        root_document, job_document = self.root / "priorities.md", self.root / "job-priorities.md"
        rooted = source.replace(
            "schema_version = 1", f"schema_version = 1\npriorities = {json.dumps(str(root_document))}"
        )
        self.config.write_text(rooted)
        with self.assertRaisesRegex(REVIEW_RUN.ConfigError, "priorities: expected existing nonempty file"):
            REVIEW_RUN.resolve_cycle(self.config, "inspect")
        root_document.write_text("")
        with self.assertRaisesRegex(REVIEW_RUN.ConfigError, "priorities: expected existing nonempty file"):
            REVIEW_RUN.resolve_cycle(self.config, "inspect")
        root_document.write_text("Levels\n")
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(output["values"]["priorities"], str(root_document))
        self.assertTrue(output["sources"]["priorities"].endswith(":priorities"))
        self.assertNotIn("priorities", output["unspecified"])
        job_document.write_text("Job levels\n")
        self.config.write_text(rooted + f"priorities = {json.dumps(str(job_document))}\n")
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(output["values"]["priorities"], str(job_document))
        self.assertTrue(output["sources"]["priorities"].endswith("jobs.inspect.priorities"))
        for bad, message in (('priorities = "relative.md"', "absolute path"), ("priorities = 3", "nonempty string")):
            self.config.write_text(source.replace("schema_version = 1", "schema_version = 1\n" + bad))
            self.failure(self.call("validate", "--config", str(self.config)), message)

    HOSTED = """
[model_policy.roles.reviewer]
model = "codex-review"
reasoning_effort = "medium"
[model_policy.roles.implementer]
model = "codex-build"
reasoning_effort = "medium"
[repositories.example.model_policy.personas.structural-review]
reasoning_effort = "high"
"""
    HOST_OVERRIDES = """
[model_policy.hosts.claude.roles.reviewer]
model = "claude-review"
[repositories.example.model_policy.hosts.claude.personas.structural-review]
reasoning_effort = "low"
[jobs.inspect.model_policy.hosts.claude.roles.implementer]
model = "claude-build"
"""

    ANTIGRAVITY_OVERRIDES = """
[model_policy.hosts.antigravity.roles.reviewer]
model = "antigravity-review"
[repositories.example.model_policy.hosts.antigravity.personas.structural-review]
reasoning_effort = "high"
[jobs.inspect.model_policy.hosts.antigravity.roles.implementer]
model = "antigravity-build"
"""

    def test_host_application_overrides_leave_existing_resolution_unchanged(self):
        source, _ = self.cycle_config()
        self.config.write_text(source + self.HOSTED)
        before = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.config.write_text(source + self.HOSTED + self.HOST_OVERRIDES + self.ANTIGRAVITY_OVERRIDES)
        plain = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        # Without a stated host application every hosts table is ignored.
        self.assertNotIn("host_application", plain)
        for old, new in zip(before["repositories"], plain["repositories"]):
            self.assertEqual(old["model_assignments"], new["model_assignments"])
            self.assertNotIn("model_assignments_shared", new)
        # A host application without overrides resolves the same assignments.
        codex = REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="codex")
        self.assertEqual(codex["host_application"], "codex")
        for old, new in zip(before["repositories"], codex["repositories"]):
            self.assertEqual(old["model_assignments"], new["model_assignments"])
            self.assertEqual(old["model_assignments"], new["model_assignments_shared"])
        claude = REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="claude")
        first, second = [repo["model_assignments"] for repo in claude["repositories"]]
        self.assertEqual(first["personas"][PERSONA]["values"], {"model": "claude-review", "reasoning_effort": "low"})
        self.assertTrue(
            first["personas"][PERSONA]["sources"]["model"].endswith("model_policy.hosts.claude.roles.reviewer.model")
        )
        self.assertTrue(
            first["personas"][PERSONA]["sources"]["reasoning_effort"].endswith(
                "repositories.example.model_policy.hosts.claude.personas.structural-review.reasoning_effort"
            )
        )
        self.assertEqual(
            first["personas"]["testing-integration-review"]["values"],
            {"model": "claude-review", "reasoning_effort": "medium"},
        )
        self.assertEqual(second["personas"]["research-code-review"]["values"]["model"], "claude-review")
        self.assertEqual(
            first["roles"]["implementer"]["values"], {"model": "claude-build", "reasoning_effort": "medium"}
        )
        for old, new in zip(before["repositories"], claude["repositories"]):
            self.assertEqual(old["model_assignments"], new["model_assignments_shared"])
        self.assertEqual(self.success(self.resolve("--host-application", "claude")), claude)
        antigravity = REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="antigravity")
        self.assertEqual(antigravity["host_application"], "antigravity")
        first, second = [repo["model_assignments"] for repo in antigravity["repositories"]]
        self.assertEqual(
            first["personas"][PERSONA]["values"], {"model": "antigravity-review", "reasoning_effort": "high"}
        )
        self.assertTrue(
            first["personas"][PERSONA]["sources"]["model"].endswith(
                "model_policy.hosts.antigravity.roles.reviewer.model"
            )
        )
        self.assertTrue(
            first["personas"][PERSONA]["sources"]["reasoning_effort"].endswith(
                "repositories.example.model_policy.hosts.antigravity.personas.structural-review.reasoning_effort"
            )
        )
        self.assertEqual(
            first["personas"]["testing-integration-review"]["values"],
            {"model": "antigravity-review", "reasoning_effort": "medium"},
        )
        self.assertEqual(second["personas"]["research-code-review"]["values"]["model"], "antigravity-review")
        self.assertEqual(
            first["roles"]["implementer"]["values"], {"model": "antigravity-build", "reasoning_effort": "medium"}
        )
        for old, new in zip(before["repositories"], antigravity["repositories"]):
            self.assertEqual(old["model_assignments"], new["model_assignments_shared"])
        self.assertEqual(self.success(self.resolve("--host-application", "antigravity")), antigravity)
        self.failure(self.resolve("--host-application", "other"), "expected one of ['antigravity', 'claude', 'codex']")


if __name__ == "__main__":
    unittest.main()
