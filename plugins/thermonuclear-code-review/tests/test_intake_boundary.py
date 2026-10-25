# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Reject invalid consumer fixture contracts before creating resident state."""
import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location('intake_boundary', Path(__file__).resolve().parents[1] / 'scripts/test-intake-boundary.py')
BOUNDARY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOUNDARY)
PLUGIN = Path(__file__).resolve().parents[1]


class ContractTests(unittest.TestCase):
    def test_unknown_interface_and_empty_handoffs_are_rejected(self):
        for packet in ({'interface_version': 99, 'handoffs': []}, {'interface_version': 1, 'handoffs': []}):
            with self.assertRaises(AssertionError):
                BOUNDARY.run(packet, PLUGIN)

    def test_job_must_occur_in_actual_consumer_policy(self):
        with self.assertRaisesRegex(AssertionError, 'job absent'):
            BOUNDARY.run({'interface_version': 1, 'handoffs': [{'entrypoint': 'fixture', 'job': 'explicit-job',
                'repository': 'fixture', 'remote': 'https://github.com/fixture/source.git', 'policy': 'missing job'}]}, PLUGIN)


if __name__ == '__main__':
    unittest.main()
