# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Black-box contract checks against isolated real Git checkouts."""

import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review-run.py"
PERSONA = "thermonuclear-code-review"
REMOTE = "https://example.invalid/owner/repository.git"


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
            (self.base + '[jobs.inspect.schedule]\nenabled = true\n', "only false"),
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


if __name__ == "__main__":
    unittest.main()
