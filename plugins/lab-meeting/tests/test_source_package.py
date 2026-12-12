# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Keep both host packages complete and independently usable after extraction."""

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

PLUGIN = Path(__file__).resolve().parents[1]


class SourcePackageTests(unittest.TestCase):
    def test_both_host_manifests_name_one_release_and_point_at_shipped_skills_and_graph_config(self):
        codex, claude = [
            json.loads((PLUGIN / host / "plugin.json").read_text()) for host in (".codex-plugin", ".claude-plugin")
        ]
        for field in ("name", "version", "repository"):
            self.assertEqual(codex[field], claude[field], field)
        antigravity = json.loads((PLUGIN / ".antigravity-plugin/plugin.json").read_text())
        for field in ("name", "version"):
            self.assertEqual(antigravity[field], claude[field], f"Antigravity {field}")
        self.assertTrue((PLUGIN / codex["skills"]).is_dir())
        self.assertTrue((PLUGIN / codex["mcpServers"]).is_file())

    def test_plugin_documents_resolve_local_links(self):
        # Match concrete Markdown links, excluding URL schemes, fragments and
        # placeholder examples. Every shipped relative link must stay in source.
        documents = PLUGIN.rglob("*.md")
        checked = 0
        for document in documents:
            for target in re.findall(r"(?<!!)\[[^\]\n]+\]\(([^)\s]+)\)", document.read_text()):
                if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("#"):
                    continue
                destination = (document.parent / unquote(target.split("#", 1)[0])).resolve()
                with self.subTest(document=str(document.relative_to(PLUGIN)), target=target):
                    self.assertTrue(destination.is_relative_to(PLUGIN), "link leaves the plugin package")
                    self.assertTrue(destination.exists(), "linked source asset is missing")
                checked += 1
        self.assertGreater(checked, 0)

    def test_every_persona_a_job_can_configure_ships_a_skill_with_that_name(self):
        spec = importlib.util.spec_from_file_location("review_run", PLUGIN / "scripts/review-run.py")
        review_run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review_run)
        self.assertTrue(review_run.PERSONAS)
        for persona in sorted(review_run.PERSONAS):
            with self.subTest(persona=persona):
                skill = (PLUGIN / "skills" / persona / "SKILL.md").read_text()
                self.assertRegex(skill, rf"\A---\nname: {re.escape(persona)}\ndescription: \S")

    def test_delivery_fixture_loads_by_file_path_without_the_tests_directory_on_sys_path(self):
        # A consumer reuses the delivery fixture by file path. Once the tests imported isolated_git by bare
        # name, that load failed with ModuleNotFoundError.
        code = (
            "import importlib.util, sys\n"
            "path = sys.argv[1]\n"
            "spec = importlib.util.spec_from_file_location('consumer_view', path)\n"
            "spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
        )
        with tempfile.TemporaryDirectory() as elsewhere:
            result = subprocess.run(
                [sys.executable, "-I", "-c", code, str(PLUGIN / "tests/test_review_delivery.py")],
                cwd=elsewhere,
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
