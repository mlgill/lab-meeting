# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Keep both host packages complete and independently usable after extraction."""

import importlib.util
import json
from pathlib import Path
import re
import unittest
from urllib.parse import unquote


PLUGIN = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/mlgill/thermonuclear-code-review"


class SourcePackageTests(unittest.TestCase):
    def test_host_manifests_identify_the_same_source_release(self):
        manifests = [json.loads((PLUGIN / host / "plugin.json").read_text())
                     for host in (".codex-plugin", ".claude-plugin")]
        for manifest in manifests:
            self.assertEqual(manifest["name"], "thermonuclear-code-review")
            self.assertEqual(manifest["version"], "0.13.2")
            self.assertEqual(manifest["repository"], SOURCE)
        self.assertEqual(manifests[0]["skills"], "./skills/")
        self.assertTrue((PLUGIN / manifests[0]["skills"]).is_dir())
        self.assertTrue((PLUGIN / manifests[0]["mcpServers"]).is_file())

    def test_both_host_frontends_use_the_bundled_graph_launcher(self):
        codex = json.loads((PLUGIN / ".codex-mcp.json").read_text())["mcpServers"]["codebase-memory-mcp"]
        claude = json.loads((PLUGIN / ".mcp.json").read_text())["mcpServers"]["codebase-memory-mcp"]
        self.assertEqual(codex, {"command": "python3", "args": ["./scripts/code-graph.py", "--tool-profile=analysis"], "cwd": "."})
        self.assertEqual(claude, {"command": "python3", "args": ["${CLAUDE_PLUGIN_ROOT}/scripts/code-graph.py", "--tool-profile=analysis"]})
        self.assertTrue((PLUGIN / "scripts/code-graph.py").is_file())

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

    def test_every_configurable_persona_ships_a_skill_for_both_hosts_and_is_documented(self):
        spec = importlib.util.spec_from_file_location("review_run", PLUGIN / "scripts/review-run.py")
        review_run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review_run)
        self.assertEqual(review_run.PERSONAS, {
            "thermonuclear-code-review", "research-code-review", "scientific-validity-review",
            "testing-integration-review", "operational-outcome-review"})
        configuration = (PLUGIN / "references/review-configuration.md").read_text()
        boundary = (PLUGIN / "references/review-boundary.md").read_text()
        for persona in sorted(review_run.PERSONAS):
            with self.subTest(persona=persona):
                skill = (PLUGIN / "skills" / persona / "SKILL.md").read_text()
                self.assertRegex(skill, rf"\A---\nname: {re.escape(persona)}\ndescription: \S")
                self.assertIn(f"${persona}", (PLUGIN / "skills" / persona / "agents/openai.yaml").read_text())
                self.assertIn(f"`{persona}`", configuration)
                self.assertIn(f"`{persona}`", boundary)

    def test_every_reviewing_persona_and_the_repair_skills_link_the_proportion_reference(self):
        spec = importlib.util.spec_from_file_location("review_run", PLUGIN / "scripts/review-run.py")
        review_run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review_run)
        proportion = (PLUGIN / "references/proportion.md").read_text()
        self.assertEqual(re.findall(r"\b(?:Codex|Claude|ChatGPT|OpenAI|Anthropic)\b", proportion), [])
        self.assertLessEqual(len(proportion.split()), 420)
        for phrase in ("what its failure costs", "how many words it removes","one user", "**Structural**", "**Normal use**", "**Occurred**",
                       "**Hypothetical**", "serious and irreversible", "not a finding, at any severity",
                       "say what the fix removes", "name what can be deleted and what would be lost",
                       "`priorities` document", "three findings that matter", "nothing worth filing"):
            self.assertIn(phrase, proportion)
        self.assertIn("](../skills/operational-outcome-review/references/priority-levels.md)", proportion)
        for skill_name in sorted(review_run.PERSONAS | {"repository-improvement", "repository-review-cycle"}):
            with self.subTest(skill=skill_name):
                skill = (PLUGIN / "skills" / skill_name / "SKILL.md").read_text()
                self.assertIn("](../../references/proportion.md)", skill)
        for persona in sorted(review_run.PERSONAS):
            with self.subTest(persona=persona):
                skill = (PLUGIN / "skills" / persona / "SKILL.md").read_text()
                self.assertRegex(skill, r"(?i)hypothetical[^.]*\bis (?:a )?`(?:major|blocker)` or `(?:blocker|strong-improvement)` only under")
        for reference in ("review-cycle.md", "issue-preparation.md", "discovery-report.md", "review-boundary.md",
                          "review-configuration.md"):
            with self.subTest(reference=reference):
                self.assertIn("](proportion.md)", (PLUGIN / "references" / reference).read_text())
        cycle = (PLUGIN / "references/review-cycle.md").read_text()
        improvement = (PLUGIN / "skills/repository-improvement/SKILL.md").read_text()
        for text in (cycle, improvement):
            self.assertIn("`## What this removes`", text)
            self.assertIn("adds a new stop, check or record for a cause below the highest", " ".join(text.split()))

    def test_outcome_review_instructions_name_capabilities_and_keep_their_limits(self):
        skill = (PLUGIN / "skills/operational-outcome-review/SKILL.md").read_text()
        self.assertEqual(re.findall(r"\b(?:Codex|Claude|ChatGPT|OpenAI|Anthropic)\b", skill), [])
        for link in ("../../references/assistant-adapters.md", "../../references/discovery-report.md",
                     "../../references/issue-preparation.md", "references/priority-levels.md",
                     "../../references/review-configuration.md#outcome-sources-and-priorities"):
            self.assertIn(f"]({link})", skill)
        for phrase in ("`read_only = true`", "Never run an undeclared command", "read message bodies",
                       "contact a provider", "listed as unavailable", '"review": "operational-outcome-review"',
                       "is not filed again", "N times in the window"):
            self.assertIn(phrase, skill)
        levels = (PLUGIN / "skills/operational-outcome-review/references/priority-levels.md").read_text()
        for level in ("`act-now`", "`needs-you`", "`housekeeping`"):
            self.assertIn(level, levels)
        cycle = (PLUGIN / "references/review-cycle.md").read_text()
        self.assertIn("### Outcome-only selection", cycle)
        self.assertIn("### Host application", cycle)
        self.assertIn("### Per-host-application overrides", (PLUGIN / "references/review-configuration.md").read_text())


if __name__ == "__main__":
    unittest.main()
