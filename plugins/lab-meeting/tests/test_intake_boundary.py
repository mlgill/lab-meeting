# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Run the consumer intake handoff check that other repositories call."""

import importlib.util
import unittest
from pathlib import Path

import isolated_git  # noqa: F401  (empty global Git configuration)

SPEC = importlib.util.spec_from_file_location(
    "intake_boundary", Path(__file__).resolve().parents[1] / "scripts/test-intake-boundary.py"
)
BOUNDARY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOUNDARY)
PLUGIN = Path(__file__).resolve().parents[1]
HANDOFF = {
    "entrypoint": "fixture",
    "job": "explicit-job",
    "repository": "fixture",
    "remote": "https://github.com/fixture/source.git",
    "policy": "Run explicit-job for intake.",
}


class HandoffTests(unittest.TestCase):
    def test_consumer_handoff_runs_a_report_only_intake_against_this_plugin(self):
        # The script itself asserts that intake cannot repair, files nothing new and writes nothing to the provider.
        result = BOUNDARY.run({"interface_version": 1, "handoffs": [HANDOFF]}, PLUGIN)
        self.assertEqual(
            [(item["job"], item["repository"], item["status"]) for item in result["results"]],
            [("explicit-job", "fixture", "passed")],
        )


if __name__ == "__main__":
    unittest.main()
