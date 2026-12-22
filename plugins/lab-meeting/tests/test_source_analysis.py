#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Exercise reviewer-visible evidence through the read-only CLI."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/source-analysis.py"
SOURCE = """
def main(value):
    return forward(value)
def forward(value):
    return active(value)
def active(value):
    return value if value and check(value) else fallback() if enabled() else None
def retired(value):
    return value
@register('external')
def dynamic(value):
    return value
TABLE = {'first': 1, 'second': 2, 'third': 3}
class Mixed:
    def __init__(self):
        self.cache = {}
        self.tokens = []
        self.logger = None
    def parse(self, text):
        self.tokens = text.split()
        self.logger.info('parse')
    def parsed(self):
        return self.tokens
    def store(self, key, value):
        self.cache[key] = value
        self.logger.info('store')
    def fetch(self, key):
        return self.cache[key]
"""


class SourceAnalysisTests(unittest.TestCase):
    def test_review_does_not_hide_dense_decisions_or_dynamic_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.py"
            path.write_text(SOURCE)

            def run(mode, *options):
                completed = subprocess.run(
                    [sys.executable, str(SCRIPT), mode, str(path), *options], check=True, capture_output=True, text=True
                )
                return json.loads(completed.stdout)["result"]

            ranking = run("complexity")[0]["evidence"]
            dense = next(r for r in ranking if r.get("name") == "active")
            table = next(r for r in ranking if r["span"]["line"] == 13)
            self.assertGreater(dense["score"], table["score"])
            # Formatting changes must not change the ranked constructs or score.
            path.write_text(
                SOURCE.replace(
                    "return value if value and check(value) else fallback() if enabled() else None",
                    "return (value if value and check(value)\n            else fallback() if enabled() else None)",
                )
            )
            rewrapped = next(r for r in run("complexity")[0]["evidence"] if r.get("name") == "active")
            self.assertEqual(dense["score"], rewrapped["score"])
            graph = run("cohesion", "--infrastructure-field", "logger")[0]["evidence"][0]
            self.assertEqual(
                {frozenset(g["methods"]) for g in graph["communities"]},
                {frozenset(["parse", "parsed"]), frozenset(["store", "fetch"])},
            )
            self.assertIn("logger", graph["cross_group_fields"])
            routes = run("reachability", "--entry", "sample:main")
            self.assertEqual(routes["reachable"], ["sample:active", "sample:forward", "sample:main"])
            dynamic = next(c for c in routes["candidates"] if c["symbol"] == "sample:dynamic")
            self.assertTrue(dynamic["decorated"])
            self.assertEqual(dynamic["kind"], "no_static_route_candidate")
            self.assertTrue(
                any(
                    c["kind"] == "forwarding_candidate" and c["symbol"] == "sample:forward"
                    for c in routes["candidates"]
                )
            )
            self.assertEqual(
                path.read_text(),
                SOURCE.replace(
                    "return value if value and check(value) else fallback() if enabled() else None",
                    "return (value if value and check(value)\n            else fallback() if enabled() else None)",
                ),
            )


if __name__ == "__main__":
    unittest.main()
