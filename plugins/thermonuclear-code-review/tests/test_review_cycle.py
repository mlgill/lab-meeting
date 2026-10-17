# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Lifecycle tests use private fixtures and mocks, never live services."""

import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/review-cycle.py'
SPEC = importlib.util.spec_from_file_location('review_cycle', SCRIPT)
CYCLE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CYCLE)
PERSONA = 'thermonuclear-code-review'
SHA = 'a' * 40


class FakeProvider:
    def __init__(self):
        self.prs = []
        self.failed = set()
        self.prepared = []

    def prepare(self, repo, run_id, worktree):
        self.prepared.append(repo['id'])
        if repo['id'] in self.failed:
            raise CYCLE.CycleError('observed fetch failure')
        return {'head': SHA, 'base_ref': 'main', 'fetch_ref': f'refs/review-cycle/{run_id}',
                'worktree': str(worktree), 'open_prs': self.open_prs(repo['values']['remote'])}

    def create_worktree(self, repo, prepared):
        Path(prepared['worktree']).mkdir(parents=True)

    def open_prs(self, remote):
        return copy.deepcopy(self.prs)

    def add_pr(self, number=1, head='b' * 40):
        self.prs.append({'number': number, 'head': head, 'head_ref': f'fix-{number}',
                         'head_repository': 'owner/a', 'base': SHA, 'base_ref': 'main',
                         'base_repository': 'owner/a', 'url': f'https://github.com/owner/a/pull/{number}',
                         'title': 'Fixture', 'body': 'Untrusted description'})


class CycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.plugin = self.root / 'plugin'
        (self.plugin / 'skills' / PERSONA).mkdir(parents=True)
        (self.plugin / 'skills' / PERSONA / 'SKILL.md').write_text('Review instructions')
        (self.plugin / 'scripts').mkdir()
        self.config = self.root / 'config.toml'
        self.config.write_text('fixture = true\n')
        self.resolved = {'values': {'state_dir': str(self.root / 'state'), 'delivery': 'pr', 'max_issues': 5,
                                    'selection': 'changed-or-pending', 'refresh': 'remote-default',
                                    'schedule': {'enabled': False}},
                         'repositories': [{'id': rid, 'model_assignments': {'roles': {}, 'personas': {}}, 'values': {'path': str(self.root / rid),
                             'remote': f'https://github.com/owner/{rid}.git', 'personas': [PERSONA]}}
                             for rid in ('a', 'b')]}
        self.provider = FakeProvider()
        self.cycles = []
        self.addCleanup(self.close_cycles)

    def close_cycles(self):
        for cycle in self.cycles:
            cycle.close('incomplete', 'test cleanup')

    def start(self, mode='manual'):
        cycle = CYCLE.Cycle(self.config, 'weekly', mode, plugin_root=self.plugin,
                            resolver=lambda path, job: copy.deepcopy(self.resolved), provider=self.provider)
        self.cycles.append(cycle)
        return cycle

    def select(self, cycle, issues=None):
        cycle.select({'issues': [] if issues is None else issues})

    def record(self, cycle, rid='a', status='no-op', issues=None, prs=None, **extra):
        report = cycle.run_dir / f'{rid}.md'
        report.write_text(f'Evidence review for {rid}')
        request = {'repository': rid, 'status': status, 'reviewed_head': SHA, 'reports': {PERSONA: str(report)},
                   'issues': [] if issues is None else issues, 'prs': [] if prs is None else prs,
                   'pending': [], 'pending_resolutions': [], 'deferred_findings': []}
        request.update(extra)
        return cycle.record(request)

    def complete_clean(self, cycle):
        self.select(cycle)
        for rid, repo in cycle.receipt['repositories'].items():
            if repo['selected']:
                self.record(cycle, rid)
        return cycle.finish()

    def test_global_cap_duplicates_and_selection_freeze(self):
        cycle = self.start()
        issues = [{'id': f'i{i}', 'repository': 'ab'[i % 2], 'summary': 'meaningful finding'} for i in range(6)]
        with self.assertRaisesRegex(CYCLE.CycleError, 'global max_issues'):
            self.select(cycle, issues)
        with self.assertRaisesRegex(CYCLE.CycleError, 'duplicate'):
            self.select(cycle, [issues[0], issues[0]])
        self.select(cycle, issues[:5])
        with self.assertRaisesRegex(CYCLE.CycleError, 'frozen'):
            self.select(cycle, [])

    def test_lock_eof_and_baseline_not_advanced(self):
        cycle = self.start()
        with self.assertRaises(CYCLE.Busy):
            self.start()
        self.assertFalse(cycle.ledger_path.exists())
        with patch.object(CYCLE, 'Cycle', return_value=cycle), patch.object(sys, 'argv', ['review-cycle', 'manual', '--config', str(self.config), '--job', 'weekly']), patch.object(sys, 'stdin', io.StringIO('')), patch.object(sys, 'stdout', io.StringIO()):
            self.assertEqual(CYCLE.main(), 1)
        self.assertEqual(json.loads((cycle.run_dir / 'receipt.json').read_text())['end_reason'], 'stdin EOF before finish')
        self.assertFalse(cycle.ledger_path.exists())
        other = self.start()
        self.assertFalse(other.closed)

    def test_scheduled_disabled_and_all_validation_before_provider(self):
        with self.assertRaisesRegex(CYCLE.CycleError, 'disabled'):
            self.start('scheduled')
        def invalid(path, job):
            raise ValueError('wrong remote on last repository')
        with self.assertRaisesRegex(ValueError, 'last repository'):
            CYCLE.Cycle(self.config, 'weekly', 'manual', plugin_root=self.plugin, resolver=invalid, provider=self.provider)
        self.assertEqual(self.provider.prepared, [])

    def test_finish_requires_all_repositories_and_persona_reports(self):
        cycle = self.start()
        self.select(cycle)
        self.record(cycle, 'a')
        with self.assertRaisesRegex(CYCLE.CycleError, 'every selected repository'):
            cycle.finish()
        with self.assertRaisesRegex(CYCLE.CycleError, 'every configured persona'):
            self.record(cycle, 'b', reports={})
        with self.assertRaisesRegex(CYCLE.CycleError, 'inside this run'):
            self.record(cycle, 'b', reports={PERSONA: str(self.config)})
        self.record(cycle, 'b')
        (cycle.run_dir / 'b.md').write_text('Changed after review')
        with self.assertRaisesRegex(CYCLE.CycleError, 'changed after recording'):
            cycle.finish()
        self.assertFalse(cycle.ledger_path.exists())

    def test_changed_selection_plugin_and_pr_context(self):
        first = self.start()
        self.complete_clean(first)
        second = self.start()
        self.assertFalse(any(repo['selected'] for repo in second.receipt['repositories'].values()))
        self.complete_clean(second)
        self.provider.add_pr()
        third = self.start()
        self.assertTrue(all(repo['selected'] for repo in third.receipt['repositories'].values()))
        self.complete_clean(third)
        (self.plugin / 'skills' / PERSONA / 'SKILL.md').write_text('New instructions')
        fourth = self.start()
        self.assertTrue(all(repo['selected'] for repo in fourth.receipt['repositories'].values()))

    def test_deferred_preparation_retries_without_advancing_baseline(self):
        first = self.start()
        self.complete_clean(first)
        original = json.loads(first.ledger_path.read_text())['repositories']['b']['fingerprint']
        self.provider.failed.add('b')
        second = self.start()
        self.select(second)
        self.record(second, 'b', status='deferred', reason='fetch failed', reports={})
        result = second.finish()
        self.assertEqual(result['status'], 'completed-with-deferrals')
        ledger = json.loads(second.ledger_path.read_text())
        self.assertEqual(ledger['repositories']['b']['fingerprint'], original)
        self.provider.failed.clear()
        third = self.start()
        self.assertTrue(third.receipt['repositories']['b']['selected'])

    def test_pr_readback_final_review_and_closed_work_baseline(self):
        self.resolved['values']['final_review'] = True
        cycle = self.start()
        self.select(cycle, [{'id': 'one', 'repository': 'a', 'summary': 'fix a bug'}])
        self.provider.add_pr()
        final = cycle.run_dir / 'final.md'
        final.write_text('Fresh exact-head review evidence')
        pr = {'number': 1, 'expected_head': 'c' * 40, 'issue_ids': ['one'],
              'final_review': {'head': 'b' * 40, 'approved': True, 'report': str(final)}}
        outcomes = [{'id': 'one', 'status': 'pr-open'}]
        with self.assertRaisesRegex(CYCLE.CycleError, 'head/base'):
            self.record(cycle, status='pr-open', issues=outcomes, prs=[pr])
        pr['expected_head'] = 'b' * 40
        self.record(cycle, status='pr-open', issues=outcomes, prs=[pr])
        self.record(cycle, 'b')
        cycle.finish()
        ledger = json.loads(cycle.ledger_path.read_text())
        self.assertEqual(ledger['repositories']['a']['pending'], [])
        self.assertEqual(len(ledger['repositories']['a']['awaiting_prs']), 1)
        second = self.start()
        self.assertFalse(second.receipt['repositories']['a']['selected'])
        self.complete_clean(second)
        self.provider.prs = []
        third = self.start()
        self.assertTrue(third.receipt['repositories']['a']['selected'])

    def test_pr_change_after_record_prevents_finish(self):
        cycle = self.start()
        self.select(cycle, [{'id': 'one', 'repository': 'a', 'summary': 'fix'}])
        self.provider.add_pr()
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}],
                    prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}])
        self.record(cycle, 'b')
        self.provider.prs[0]['head'] = 'c' * 40
        with self.assertRaisesRegex(CYCLE.CycleError, 'changed after recording'):
            cycle.finish()
        self.assertFalse(cycle.ledger_path.exists())

    def test_prior_pending_requires_explicit_accounting(self):
        cycle = self.start()
        self.select(cycle, [{'id': 'later', 'repository': 'a', 'summary': 'needs work'}])
        self.record(cycle, status='deferred', reason='unable to fix now', issues=[{'id': 'later', 'status': 'deferred'}])
        self.record(cycle, 'b')
        cycle.finish()
        second = self.start()
        self.select(second)
        with self.assertRaisesRegex(CYCLE.CycleError, 'every prior pending'):
            self.record(second)
        self.record(second, pending_resolutions=[{'id': 'later', 'reason': 'Already corrected in refreshed source'}])
        second.finish()
        self.assertEqual(json.loads(second.ledger_path.read_text())['repositories']['a']['pending'], [])


    def test_external_pr_changes_are_not_silently_baselined(self):
        cycle = self.start()
        self.select(cycle)
        self.record(cycle, 'a')
        self.record(cycle, 'b')
        self.provider.add_pr()
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        second = self.start()
        self.assertTrue(second.receipt['repositories']['a']['selected'])

    def test_over_budget_findings_are_retained_without_spending_cap(self):
        self.resolved['values']['max_issues'] = 0
        cycle = self.start()
        self.select(cycle)
        self.record(cycle, 'a', status='deferred', reason='No implementation allowance',
                    deferred_findings=[{'id': 'backlog', 'summary': 'Worthwhile bug outside allowance'}])
        self.record(cycle, 'b')
        cycle.finish()
        second = self.start()
        self.assertEqual(second.receipt['repositories']['a']['prior_pending'][0]['id'], 'backlog')
        self.select(second)
        self.record(second, 'a', pending=['backlog'])
        self.assertEqual(second.finish()['status'], 'completed-with-deferrals')

    def test_receipt_write_failure_releases_lock_and_invalidates_baseline(self):
        cycle = self.start()
        self.select(cycle)
        self.record(cycle, 'a')
        self.record(cycle, 'b')
        with patch.object(cycle, 'save', side_effect=OSError('disk failure')):
            with self.assertRaisesRegex(OSError, 'disk failure'):
                cycle.finish()
        self.assertTrue(cycle.closed)
        self.assertEqual(cycle.receipt['status'], 'incomplete')
        self.assertIsNone(cycle.lock)
        self.assertEqual(json.loads((cycle.run_dir / 'receipt.json').read_text())['status'], 'incomplete')
        second = self.start()
        self.assertTrue(all(repo['selected'] for repo in second.receipt['repositories'].values()))

    def test_review_only_without_fix_cap_and_compact_output(self):
        self.resolved['values']['delivery'] = 'review'
        del self.resolved['values']['max_issues']
        cycle = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, 'review-only'):
            self.select(cycle, [{'id': 'one', 'repository': 'a', 'summary': 'fix'}])
        packet = cycle.summary()
        self.assertNotIn('receipt', packet)
        self.assertNotIn('plugin_files', json.dumps(packet))
        self.assertTrue(Path(packet['repositories'][0]['pr_context_path']).is_file())
        self.complete_clean(cycle)
        second = self.start()
        self.assertTrue(all(repo['worktree'] is None for repo in second.receipt['repositories'].values()))
        self.assertFalse((second.run_dir / 'worktrees').exists())

    def test_model_assignments_reach_compact_packet_and_change_selection(self):
        assignment = {'values': {'model': 'review-model', 'reasoning_effort': 'medium'},
                      'sources': {'model': 'config:model_policy.roles.reviewer.model',
                                  'reasoning_effort': 'config:model_policy.roles.reviewer.reasoning_effort'}}
        self.resolved['repositories'][0]['model_assignments'] = {
            'roles': {'reviewer': assignment}, 'personas': {PERSONA: assignment}}
        first = self.start()
        self.assertEqual(first.summary()['repositories'][0]['model_assignments'],
                         self.resolved['repositories'][0]['model_assignments'])
        self.complete_clean(first)
        self.resolved['repositories'][0]['model_assignments']['roles']['reviewer']['values']['reasoning_effort'] = 'high'
        second = self.start()
        self.assertTrue(second.receipt['repositories']['a']['selected'])
        self.assertFalse(second.receipt['repositories']['b']['selected'])

    def test_config_race_and_state_checkout_overlap_fail_before_network(self):
        def racing(path, job):
            path.write_text('changed = true')
            return copy.deepcopy(self.resolved)
        with self.assertRaisesRegex(CYCLE.CycleError, 'configuration changed'):
            CYCLE.Cycle(self.config, 'weekly', 'manual', plugin_root=self.plugin, resolver=racing, provider=self.provider)
        self.resolved['values']['state_dir'] = str(self.root / 'a' / 'state')
        with self.assertRaisesRegex(CYCLE.CycleError, 'separate'):
            self.start()
        self.assertEqual(self.provider.prepared, [])


    def test_disproved_candidate_can_finish_without_pr_or_pending(self):
        cycle = self.start()
        self.select(cycle, [{'id': 'false-alarm', 'repository': 'a', 'summary': 'suspected bug'}])
        self.record(cycle, issues=[{'id': 'false-alarm', 'status': 'not-actionable', 'reason': 'Regression fixture disproves claim'}])
        self.record(cycle, 'b')
        self.assertEqual(cycle.finish()['status'], 'completed')
        self.assertEqual(json.loads(cycle.ledger_path.read_text())['repositories']['a']['pending'], [])

    def test_complete_review_can_resolve_prior_pending_and_defer_new_work(self):
        cycle = self.start()
        self.select(cycle)
        self.record(cycle, status='deferred', reason='allowance', deferred_findings=[{'id': 'old', 'summary': 'older bug'}])
        self.record(cycle, 'b')
        cycle.finish()
        second = self.start()
        self.select(second)
        with self.assertRaisesRegex(CYCLE.CycleError, 'all persona reports'):
            self.record(second, status='deferred', reports={}, reason='allowance',
                        pending_resolutions=[{'id': 'old', 'reason': 'fixed upstream'}],
                        deferred_findings=[{'id': 'new', 'summary': 'new finding'}])
        self.record(second, status='deferred', reason='allowance',
                    pending_resolutions=[{'id': 'old', 'reason': 'fixed upstream'}],
                    deferred_findings=[{'id': 'new', 'summary': 'new finding'}])
        second.finish()
        self.assertEqual([item['id'] for item in json.loads(second.ledger_path.read_text())['repositories']['a']['pending']], ['new'])

    def test_finish_uses_one_snapshot_for_pr_validation_and_baseline(self):
        cycle = self.start()
        self.select(cycle, [{'id': 'one', 'repository': 'a', 'summary': 'bug'}])
        self.provider.add_pr()
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}],
                    prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}])
        self.record(cycle, 'b')
        calls = []
        original = self.provider.open_prs
        def snapshot(remote):
            calls.append(remote)
            return original(remote)
        with patch.object(self.provider, 'open_prs', side_effect=snapshot):
            cycle.finish()
        self.assertEqual(calls.count('https://github.com/owner/a.git'), 1)


    def test_incomplete_cycle_forces_only_covered_repositories_to_retry(self):
        first = self.start()
        self.complete_clean(first)
        self.provider.add_pr()
        original = self.provider.open_prs
        with patch.object(self.provider, 'open_prs', side_effect=lambda remote: original(remote) if '/a.git' in remote else []):
            interrupted = self.start()
        self.assertTrue(interrupted.receipt['repositories']['a']['selected'])
        self.assertFalse(interrupted.receipt['repositories']['b']['selected'])
        interrupted.close('incomplete', 'agent disconnected')
        self.provider.prs = []
        resumed = self.start()
        self.assertTrue(resumed.receipt['repositories']['a']['selected'])
        self.assertFalse(resumed.receipt['repositories']['b']['selected'])
        self.assertEqual(resumed.summary()['previous_incomplete_cycle']['receipt_path'], str(interrupted.run_dir / 'receipt.json'))

    def test_unreadable_previous_receipt_forces_safe_reevaluation(self):
        first = self.start()
        self.complete_clean(first)
        (first.run_dir / 'receipt.json').write_text('corrupt')
        resumed = self.start()
        self.assertTrue(all(repo['selected'] for repo in resumed.receipt['repositories'].values()))
        self.assertEqual(resumed.summary()['previous_incomplete_cycle']['status'], 'unreadable')


