# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Check source repository documentation outside the installable subdirectory."""

from pathlib import Path
import re
import unittest
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]


class RepositoryDocsTests(unittest.TestCase):
    def test_readme_resolves_local_source_links(self):
        readme = ROOT / "README.md"
        checked = 0
        for target in re.findall(r"(?<!!)\[[^\]\n]+\]\(([^)\s]+)\)", readme.read_text()):
            if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("#"):
                continue
            destination = (ROOT / unquote(target.split("#", 1)[0])).resolve()
            with self.subTest(target=target):
                self.assertTrue(destination.is_relative_to(ROOT))
                self.assertTrue(destination.exists(), "linked source asset is missing")
            checked += 1
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
