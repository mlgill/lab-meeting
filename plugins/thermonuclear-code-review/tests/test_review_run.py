# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Black-box contract checks against isolated real Git checkouts."""

import json
import importlib.util
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review-run.py"
PERSONA = "thermonuclear-code-review"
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
        for args in (["init"], ["config", "user.email", "test@example.invalid"],
                     ["config", "user.name", "Test"], ["commit", "--allow-empty", "-m", "Fixture"],
                     ["remote", "add", "origin", REMOTE]):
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
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root,
                              text=True, capture_output=True)

    def resolve(self, *args):
        return self.call("resolve", "--config", str(self.config), "--job", "inspect", *args)

    def success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def failure(self, result, expected):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(expected, result.stderr)

    def test_direct_review_without_config_or_budget(self):
        self.config.unlink()
        output = self.success(self.call("resolve", "--path", str(self.repo), "--persona", PERSONA,
                                       "--scope", "all tracked source", "--delivery", "review"))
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

    def test_single_persona_override_replaces_list(self):
        output = self.success(self.resolve("--persona", "scientific-validity-review"))
        self.assertEqual(output["values"]["personas"], ["scientific-validity-review"])

    def test_fix_and_merge_require_explicit_contract(self):
        self.failure(self.resolve("--delivery", "commit"), "explicit max_issues")
        self.failure(self.resolve("--delivery", "merge", "--max-issues", "1"), "explicit final_review")
        self.failure(self.resolve("--delivery", "merge", "--max-issues", "1", "--no-final-review"), "explicit final_review")
        output = self.success(self.resolve("--delivery", "merge", "--max-issues", "1", "--final-review"))
        self.assertTrue(output["values"]["final_review"])
        self.assertNotIn("max_prs", output["values"])

    def test_config_schema_errors(self):
        cases = [
            (self.base.replace("schema_version = 1", "schema_version = true"), "schema_version"),
            (self.base.replace("schema_version = 1", "schema_version = 1\nextra = 2"), "unknown keys"),
            (self.base.replace('exclude = ["vendor/"]', 'excluded = ["vendor/"]'), "unknown keys"),
            (self.base + "max_issues = true\n", "nonnegative integer"),
            (self.base + "max_prs = -1\n", "nonnegative integer"),
            (self.base + 'final_review = "false"\n', "expected boolean"),
            (self.base.replace(PERSONA, "unknown-persona"), "unknown personas"),
            (self.base.replace('repository = "example"', 'repository = "missing"'), "unknown repository"),
            (self.base.replace(f'machine = {json.dumps(platform.node())}\n', ''), "machine binding"),
            (self.base.replace(f'remote = {json.dumps(REMOTE)}\n', ''), "repository remote"),
            (self.base + '[jobs.inspect.schedule]\nenabled = false\nextra = 1\n', "unknown keys"),
            (self.base + '[jobs.inspect.schedule]\nenabled = "true"\n', "expected boolean"),
            (self.base + '[jobs.inspect.schedule]\nenabled = false\ntimezone = "Made/Up"\n', "unknown timezone"),
        ]
        for source, message in cases:
            with self.subTest(message=message, source=source):
                self.config.write_text(source)
                self.failure(self.call("validate", "--config", str(self.config)), message)

    def test_static_validation_does_not_claim_live_verification(self):
        self.config.write_text(self.base.replace(str(self.repo), str(self.root / "missing")))
        output = self.success(self.call("validate", "--config", str(self.config)))
        self.assertFalse(output["checkout_verified"])
        self.failure(self.resolve(), "existing absolute checkout")

    def test_wrong_machine_remote_and_nested_checkout_fail(self):
        self.config.write_text(self.base.replace(json.dumps(platform.node()), '"different-machine"'))
        self.failure(self.resolve(), "does not match this host")
        self.config.write_text(self.base.replace(REMOTE, "https://example.invalid/other.git"))
        self.failure(self.resolve(), "configured URL")
        nested = self.repo / "nested"
        nested.mkdir()
        self.config.write_text(self.base.replace(str(self.repo), str(nested)))
        self.failure(self.resolve(), "checkout root")

    def test_disabled_schedule_is_only_preview_metadata(self):
        self.config.write_text(self.base + '[jobs.inspect.schedule]\nenabled = false\ncadence = "weekly, undecided day"\ntimezone = "America/New_York"\n')
        output = self.success(self.resolve())
        self.assertFalse(output["values"]["schedule"]["enabled"])
        self.assertEqual(output["execution"], "preview_only")
        self.assertEqual(subprocess.check_output(["git", "-C", str(self.repo), "status", "--porcelain"], text=True), "")

    def test_missing_explicit_selection_and_overrides_fail(self):
        self.failure(self.call("resolve", "--config", str(self.config)), "exactly one")
        self.failure(self.call("resolve", "--config", str(self.config), "--repo", "example"), "missing scope")
        self.failure(self.call("resolve", "--path", str(self.repo), "--scope", "all", "--delivery", "review"), "select at least one")
        self.failure(self.resolve("--machine", platform.node()), "cannot override")
        self.failure(self.resolve("--max-issues", "-1"), "nonnegative integer")
        self.failure(self.resolve("--persona", PERSONA, "--persona", PERSONA), "duplicate values")

    def cycle_config(self):
        second = self.root / "second checkout"
        subprocess.run(["git", "clone", str(self.repo), str(second)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(second), "remote", "set-url", "origin", REMOTE + "-second"],
                       check=True, capture_output=True)
        source = self.base.replace("schema_version = 1", f'schema_version = 1\nstate_dir = {json.dumps(str(self.root / "state"))}')
        source = source.replace('[jobs.inspect]', f'''[repositories.second]
path = {json.dumps(str(second))}
remote = {json.dumps(REMOTE + "-second")}
personas = ["research-code-review"]
[jobs.inspect]''')
        source = source.replace('repository = "example"', 'repositories = ["example", "second"]')
        source = source.replace('delivery = "review"', '''delivery = "pr"
max_issues = 5
selection = "changed-or-pending"
refresh = "remote-default"''')
        self.config.write_text(source)
        return source, second

    def test_model_hierarchy_and_task_overrides(self):
        source, _ = self.cycle_config()
        source += '''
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
[repositories.example.model_policy.personas.thermonuclear-code-review]
reasoning_effort = "high"
[jobs.inspect.model_policy.roles.organizer]
model = "organizer-model"
reasoning_effort = "medium"
'''
        self.config.write_text(source)
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        first, second = [repo["model_assignments"] for repo in output["repositories"]]
        assignment = first["personas"][PERSONA]
        self.assertEqual(assignment["values"], {"model": "repo-model", "reasoning_effort": "high"})
        self.assertTrue(assignment["sources"]["model"].endswith("repositories.example.model_policy.roles.reviewer.model"))
        self.assertTrue(assignment["sources"]["reasoning_effort"].endswith("personas.thermonuclear-code-review.reasoning_effort"))
        self.assertEqual(second["personas"]["research-code-review"]["values"]["model"], "review-model")
        self.assertEqual(first["roles"]["implementer"]["values"]["model"], "implementation-model")
        self.assertEqual(first["roles"]["investigator"]["values"], {"model": "investigator-model", "reasoning_effort": "medium"})
        override = {"roles": {"reviewer": {"reasoning_effort": "low"}},
                    "personas": {PERSONA: {"model": "task-model"}}}
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect", model_policy=override)
        assignment = output["repositories"][0]["model_assignments"]["personas"][PERSONA]
        self.assertEqual(assignment["values"], {"model": "task-model", "reasoning_effort": "low"})
        self.assertEqual(assignment["sources"]["reasoning_effort"], "invocation:model_policy.roles.reviewer.reasoning_effort")
        cli = self.success(self.resolve("--model-policy", json.dumps(override), "--persona", PERSONA))
        self.assertEqual(cli["repositories"][0]["model_assignments"]["personas"][PERSONA], assignment)
        self.assertEqual(list(cli["repositories"][1]["model_assignments"]["personas"]), [PERSONA])

    def test_multi_repo_persona_override_precedes_model_completeness(self):
        source, _ = self.cycle_config()
        source += '''
[repositories.example.model_policy.personas.thermonuclear-code-review]
model = "incomplete-deselected-model"
'''
        self.config.write_text(source)
        selected = "scientific-validity-review"
        policy = {"personas": {selected: {"model": "task-model", "reasoning_effort": "medium"}}}
        args = ("--persona", selected, "--model-policy", json.dumps(policy))
        multi = self.success(self.resolve(*args))
        for repo in multi["repositories"]:
            self.assertEqual(repo["values"]["personas"], [selected])
            self.assertEqual(repo["sources"]["personas"], "invocation:--persona")
            self.assertEqual(list(repo["model_assignments"]["personas"]), [selected])
            self.assertEqual(repo["model_assignments"]["personas"][selected]["values"], policy["personas"][selected])
        self.config.write_text(source.replace('repositories = ["example", "second"]', 'repository = "example"'))
        single = self.success(self.resolve(*args))
        self.assertEqual(single["model_assignments"], multi["repositories"][0]["model_assignments"])

    def test_explicit_json_null_policy_is_rejected(self):
        self.failure(self.resolve("--model-policy", "null"), "expected table")
        self.cycle_config()
        self.failure(self.resolve("--model-policy", "null"), "expected table")
        self.failure(self.call("resolve", "--path", str(self.repo), "--persona", PERSONA,
            "--scope", "all", "--delivery", "review", "--model-policy", "null"), "expected table")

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

    def test_models_optional_and_single_or_direct_overrides(self):
        output = self.success(self.resolve())
        self.assertEqual(output["model_assignments"], {"roles": {}, "personas": {}})
        policy = {"roles": {"reviewer": {"model": "task-model", "reasoning_effort": "high"}}}
        output = self.success(self.resolve("--model-policy", json.dumps(policy)))
        self.assertEqual(output["model_assignments"]["personas"][PERSONA]["values"], policy["roles"]["reviewer"])
        output = self.success(self.call("resolve", "--path", str(self.repo), "--persona", PERSONA,
            "--scope", "all", "--delivery", "review", "--model-policy", json.dumps(policy)))
        self.assertEqual(output["model_assignments"]["roles"]["reviewer"]["values"], policy["roles"]["reviewer"])

    def test_model_policy_rejects_invalid_or_incomplete_assignments(self):
        for policy, error in [({}, "nonempty policy"), ({"roles": {}}, "nonempty assignments"),
                ({"roles": {"unknown": {"model": "x"}}}, "unknown keys"),
                ({"roles": {"reviewer": {}}}, "expected model"),
                ({"roles": {"reviewer": {"model": "bad model"}}}, "model identifier"),
                ({"roles": {"reviewer": {"reasoning_effort": "mystery"}}}, "reasoning string"),
                ({"roles": {"reviewer": {"model": "x"}}}, "after inheritance"),
                ({"personas": {"unknown": {"model": "x"}}}, "unknown keys")]:
            with self.subTest(policy=policy):
                self.failure(self.resolve("--model-policy", json.dumps(policy)), error)
        self.failure(self.resolve("--model-policy", "not json"), "review-run:")
        self.config.write_text(self.base + '''
[model_policy.personas.thermonuclear-code-review]
model = "x"
reasoning_effort = "medium"
''')
        self.failure(self.call("validate", "--config", str(self.config)), "unknown keys")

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

    def test_cycle_shared_persona_and_global_cli_overrides(self):
        source, _ = self.cycle_config()
        self.config.write_text(source + 'personas = ["scientific-validity-review"]\nfinal_review = true\nmax_prs = 2\n')
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertTrue(output["values"]["final_review"])
        self.assertEqual(output["values"]["max_prs"], 2)
        for repo in output["repositories"]:
            self.assertEqual(repo["values"]["personas"], ["scientific-validity-review"])
            self.assertTrue(repo["sources"]["personas"].endswith("jobs.inspect.personas"))
            self.assertNotIn("final_review", repo["values"])
            self.assertNotIn("max_prs", repo["values"])
        output = self.success(self.resolve("--max-issues", "0", "--max-prs", "0", "--persona", PERSONA))
        self.assertEqual(output["values"]["max_issues"], 0)
        self.assertEqual(output["values"]["max_prs"], 0)
        for repo in output["repositories"]:
            self.assertEqual(repo["values"]["personas"], [PERSONA])
            self.assertNotIn("max_prs", repo["values"])
        self.failure(self.resolve("--remote", REMOTE), "cannot override")

    def test_cycle_schema_rejects_invalid_selection_and_policy(self):
        source, _ = self.cycle_config()
        cases = [
            (source + 'repository = "example"\n', "exactly one"),
            (source.replace('repositories = ["example", "second"]', ''), "exactly one"),
            (source.replace('["example", "second"]', '[]'), "at least one"),
            (source.replace('["example", "second"]', '["example", "example"]'), "duplicate values"),
            (source.replace('["example", "second"]', '["example", "missing"]'), "unknown repository"),
            (source.replace('selection = "changed-or-pending"', 'selection = "random"'), "expected all or"),
            (source.replace('refresh = "remote-default"', 'refresh = "local"'), "expected remote-default"),
            (source.replace('refresh = "remote-default"', 'refresh = "remote-default"\nunknown = 1'), "unknown keys"),
            (source.replace(f'state_dir = {json.dumps(str(self.root / "state"))}', 'state_dir = "relative"'), "absolute path"),
            (source.replace('max_issues = 5', ''), "explicit max_issues"),
            (source.replace(f'machine = {json.dumps(platform.node())}\n', ''), "machine binding"),
            (source.replace(f'remote = {json.dumps(REMOTE + "-second")}\n', ''), "repository remote"),
        ]
        for value, message in cases:
            with self.subTest(message=message, source=value):
                self.config.write_text(value)
                self.failure(self.call("validate", "--config", str(self.config)), message)

    def test_cycle_requires_explicit_lifecycle_fields(self):
        for source, field in [(self.base, "state_dir"),
                              (self.base.replace("schema_version = 1", f'schema_version = 1\nstate_dir = {json.dumps(str(self.root / "state"))}'), "selection")]:
            self.config.write_text(source)
            with self.assertRaisesRegex(REVIEW_RUN.ConfigError, field):
                REVIEW_RUN.resolve_cycle(self.config, "inspect")
        source, _ = self.cycle_config()
        self.config.write_text(source.replace('refresh = "remote-default"', ''))
        with self.assertRaisesRegex(REVIEW_RUN.ConfigError, "refresh"):
            REVIEW_RUN.resolve_cycle(self.config, "inspect")

    def test_single_repository_job_supports_cycle_without_changing_legacy_preview(self):
        source = self.base.replace("schema_version = 1", f'schema_version = 1\nstate_dir = {json.dumps(str(self.root / "state"))}')
        self.config.write_text(source + 'selection = "all"\nrefresh = "remote-default"\n')
        cycle = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(cycle["selection"]["repositories"], ["example"])
        self.assertNotIn("max_issues", cycle["values"])
        legacy = self.success(self.resolve())
        self.assertEqual(legacy["selection"]["repository"], "example")
        self.assertNotIn("repositories", legacy)
        self.assertNotIn("push_origin", legacy["verification"])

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
        subprocess.run(["git", "-C", str(second), "remote", "set-url", "--push", "origin", REMOTE + "-wrong"],
                       check=True, capture_output=True)
        with self.assertRaisesRegex(REVIEW_RUN.ConfigError, "push URL"):
            REVIEW_RUN.resolve_cycle(self.config, "inspect")

    def test_enabled_schedule_metadata_does_not_register_or_run(self):
        source, _ = self.cycle_config()
        self.config.write_text(source + '[jobs.inspect.schedule]\nenabled = true\n')
        output = self.success(self.resolve())
        self.assertTrue(output["values"]["schedule"]["enabled"])
        self.assertEqual(output["execution"], "preview_only")
        self.assertFalse((self.root / "state").exists())

    OUTCOME = "operational-outcome-review"

    def outcome_config(self, sources=None, personas=True):
        """The lifecycle fixture with the outcome persona and its sources on the first repository."""
        if not hasattr(self, "lifecycle_source"):
            self.lifecycle_source, _ = self.cycle_config()
        source = self.lifecycle_source
        if personas:
            source = source.replace(f'personas = ["{PERSONA}", "testing-integration-review"]',
                                    f'personas = ["{PERSONA}", "{self.OUTCOME}"]')
        declared = sources if sources is not None else f"""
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
        self.assertEqual(sources["commands"], [{"id": "health-audit", "argv": ["tool", "audit", "--json", "--json"], "read_only": True}])
        self.assertTrue(first["sources"]["outcome_sources"].endswith("repositories.example.outcome_sources"))
        self.assertNotIn("outcome_sources", second["values"])
        # Declared sources need not exist, and no default priorities path is supplied.
        self.assertFalse((self.root / "history.json").exists())
        self.assertNotIn("priorities", output["values"])
        self.assertIn("priorities", output["unspecified"])

    def test_outcome_sources_reject_unknown_keys_and_malformed_entries(self):
        head = "[repositories.example.outcome_sources]\n"
        path = '[[repositories.example.outcome_sources.paths]]\nid = "history"\npath = "/state/history.json"\n'
        command = '[[repositories.example.outcome_sources.commands]]\nid = "audit"\nargv = ["tool"]\n'
        cases = [
            (head + path, "missing keys: ['window_days']"),
            (head + "window_days = 0\n" + path, "positive integer"),
            (head + "window_days = true\n" + path, "positive integer"),
            (head + "window_days = 7\n", "expected paths or commands"),
            (head + "window_days = 7\nwindow = 3\n" + path, "unknown keys: ['window']"),
            (head + "window_days = 7\npaths = []\n", "nonempty array of tables"),
            (head + "window_days = 7\n" + path + 'kind = "json"\n', "unknown keys: ['kind']"),
            (head + "window_days = 7\n" + path.replace("/state/history.json", "state/history.json"), "absolute path"),
            (head + "window_days = 7\n" + path.replace("/state/history.json", "~/state/history.json"), "absolute path"),
            (head + "window_days = 7\n" + path.replace("history.json", "**/report.md"), "recursive ** wildcard"),
            (head + "window_days = 7\n" + path.replace('"history"', '"Run History"'), "lowercase letters"),
            (head + "window_days = 7\n" + path + path, "duplicate source id: history"),
            (head + "window_days = 7\n" + path + command.replace('"audit"', '"history"') + "read_only = true\n", "duplicate source id: history"),
            (head + "window_days = 7\n" + command, "missing keys: ['read_only']"),
            (head + "window_days = 7\n" + command + "read_only = false\n", "read_only: expected explicit true"),
            (head + "window_days = 7\n" + command + 'read_only = "true"\n', "read_only: expected explicit true"),
            (head + "window_days = 7\n" + command.replace('["tool"]', "[]") + "read_only = true\n", "nonempty array of strings"),
            (head + "window_days = 7\n" + command.replace('["tool"]', '"tool audit"') + "read_only = true\n", "nonempty array of strings"),
            (head + "window_days = 7\n" + command + "read_only = true\ncwd = \"/\"\n", "unknown keys: ['cwd']"),
        ]
        for sources, message in cases:
            with self.subTest(message=message, sources=sources):
                self.outcome_config(sources)
                self.failure(self.call("validate", "--config", str(self.config)), message)

    def test_outcome_persona_and_sources_are_declared_together(self):
        self.outcome_config(sources="")
        self.failure(self.call("validate", "--config", str(self.config)), "must be declared together")
        self.outcome_config(personas=False)
        self.failure(self.call("validate", "--config", str(self.config)), "must be declared together")
        # A job or invocation cannot assign the persona to a repository that has no sources.
        source = self.outcome_config()
        self.config.write_text(source + f'personas = ["{self.OUTCOME}"]\n')
        self.failure(self.call("validate", "--config", str(self.config)), "repository second: operational-outcome-review requires configured outcome_sources")
        self.config.write_text(source)
        self.failure(self.resolve("--persona", self.OUTCOME), "repository second: operational-outcome-review requires configured outcome_sources")
        self.failure(self.call("resolve", "--path", str(self.repo), "--persona", self.OUTCOME, "--scope", "all", "--delivery", "review"),
                     "requires configured outcome_sources")
        # A job may leave the persona out; the repository then resolves without it.
        self.config.write_text(source + f'personas = ["{PERSONA}"]\n')
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(output["repositories"][0]["values"]["personas"], [PERSONA])
        self.assertNotIn("priorities", output["unspecified"])

    def test_priorities_path_is_explicit_and_job_replaces_root(self):
        source = self.outcome_config()
        root_document, job_document = self.root / "priorities.md", self.root / "job-priorities.md"
        rooted = source.replace("schema_version = 1", f"schema_version = 1\npriorities = {json.dumps(str(root_document))}")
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

    def test_priorities_apply_to_every_persona_and_stay_optional(self):
        plain, _ = self.cycle_config()
        # Without the key, resolution is unchanged: no value, no source, and nothing reported as unspecified.
        absent = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertNotIn("priorities", absent["values"])
        self.assertNotIn("priorities", absent["sources"])
        self.assertNotIn("priorities", absent["unspecified"])
        # A configured document is read by every persona, so it must exist without the outcome persona too.
        document = self.root / "priorities.md"
        self.config.write_text(plain.replace("schema_version = 1", f'schema_version = 1\npriorities = {json.dumps(str(document))}'))
        self.success(self.call("validate", "--config", str(self.config)))
        with self.assertRaisesRegex(REVIEW_RUN.ConfigError, "priorities: expected existing nonempty file"):
            REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.failure(self.resolve(), "priorities: expected existing nonempty file")
        document.write_text("Levels\n")
        output = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(output["values"]["priorities"], str(document))
        self.assertTrue(output["sources"]["priorities"].endswith(":priorities"))
        self.assertEqual({key: value for key, value in output.items() if key not in ("values", "sources")},
                         {key: value for key, value in absent.items() if key not in ("values", "sources")})
        self.success(self.resolve())

    HOSTED = """