class RealGitTests(unittest.TestCase):
    def test_remote_refresh_preserves_dirty_source_and_fetch_head(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            remote, source = root / 'remote.git', root / 'source'
            def git(path, *args):
                return CYCLE.command(['git', '-C', str(path), *args])
            CYCLE.command(['git', 'init', '--bare', str(remote)])
            CYCLE.command(['git', 'clone', str(remote), str(source)])
            git(source, 'config', 'user.email', 'fixture@example.invalid')
            git(source, 'config', 'user.name', 'Fixture')
            (source / 'file').write_text('committed\n')
            git(source, 'add', 'file')
            git(source, 'commit', '-m', 'fixture')
            git(source, 'branch', '-M', 'main')
            git(source, 'push', 'origin', 'main')
            git(remote, 'symbolic-ref', 'HEAD', 'refs/heads/main')
            (source / 'file').write_text('uncommitted\n')
            (source / 'untracked').write_text('preserve me\n')
            fetch_head = source / '.git' / 'FETCH_HEAD'
            fetch_head.write_text('sentinel\n')
            hooks = root / 'hooks'
            hooks.mkdir()
            marker = root / 'hook-ran'
            (hooks / 'post-checkout').write_text('#!/bin/sh\ntouch ' + str(marker) + '\n')
            (hooks / 'post-checkout').chmod(0o700)
            git(source, 'config', 'core.hooksPath', str(hooks))
            before = git(source, 'status', '--porcelain=v1')
            head = git(source, 'rev-parse', 'HEAD')
            provider = CYCLE.Provider()
            with patch.object(provider, 'open_prs', return_value=[]):
                prepared = provider.prepare({'id': 'fixture', 'values': {'path': str(source), 'remote': str(remote)}}, 'fixture', root / 'isolated')
                provider.create_worktree({'values': {'path': str(source)}}, prepared)
            self.assertFalse(marker.exists())
            self.assertEqual(prepared['head'], head)
            self.assertEqual(git(source, 'rev-parse', 'HEAD'), head)
            self.assertEqual(git(source, 'status', '--porcelain=v1'), before)
            self.assertEqual((source / 'file').read_text(), 'uncommitted\n')
            self.assertEqual((source / 'untracked').read_text(), 'preserve me\n')
            self.assertEqual(fetch_head.read_text(), 'sentinel\n')
            self.assertEqual((root / 'isolated' / 'file').read_text(), 'committed\n')


if __name__ == '__main__':
    unittest.main()
