# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Instruction-size measurement: which files count, totals, and change against a prior output."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/instruction-size.py'


class InstructionSizeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / 'repo'
        for path, words in {'AGENTS.md': 3, 'skills/a/SKILL.md': 5, 'docs/CLAUDE.md': 2, 'jobs/job-brief.md': 4,
                            'jobs/weekly-job-brief.md': 1, 'jobs/nightly-scheduled-prompt.txt': 6,
                            'skills/a/references/deep/guide.md': 7, 'docs/notes.md': 9, 'extra/plan.txt': 8,
                            'node_modules/pkg/SKILL.md': 50, '.git/AGENTS.md': 50, 'vendor/x/CLAUDE.md': 50,
                            'tests/fixtures/SKILL.md': 50}.items():
            self.write(path, words)

    def write(self, path, words):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(' '.join(['word'] * words) + '\n')

    def run_script(self, *args):
        result = subprocess.run([sys.executable, str(SCRIPT), str(self.repo), *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_counts_instruction_files_and_skips_dependency_and_fixture_directories(self):
        output = self.run_script()
        self.assertEqual(output['files'], {
            'AGENTS.md': 3, 'docs/CLAUDE.md': 2, 'jobs/job-brief.md': 4, 'jobs/nightly-scheduled-prompt.txt': 6,
            'jobs/weekly-job-brief.md': 1, 'skills/a/SKILL.md': 5, 'skills/a/references/deep/guide.md': 7})
        self.assertEqual(output['total'], 28)
        self.assertEqual(output['largest'][0], {'path': 'skills/a/references/deep/guide.md', 'words': 7})
        self.assertNotIn('change', output)

    def test_include_adds_globs_and_largest_keeps_ten(self):
        for index in range(12):
            self.write(f'more/{index}.md', 20 + index)
        output = self.run_script('--include', 'extra/*.txt', '--include', '**/more/*.md')
        self.assertEqual(output['files']['extra/plan.txt'], 8)
        self.assertNotIn('docs/notes.md', output['files'])
        self.assertEqual(len(output['largest']), 10)
        self.assertEqual(output['largest'][0], {'path': 'more/11.md', 'words': 31})

    def test_previous_output_gives_change_per_file_and_total(self):
        saved = self.root / 'previous.json'
        self.run_script('--write', str(saved))
        self.write('AGENTS.md', 10)
        (self.repo / 'docs/CLAUDE.md').unlink()
        self.write('new/AGENTS.md', 4)
        output = self.run_script('--previous', str(saved))
        self.assertEqual(output['change'], {'previous_total': 28, 'total': 9,
                                            'files': {'AGENTS.md': 7, 'docs/CLAUDE.md': -2, 'new/AGENTS.md': 4}})
        self.assertEqual(json.loads(saved.read_text())['total'], 28)

    def test_review_cycle_skill_runs_this_script(self):
        skill = (SCRIPT.parents[1] / 'skills/repository-review-cycle/SKILL.md').read_text()
        self.assertIn('"$PLUGIN_ROOT/scripts/instruction-size.py"', skill)


if __name__ == '__main__':
    unittest.main()