[model_policy.roles.reviewer]
model = "codex-review"
reasoning_effort = "medium"
[model_policy.roles.implementer]
model = "codex-build"
reasoning_effort = "medium"
[repositories.example.model_policy.personas.thermonuclear-code-review]
reasoning_effort = "high"
"""
    HOST_OVERRIDES = """
[model_policy.hosts.claude.roles.reviewer]
model = "claude-review"
[repositories.example.model_policy.hosts.claude.personas.thermonuclear-code-review]
reasoning_effort = "low"
[jobs.inspect.model_policy.hosts.claude.roles.implementer]
model = "claude-build"
"""

    def test_host_application_overrides_leave_existing_resolution_unchanged(self):
        source, _ = self.cycle_config()
        self.config.write_text(source + self.HOSTED)
        before = REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.config.write_text(source + self.HOSTED + self.HOST_OVERRIDES)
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
        self.assertTrue(first["personas"][PERSONA]["sources"]["model"].endswith("model_policy.hosts.claude.roles.reviewer.model"))
        self.assertTrue(first["personas"][PERSONA]["sources"]["reasoning_effort"].endswith(
            "repositories.example.model_policy.hosts.claude.personas.thermonuclear-code-review.reasoning_effort"))
        self.assertEqual(first["personas"]["testing-integration-review"]["values"], {"model": "claude-review", "reasoning_effort": "medium"})
        self.assertEqual(second["personas"]["research-code-review"]["values"]["model"], "claude-review")
        self.assertEqual(first["roles"]["implementer"]["values"], {"model": "claude-build", "reasoning_effort": "medium"})
        for old, new in zip(before["repositories"], claude["repositories"]):
            self.assertEqual(old["model_assignments"], new["model_assignments_shared"])
        self.assertEqual(self.success(self.resolve("--host-application", "claude")), claude)
        self.failure(self.resolve("--host-application", "other"), "expected one of ['claude', 'codex']")

    def test_host_application_overrides_are_validated(self):
        source, _ = self.cycle_config()
        cases = [
            ('[model_policy.hosts.other.roles.reviewer]\nmodel = "x"\n', "unknown keys: ['other']"),
            ('[model_policy.hosts.claude.personas.thermonuclear-code-review]\nmodel = "x"\n', "unknown keys: ['personas']"),
            ('[model_policy.hosts.claude.hosts.codex.roles.reviewer]\nmodel = "x"\n', "unknown keys: ['hosts']"),
            ('[model_policy.hosts]\n', "nonempty host application overrides"),
            ('[model_policy.hosts.claude]\n', "nonempty policy"),
            ('[model_policy.hosts.claude.roles.reviewer]\nmodel = "bad model"\n', "model identifier"),
            ('[repositories.example.model_policy.hosts.claude.personas.unknown]\nmodel = "x"\n', "unknown keys: ['unknown']"),
        ]
        for policy, message in cases:
            with self.subTest(message=message):
                self.config.write_text(source + policy)
                self.failure(self.call("validate", "--config", str(self.config)), message)
        # Models named only for one host application do not exist for a run that states none.
        self.config.write_text(source + '[model_policy.hosts.claude.roles.reviewer]\nmodel = "x"\nreasoning_effort = "low"\n')
        self.assertEqual(REVIEW_RUN.resolve_cycle(self.config, "inspect")["repositories"][0]["model_assignments"]["personas"], {})
        self.config.write_text(source + '[model_policy.roles.reviewer]\nreasoning_effort = "low"\n[model_policy.hosts.claude.roles.reviewer]\nmodel = "x"\n')
        with self.assertRaisesRegex(REVIEW_RUN.ConfigError, "after inheritance"):
            REVIEW_RUN.resolve_cycle(self.config, "inspect")
        self.assertEqual(REVIEW_RUN.resolve_cycle(self.config, "inspect", host_application="claude")["repositories"][0]
                         ["model_assignments"]["roles"]["reviewer"]["values"], {"model": "x", "reasoning_effort": "low"})


if __name__ == "__main__":
    unittest.main()
