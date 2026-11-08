# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Keep both host packages complete and independently usable after extraction."""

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
            self.assertEqual(manifest["version"], "0.11.3")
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


if __name__ == "__main__":
    unittest.main()
