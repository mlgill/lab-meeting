# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Lifecycle tests use private fixtures and mocks, never live services."""

import copy
import fcntl
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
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
        self.issues = []
        self.issues_failed = False
        self.failed = set()
        self.prepared = []
        self.identities = {rid: {'host': 'github.com', 'id': number, 'name': 'owner/' + rid}
                           for rid, number in (('a', 1), ('b', 2))}
        self.checks = []
        self.default_head = SHA

    def prepare(self, repo, run_id, worktree):
        self.prepared.append(repo['id'])
        if repo['id'] in self.failed:
            raise CYCLE.CycleError('observed fetch failure')
        return {'repository_identity': copy.deepcopy(self.identities[repo['id']]),
                'head': SHA, 'base_ref': 'main', 'fetch_ref': f'refs/review-cycle/{run_id}',
                'worktree': str(worktree), 'open_prs': self.open_prs(repo['values']['remote']),
                'open_issues': self.open_issues(repo['values']['remote'])}

    def create_worktree(self, repo, prepared):
        Path(prepared['worktree']).mkdir(parents=True)

    def open_prs(self, remote):
        return copy.deepcopy(self.prs)

    def open_issues(self, remote):
        if self.issues_failed:
            raise CYCLE.CycleError('observed issue provider failure')
        return copy.deepcopy(self.issues)

    def head_state(self, remote, head, base_ref):
        return {'default_head': self.default_head, 'checks': copy.deepcopy(self.checks)}

    def add_issue(self, number=7):
        self.issues.append({'number': number, 'url': f'https://github.com/owner/a/issues/{number}',
                            'title': 'Synthetic failure', 'body': 'Synthetic reproduction',
                            'updated_at': '2026-10-17T00:00:00Z', 'comments': []})

    def add_pr(self, number=1, head='b' * 40, draft=False):
        self.prs.append({'number': number, 'head': head, 'head_ref': f'fix-{number}',
                         'draft': draft,
                         'head_repository': 'owner/a', 'base': SHA, 'base_ref': 'main',
                         'base_repository': 'owner/a', 'url': f'https://github.com/owner/a/pull/{number}',
                         'title': 'Fixture', 'body': 'Untrusted description'})


class IssueProviderTests(unittest.TestCase):
    def test_pr_provider_preserves_draft_state_without_writes(self):
        raw = {'number': 1, 'state': 'open', 'html_url': 'https://github.com/owner/a/pull/1',
               'title': 'Repair', 'body': '', 'head': {'sha': SHA, 'ref': 'fix', 'repo': {'full_name': 'owner/a'}},
               'base': {'sha': SHA, 'ref': 'main', 'repo': {'full_name': 'owner/a'}}}
        for draft in (True, False):
            with patch.object(CYCLE, 'command', return_value=json.dumps([[{**raw, 'draft': draft}]])) as command:
                self.assertIs(CYCLE.Provider().open_prs('https://github.com/owner/a.git')[0]['draft'], draft)
                self.assertFalse({'--method', '-X', '-f', '-F', '--input'} & set(command.call_args.args[0]))
        for invalid in (None, 'false', 0):
            with patch.object(CYCLE, 'command', return_value=json.dumps([[{**raw, 'draft': invalid}]])):
                with self.assertRaisesRegex(CYCLE.CycleError, 'draft state'):
                    CYCLE.Provider().open_prs('https://github.com/owner/a.git')
        with patch.object(CYCLE, 'command', return_value=json.dumps([[raw]])):
            with self.assertRaises(KeyError):
                CYCLE.Provider().open_prs('https://github.com/owner/a.git')

    def test_historical_primary_provider_is_one_readonly_individual_pr_request(self):
        raw = {'number': 1, 'state': 'closed', 'draft': False, 'merged': True, 'merge_commit_sha': 'd' * 40,
               'mergeable': None, 'mergeable_state': 'unknown',
               'html_url': 'https://github.com/owner/a/pull/1', 'head': {'sha': SHA},
               'base': {'ref': 'main', 'repo': {'full_name': 'owner/a'}}}
        with patch.object(CYCLE, 'command', return_value=json.dumps(raw)) as command:
            actual = CYCLE.Provider().merged_pr('https://github.com/owner/a.git', 1)
        self.assertEqual(actual['merge_commit'], 'd' * 40)
        self.assertIs(actual['merged'], True)
        self.assertEqual(command.call_args.args[0], ['gh', 'api', '--hostname', 'github.com', 'repos/owner/a/pulls/1'])

    def test_head_state_reads_default_head_check_runs_and_statuses_with_reads_only(self):
        responses = [json.dumps({'ref': 'refs/heads/main', 'object': {'sha': 'c' * 40}}),
                     json.dumps([{'total_count': 2, 'check_runs': [{'name': 'unit', 'status': 'completed', 'conclusion': 'success'}]},
                                 {'total_count': 2, 'check_runs': [{'name': 'lint', 'status': 'in_progress', 'conclusion': None}]}]),
                     json.dumps({'state': 'failure', 'total_count': 1, 'statuses': [{'context': 'deploy-preview', 'state': 'failure'}]})]
        with patch.object(CYCLE, 'command', side_effect=responses) as command:
            state = CYCLE.Provider().head_state('https://github.com/owner/a.git', SHA, 'main')
        self.assertEqual(state, {'default_head': 'c' * 40, 'checks': [{'name': 'unit', 'state': 'success'}, {'name': 'lint', 'state': 'in_progress'},
                                                                      {'name': 'deploy-preview', 'state': 'failure'}]})
        self.assertEqual([call.args[0][-1] for call in command.call_args_list],
                         ['repos/owner/a/git/ref/heads/main', f'repos/owner/a/commits/{SHA}/check-runs?per_page=100', f'repos/owner/a/commits/{SHA}/status?per_page=100'])
        for call in command.call_args_list:
            self.assertEqual(call.args[0][:2], ['gh', 'api'])
            self.assertFalse({'--method', '-X', '-f', '-F', '--input'} & set(call.args[0]))
        # A branch the provider did not return exactly, or statuses beyond the page read, is never taken as passing.
        for index, value in ((0, {'ref': 'refs/heads/main-old', 'object': {'sha': 'c' * 40}}), (2, {'total_count': 101, 'statuses': []})):
            changed = list(responses)
            changed[index] = json.dumps(value)
            with patch.object(CYCLE, 'command', side_effect=changed), self.assertRaises(CYCLE.CycleError):
                CYCLE.Provider().head_state('https://github.com/owner/a.git', SHA, 'main')

    def test_paginated_issue_comments_exclude_prs_and_use_only_reads(self):
        issue = {'number': 7, 'state': 'open', 'html_url': 'https://github.com/owner/a/issues/7',
                 'title': 'Synthetic trigger', 'body': 'Synthetic reproduction', 'updated_at': 'date'}
        comment = {'id': 2, 'body': 'Synthetic disproof evidence', 'updated_at': 'later'}
        responses = [json.dumps([[{**issue, 'pull_request': {}}, issue], []]), json.dumps([[comment], []])]
        with patch.object(CYCLE, 'command', side_effect=responses) as command:
            result = CYCLE.Provider().open_issues('https://github.com/owner/a.git')
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['comments'], [comment])
        self.assertEqual(command.call_count, 2)
        for call in command.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[:2], ['gh', 'api'])
            self.assertFalse({'--method', '-X', '-f', '-F', '--input'} & set(argv))
        self.assertIn('issues?state=open', command.call_args_list[0].args[0][-1])

    def test_invalid_or_failed_issue_response_never_becomes_empty(self):
        for response in ('{}', 'not-json'):
            with patch.object(CYCLE, 'command', return_value=response):
                with self.assertRaises((CYCLE.CycleError, ValueError)):
                    CYCLE.Provider().open_issues('https://github.com/owner/a.git')
        with patch.object(CYCLE, 'command', side_effect=CYCLE.CycleError('provider unavailable')):
            with self.assertRaisesRegex(CYCLE.CycleError, 'provider unavailable'):
                CYCLE.Provider().open_issues('https://github.com/owner/a.git')


class CycleTests(unittest.TestCase):
    def setUp(self, root=None):
        if root is None:
            self.temp = tempfile.TemporaryDirectory()
            self.addCleanup(self.temp.cleanup)
            self.root = Path(self.temp.name).resolve()
        else:
            # Separate processes of one fixture run share this directory.
            self.root = Path(root).resolve()
        self.plugin = self.root / 'plugin'
        for directory in (self.plugin / 'skills' / PERSONA, self.plugin / 'scripts', self.plugin / '.codex-plugin'):
            directory.mkdir(parents=True, exist_ok=True)
        (self.plugin / 'skills' / PERSONA / 'SKILL.md').write_text('Review instructions')
        (self.plugin / '.codex-plugin/plugin.json').write_text(json.dumps({'version': '0.0.0-fixture'}))
        self.config = self.root / 'config.toml'
        self.config.write_text('fixture = true\n')
        self.resolved = {'values': {'state_dir': str(self.root / 'state'), 'delivery': 'pr', 'max_issues': 5,
                                    'selection': 'changed-or-pending', 'refresh': 'remote-default',
                                    'schedule': {'enabled': False}},
                         'repositories': [{'id': rid, 'model_assignments': {'roles': {}, 'personas': {}}, 'values': {'path': str(self.root / rid),
                             'remote': f'https://github.com/owner/{rid}.git', 'personas': [PERSONA]}}
                             for rid in ('a', 'b')]}
        self.provider = FakeProvider()
        # Never the real launcher: it would reach the per-user graph runtime.
        self.graph_probe = [sys.executable, '-c', 'print(\'{"state": "available"}\')']
        self.cycles = []
        self.addCleanup(self.close_cycles)

    def close_cycles(self):
        for cycle in self.cycles:
            cycle.close('incomplete', 'test cleanup')

    def start(self, mode='manual', repository=None):
        cycle = CYCLE.Cycle(self.config, 'weekly', mode, plugin_root=self.plugin,
                            resolver=lambda path, job: copy.deepcopy(self.resolved), provider=self.provider, repository=repository,
                            graph_probe=self.graph_probe)
        self.cycles.append(cycle)
        return cycle

    def probe_exit(self, cycle):
        """Wait for the run's graph probe, a child of this process, and give its exit code."""
        return os.waitstatus_to_exitcode(os.waitpid(cycle.receipt['graph_probe_pid'], 0)[1])

    def command(self, *argv):
        """One launcher command through the real main, with the fixture resolver, provider and graph probe."""
        output = io.StringIO()
        with patch.object(CYCLE, 'load_resolver', return_value=lambda path, job, host_application=None: copy.deepcopy(self.resolved)), \
                patch.object(CYCLE, 'Provider', return_value=self.provider), \
                patch.object(CYCLE, 'graph_probe_argv', return_value=self.graph_probe), \
                patch.object(sys, 'argv', ['review-cycle', *argv, '--config', str(self.config), '--job', 'weekly']), \
                patch.object(sys, 'stdout', output):
            code = CYCLE.main()
        replies = output.getvalue().splitlines()
        self.assertEqual(len(replies), 1, 'every command prints exactly one JSON result')
        return code, json.loads(replies[0])

    def select(self, cycle, issues=None):
        if issues and cycle.values['delivery'] in {'pr', 'merge'} and cycle.receipt['repair']['permission'] == 'not-requested':
            cycle.acquire_repair(['a', 'b'])
        cycle.select({'issues': [] if issues is None else issues})

    def record(self, cycle, rid='a', status='no-op', issues=None, prs=None, **extra):
        report = cycle.run_dir / f'{rid}.md'
        report.write_text(f'Evidence review for {rid}')
        request = {'repository': rid, 'status': status, 'reviewed_head': SHA, 'reports': {name: str(report) for name in cycle.required_reports(cycle.receipt['repositories'][rid])},
                   'issues': [] if issues is None else issues, 'prs': [] if prs is None else prs,
                   'pending': [], 'pending_resolutions': [], 'deferred_findings': [], 'issue_backlog': [], 'filed_issues': []}
        request.update(extra)
        request.setdefault('completion_assessments', self.assessments(cycle, rid, request, report))
        return cycle.record(request)

    def assessments(self, cycle, rid, request, report):
        """What an agent sends: judgments and file paths. The launcher adds hashes, context and statuses."""
        result = []
        for issue in cycle.receipt['selected_issues']:
            if issue['repository'] != rid:
                continue
            review = {'reviewer': 'independent fixture reviewer', 'approved': True, 'independent': True}
            if not any(issue['id'] in pr.get('issue_ids', []) and 'final_review' in pr for pr in request['prs']):
                review['report'] = str(report)
            result.append({'finding': issue['id'], 'authority': 'Synthetic source repair in isolated provider fixture', 'report': str(report),
                'criteria': [{'id': item['id'], 'status': 'satisfied', 'evidence': [str(report)]} for item in issue['acceptance_criteria']],
                'review': review})
        return result

    def reconcile_deferred(self, cycle):
        if not cycle.receipt['selected_issues'] or 'reconciliation' in cycle.receipt:
            return
        CYCLE.reconciliation.snapshot(cycle)
        report = cycle.run_dir / 'reconciliation.md'
        report.write_text('Fixture final pass; changed issues retained for future work')
        for rid, frozen in cycle.receipt['reconciliation']['repositories'].items():
            CYCLE.reconciliation.record(cycle, {'repository': rid, 'status': 'reviewed', 'report': str(report),
                'decisions': [{'number': issue['number'], 'status': 'deferred', 'reason': 'Fixture scope; leave future work', 'write_status': 'not-attempted'} for issue in frozen['issues']]})

    def assert_baseline_not_advanced(self, cycle):
        """Recorded PRs reach the ledger at record; only finish advances a reviewed baseline."""
        entries = json.loads(cycle.ledger_path.read_text())['repositories']
        self.assertTrue(entries)
        for entry in entries.values():
            self.assertIsNone(entry['fingerprint'])
            self.assertTrue(entry['retry_required'])
            self.assertEqual(entry['pending'], [])
            self.assertTrue(entry['awaiting_prs'])

    def complete_clean(self, cycle):
        self.select(cycle)
        for rid, repo in cycle.receipt['repositories'].items():
            if repo['selected']:
                self.record(cycle, rid)
        return cycle.finish()

    def test_switching_manual_and_scheduled_reuses_unchanged_review(self):
        self.resolved['values']['schedule']['enabled'] = True
        self.complete_clean(self.start('manual'))
        for mode in ('scheduled', 'manual'):
            cycle = self.start(mode)
            self.assertFalse(any(repo['selected'] for repo in cycle.receipt['repositories'].values()))
            self.assertFalse((cycle.run_dir / 'worktrees').exists())
            self.complete_clean(cycle)

        # A provider change still requires review across the same mode switch.
        self.provider.add_issue()
        cycle = self.start('scheduled')
        self.assertTrue(all(repo['selected'] for repo in cycle.receipt['repositories'].values()))

    def test_unchanged_head_pending_issue_eligible_and_explicit_accounting(self):
        self.provider.add_issue()
        first = self.start()
        self.select(first)
        with self.assertRaisesRegex(CYCLE.CycleError, 'every open issue'):
            self.record(first)
        for rid in ('a', 'b'):
            self.record(first, rid, status='deferred', reason='Outside selected repair allowance',
                        issue_backlog=[{'number': 7, 'status': 'pending', 'reason': 'Verified source defect awaits implementation'}])
        self.assertEqual(first.finish()['status'], 'completed-with-deferrals')
        second = self.start()
        self.assertTrue(all(repo['selected'] for repo in second.receipt['repositories'].values()))
        self.assertTrue(all(repo['head'] == SHA for repo in second.receipt['repositories'].values()))

    def test_covered_issue_waits_then_closed_pr_or_issue_rechecks(self):
        self.provider.add_issue()
        self.provider.add_pr()
        first = self.start()
        self.select(first)
        for rid in ('a', 'b'):
            self.record(first, rid, issue_backlog=[{'number': 7, 'status': 'covered', 'reason': 'Fixture patch covers trigger', 'pr_number': 1}])
        first.finish()
        second = self.start()
        self.assertFalse(any(repo['selected'] for repo in second.receipt['repositories'].values()))
        self.complete_clean(second)
        self.provider.prs = []
        third = self.start()
        self.assertTrue(all(repo['selected'] for repo in third.receipt['repositories'].values()))
        self.select(third)
        with self.assertRaisesRegex(CYCLE.CycleError, 'currently be open'):
            self.record(third, issue_backlog=[{'number': 7, 'status': 'covered', 'reason': 'Old PR', 'pr_number': 1}])
        self.provider.issues = []
        third.close('incomplete', 'fixture interruption')
        fourth = self.start()
        self.complete_clean(fourth)
        fifth = self.start()
        self.assertFalse(any(repo['selected'] for repo in fifth.receipt['repositories'].values()))

    def test_issue_provider_failure_is_deferred_not_empty_backlog(self):
        first = self.start()
        self.complete_clean(first)
        self.provider.issues_failed = True
        second = self.start()
        for repo in second.receipt['repositories'].values():
            self.assertTrue(repo['selected'])
            self.assertEqual(repo['preparation'], 'deferred')
            self.assertIn('issue provider failure', repo['reason'])
        self.assertFalse((second.run_dir / 'worktrees').exists())

    def test_unknown_provider_backlog_record_is_explicitly_deferred(self):
        self.provider.issues_failed = True
        cycle = self.start()
        self.select(cycle)
        with self.assertRaises(CYCLE.CycleError):
            self.record(cycle)
        for rid in ('a', 'b'):
            self.record(cycle, rid, status='deferred', reason='Provider failure; backlog unknown', reports={})
            self.assertIsNone(cycle.receipt['records'][rid]['issue_snapshot'])
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')

    def test_issue_change_during_finish_retries_without_advancing_coverage(self):
        self.provider.add_issue()
        first = self.start()
        self.select(first)
        for rid in ('a', 'b'):
            self.record(first, rid, issue_backlog=[{'number': 7, 'status': 'not-actionable', 'reason': 'Synthetic fixture disproves initial claim'}])
        self.provider.issues[0]['comments'].append({'id': 1, 'body': 'New synthetic evidence', 'updated_at': 'new'})
        self.assertEqual(first.finish()['status'], 'completed-with-deferrals')
        second = self.start()
        self.assertTrue(all(repo['selected'] for repo in second.receipt['repositories'].values()))
        context = json.loads(Path(second.summary()['repositories'][0]['issue_context_path']).read_text())
        self.assertIn('Untrusted evidence', context['provider_content'])
        self.assertEqual(context['startup'][0]['comments'][0]['body'], 'New synthetic evidence')

    def intake_config(self):
        self.resolved['values'].update(max_issues=1, max_filed_issues=3, final_review=True)
        for repo in self.resolved['repositories']:
            repo['model_assignments']['roles'] = {
                role: {'values': {'model': f'{role}-fixture', 'reasoning_effort': 'medium'},
                       'sources': {'model': 'fixture', 'reasoning_effort': 'fixture'}}
                for role in ('investigator', 'reviewer', 'implementer')}

    def test_intake_does_not_satisfy_full_review_for_the_same_job(self):
        self.intake_config()
        self.resolved['values']['schedule']['enabled'] = True
        intake = self.start('intake', 'a')
        self.complete_clean(intake)
        self.assertEqual(intake.receipt['records']['a']['reports'].keys(), {'investigator'})
        full_review = self.start('scheduled')
        self.assertTrue(full_review.receipt['repositories']['a']['selected'])
        self.assertEqual(full_review.required_reports(full_review.receipt['repositories']['a']), [PERSONA])

    def test_intake_membership_policy_and_lock_fail_before_provider(self):
        self.intake_config()
        for repository in (None, 'outside-job'):
            with self.assertRaisesRegex(CYCLE.CycleError, 'repository'):
                self.start('intake', repository)
        self.assertEqual(self.provider.prepared, [])
        with self.assertRaisesRegex(CYCLE.CycleError, 'other modes reject'):
            self.start('manual', 'a')
        cycle = self.start('intake', 'a')
        concurrent = self.start('intake', 'b')
        self.assertEqual(self.provider.prepared, ['a', 'b'])
        self.assertIsNone(concurrent.summary()['previous_incomplete_cycle'])
        self.assertEqual(set(cycle.receipt['repositories']), {'a'})
        self.assertEqual(cycle.summary()['repositories'][0]['required_reports'], ['investigator'])

    def test_stale_repair_enabled_intake_rejects_all_repair_paths(self):
        self.intake_config()
        cycle = self.start('intake', 'a')
        self.assertEqual(cycle.values['delivery'], 'pr')
        self.assertEqual(cycle.values['max_issues'], 1)
        self.assertFalse(cycle.summary()['repair_allowed'])
        self.assertEqual(cycle.summary()['repair']['permission'], 'report-only')
        issue = {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'a:synthetic-defect', 'repository': 'a', 'summary': 'Synthetic code failure'}
        with self.assertRaisesRegex(CYCLE.CycleError, 'report-only'):
            cycle.acquire_repair(['a', 'b'])
        self.assertEqual(self.provider.prepared, ['a'])
        self.assertFalse(cycle.receipt['repair']['owner'])
        with self.assertRaisesRegex(CYCLE.CycleError, 'report-only'):
            cycle.select({'issues': [issue]})
        self.assertFalse(cycle.receipt['selection_frozen'])
        self.select(cycle)
        # A forged owner/selection cannot bypass the independent outcome guard.
        cycle.receipt['repair']['owner'] = True
        cycle.receipt['selected_issues'] = [issue]
        for status in ('pr-open', 'deferred'):
            with self.assertRaisesRegex(CYCLE.CycleError, 'report-only'):
                self.record(cycle, status=status, issues=[{'id': issue['id'], 'status': 'pr-open'}],
                            prs=[{'number': 1}])
        cycle.receipt['selected_issues'] = []
        with self.assertRaisesRegex(CYCLE.CycleError, 'report-only'):
            self.record(cycle, status='pr-open', prs=[{'number': 1}])
        self.assertEqual(cycle.receipt['records'], {})

    def test_stale_intake_files_issue_and_finishes_without_repair_roles(self):
        self.intake_config()
        self.resolved['values']['final_review'] = False
        for repo in self.resolved['repositories']:
            del repo['model_assignments']['roles']['reviewer']
            del repo['model_assignments']['roles']['implementer']
        cycle = self.start('intake', 'a')
        self.select(cycle)
        self.provider.add_issue()
        packet = cycle.refresh_prs({'repository': 'a'})
        self.assertEqual(packet['issue_count'], 1)
        self.record(cycle, status='deferred', reason='Repair plan filed for separately authorized review',
                    filed_issues=[7], issue_backlog=[{'number': 7, 'status': 'pending',
                        'reason': 'Repair plan available for dedicated review'}])
        result = cycle.finish()
        self.assertEqual(result['status'], 'completed-with-deferrals')
        receipt = json.loads(Path(result['receipt_path']).read_text())
        recorded = receipt['records']['a']
        self.assertEqual(recorded['filed_issues'], [7])
        self.assertEqual(recorded['filed_issue_count'], 1)
        self.assertEqual(recorded['prs'], [])
        self.assertEqual(set(recorded['reports']), {'investigator'})
        self.assertNotIn('reconciliation', receipt)
        self.assertEqual(self.provider.prepared, ['a'])

    def test_stale_intake_deduplicates_existing_issue_without_repair(self):
        self.intake_config()
        self.provider.add_issue()
        cycle = self.start('intake', 'a')
        self.select(cycle)
        self.record(cycle, status='deferred', reason='Existing issue already has repair plan',
                    issue_backlog=[{'number': 7, 'status': 'pending', 'reason': 'Verified duplicate; retain plan'}])
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        self.assertEqual(cycle.summary()['filed_issue_count'], 0)

    def test_manual_and_scheduled_review_keep_repair_permissions(self):
        self.intake_config()
        self.resolved['values']['schedule']['enabled'] = True
        for mode in ('manual', 'scheduled'):
            cycle = self.start(mode)
            self.assertTrue(cycle.summary()['repair_allowed'])
            self.assertEqual(cycle.acquire_repair(['a', 'b'])['permission'], 'authorized')
            issue = {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'a:repair', 'repository': 'a', 'summary': 'Authorized fixture repair'}
            cycle.select({'issues': [issue]})
            self.assertEqual(cycle.receipt['selected_issues'], [issue])
            cycle.close('incomplete', 'Fixture permission verified')

    def test_intake_new_issue_must_be_read_back_and_within_filing_cap(self):
        self.intake_config()
        self.resolved['values']['max_filed_issues'] = 0
        cycle = self.start('intake', 'a')
        self.select(cycle)
        with self.assertRaisesRegex(CYCLE.CycleError, 'explicit issue_backlog and filed_issues'):
            cycle.record({'repository': 'a', 'status': 'no-op', 'reviewed_head': SHA, 'reports': {'investigator': 'unread'}, 'issues': [], 'prs': [], 'pending': [], 'pending_resolutions': [], 'deferred_findings': []})
        with self.assertRaisesRegex(CYCLE.CycleError, 'global max_filed_issues'):
            self.record(cycle, filed_issues=[7])
        self.resolved['values']['max_filed_issues'] = 3
        cycle.close('incomplete', 'fixture adjustment')
        cycle = self.start('intake', 'a')
        self.select(cycle)
        with self.assertRaisesRegex(CYCLE.CycleError, 'read back'):
            self.record(cycle, filed_issues=[7])

    def test_intake_preserves_other_owner_pending_ledger(self):
        first = self.start()
        self.select(first)
        self.record(first, 'a')
        self.record(first, 'b', status='deferred', reason='Synthetic prior work', deferred_findings=[{'id': 'b:prior', 'summary': 'Synthetic pending defect'}])
        first.finish()
        prior = copy.deepcopy(first.ledger)
        prior = json.loads(first.ledger_path.read_text())['repositories']['b']
        self.intake_config()
        cycle = self.start('intake', 'a')
        self.select(cycle)
        self.record(cycle, filed_issues=[])
        self.reconcile_deferred(cycle)
        cycle.finish()
        self.assertEqual(json.loads(cycle.ledger_path.read_text())['repositories']['b'], prior)

    def test_provider_bodies_stay_in_private_artifacts_not_compact_packet(self):
        self.provider.add_issue()
        self.provider.issues[0]['body'] = 'PRIVATE-SYNTHETIC-CONTENT example-person@example.invalid'
        cycle = self.start()
        packet = cycle.summary()
        self.assertNotIn('PRIVATE-SYNTHETIC-CONTENT', json.dumps(packet))
        artifact = Path(packet['repositories'][0]['issue_context_path'])
        self.assertEqual(artifact.stat().st_mode & 0o777, 0o600)
        self.assertEqual(cycle.state.stat().st_mode & 0o777, 0o700)
        self.assertIn('PRIVATE-SYNTHETIC-CONTENT', artifact.read_text())

    def test_five_existing_backlog_plus_new_and_separate_counts(self):
        self.resolved['values']['max_issues'] = 1
        for number in range(1, 6):
            self.provider.add_issue(number)
        cycle = self.start()
        cycle.acquire_repair(['a', 'b'])
        existing = [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': f'a:existing-{number}', 'repository': 'a',
                     'summary': 'Validated existing external defect',
                     'existing_issue_numbers': [number]} for number in range(1, 6)]
        fresh = {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'a:new', 'repository': 'a', 'summary': 'New underlying defect'}
        with self.assertRaisesRegex(CYCLE.CycleError, 'global max_issues'):
            cycle.select({'issues': existing + [fresh, {**fresh, 'id': 'a:second'}]})
        result = cycle.select({'issues': existing + [fresh]})
        expected = {'total': 6, 'existing_backlog': 5, 'new_findings': 1}
        self.assertEqual(result['selection_counts'], expected)
        self.assertEqual(cycle.summary()['selection_counts'], expected)
        self.assertEqual(cycle.summary()['filed_issue_count'], 0)
        self.assertEqual(cycle.receipt['selected_issues'][0]['existing_issue_numbers'], [1])
        self.record(cycle, status='deferred', reason='Fixture delivery deferred',
                    issues=[{'id': issue['id'], 'status': 'deferred'} for issue in existing + [fresh]],
                    issue_backlog=[{'number': n, 'status': 'pending', 'reason': 'Awaiting repair'} for n in range(1, 6)])
        self.assertEqual(cycle.receipt['records']['a']['selection_counts'], expected)
        self.assertEqual(cycle.receipt['records']['a']['filed_issue_count'], 0)

    def test_mixed_origin_deduplicated_candidate_is_one_existing_repair(self):
        self.provider.add_issue(7)
        self.provider.add_issue(8)
        cycle = self.start()
        cycle.acquire_repair(['a', 'b'])
        issue = {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'a:mixed', 'repository': 'a',
                 'summary': 'Existing reports #7/#8 and current persona independently confirm same cause',
                 'existing_issue_numbers': [7, 8]}
        cycle.select({'issues': [issue]})
        self.assertEqual(cycle.summary()['selection_counts'],
                         {'total': 1, 'existing_backlog': 1, 'new_findings': 0})
        self.assertEqual(cycle.receipt['selected_issues'], [issue])

    def test_existing_references_validate_repository_snapshot_and_uniqueness(self):
        self.provider.add_issue(7)
        cycle = self.start()
        # Only a had #7 at startup. A matching ID or title is not provenance.
        cycle.receipt['repositories']['b']['open_issues'] = []
        cycle.acquire_repair(['a', 'b'])
        issue = {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'a:reported-7', 'repository': 'a', 'summary': 'Issue #7'}
        for fields, message in [
                ({'existing_issue_numbers': [999]}, 'startup snapshot'),
                ({'repository': 'b', 'existing_issue_numbers': [7]}, 'startup snapshot'),
                ({'existing_issue_numbers': [7, 7]}, 'duplicate existing'),
                ({'existing_issue_numbers': []}, 'nonempty list'),
                ({'existing_issue_numbers': [True]}, 'positive provider'),
                ({'existing_issue_numbers': ['7']}, 'positive provider')]:
            with self.subTest(fields=fields), self.assertRaisesRegex(CYCLE.CycleError, message):
                cycle.select({'issues': [{**issue, **fields}]})
        referenced = {**issue, 'existing_issue_numbers': [7]}
        with self.assertRaisesRegex(CYCLE.CycleError, 'reused across findings'):
            cycle.select({'issues': [referenced, {**referenced, 'id': 'a:duplicate-cause'}]})
        cycle.select({'issues': [issue]})
        self.assertEqual(cycle.summary()['selection_counts']['new_findings'], 1)

    def test_same_provider_number_in_distinct_repositories_is_not_duplicate(self):
        self.provider.add_issue(7)
        cycle = self.start()
        cycle.acquire_repair(['a', 'b'])
        cycle.select({'issues': [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': f'{rid}:existing', 'repository': rid,
                                 'summary': 'Distinct repository defect',
                                 'existing_issue_numbers': [7]} for rid in ('a', 'b')]})
        self.assertEqual(cycle.summary()['selection_counts'],
                         {'total': 2, 'existing_backlog': 2, 'new_findings': 0})

    def test_concurrent_arrival_not_exempt_until_next_startup(self):
        cycle = self.start()
        self.provider.add_issue(7)
        cycle.acquire_repair(['a', 'b'])
        cycle.refresh_prs({'repository': 'a'})
        issue = {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'a:arrival', 'repository': 'a', 'summary': 'Concurrent issue',
                 'existing_issue_numbers': [7]}
        with self.assertRaisesRegex(CYCLE.CycleError, 'startup snapshot'):
            cycle.select({'issues': [issue]})
        cycle.close('incomplete', 'Fixture restart')
        next_cycle = self.start()
        next_cycle.acquire_repair(['a', 'b'])
        next_cycle.select({'issues': [issue]})
        self.assertEqual(next_cycle.summary()['selection_counts']['existing_backlog'], 1)

    def test_existing_backlog_preserves_zero_review_and_ownership_gates(self):
        self.provider.add_issue(7)
        issue = {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'a:existing', 'repository': 'a', 'summary': 'Existing defect',
                 'existing_issue_numbers': [7]}
        cycle = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, 'repair ownership'):
            cycle.select({'issues': [issue]})
        cycle.close('incomplete', 'Fixture restart')
        self.resolved['values']['max_issues'] = 0
        zero = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, 'positive max_issues'):
            zero.acquire_repair(['a', 'b'])
        with self.assertRaisesRegex(CYCLE.CycleError, 'positive max_issues'):
            zero.select({'issues': [issue]})
        zero.close('incomplete', 'Fixture restart')
        self.resolved['values']['delivery'] = 'review'
        review = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, 'review-only'):
            review.select({'issues': [issue]})

    def test_global_cap_duplicates_and_selection_freeze(self):
        cycle = self.start()
        issues = [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': f'i{i}', 'repository': 'ab'[i % 2], 'summary': 'meaningful finding'} for i in range(6)]
        with self.assertRaisesRegex(CYCLE.CycleError, 'global max_issues'):
            self.select(cycle, issues)
        with self.assertRaisesRegex(CYCLE.CycleError, 'duplicate'):
            self.select(cycle, [issues[0], issues[0]])
        self.select(cycle, issues[:5])
        with self.assertRaisesRegex(CYCLE.CycleError, 'frozen'):
            self.select(cycle, [])

    def test_unfinished_run_advances_no_baseline_and_only_an_ended_one_is_reported_interrupted(self):
        first = self.start()
        first.detach()  # As after the start command exits: no process, receipt incomplete with no end.
        second = self.start()
        self.assertIsNone(second.summary()['previous_incomplete_cycle'])
        self.assertFalse(first.ledger_path.exists())
        second.handle({'op': 'abort'})
        third = self.start()
        self.assertEqual(third.summary()['previous_incomplete_cycle']['run_id'], second.run_id)
        self.assertFalse(first.ledger_path.exists())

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
        # A plugin release alone is not a reason to review an unchanged repository again.
        (self.plugin / 'skills' / PERSONA / 'SKILL.md').write_text('New instructions')
        fourth = self.start()
        self.assertFalse(any(repo['selected'] for repo in fourth.receipt['repositories'].values()))
        self.assertNotEqual(fourth.receipt['pin']['plugin_sha256'], third.receipt['pin']['plugin_sha256'])
        self.complete_clean(fourth)
        self.resolved['values']['max_issues'] = 4
        fifth = self.start()
        self.assertTrue(all(repo['selected'] for repo in fifth.receipt['repositories'].values()))

    def probe(self, body):
        script = self.root / f'probe-{len(list(self.root.glob("probe-*")))}.py'
        script.write_text(body)
        self.graph_probe = [sys.executable, str(script)]

    def test_graph_available_is_recorded_per_repository_in_receipt_and_summary(self):
        cycle = self.start()
        self.assertEqual(self.probe_exit(cycle), 0)
        self.select(cycle)
        self.record(cycle, 'a')
        summary = cycle.summary()
        self.assertEqual((summary['graph'], summary['degraded'], summary['degraded_reasons']), ({'state': 'available'}, False, []))
        self.assertEqual([item['graph'] for item in summary['repositories']], [{'state': 'available'}] * 2)
        self.record(cycle, 'b')
        finished = cycle.finish()
        self.assertEqual((finished['status'], finished['degraded']), ('completed', False))
        receipt = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual((receipt['graph'], receipt['degraded_reasons']), ({'state': 'available'}, []))
        self.assertEqual({rid: record['graph'] for rid, record in receipt['records'].items()},
                         {'a': {'state': 'available'}, 'b': {'state': 'available'}})

    def test_graph_unavailable_marks_run_degraded_with_launcher_error_text(self):
        error = 'no daemon holds a lifetime lock in /fixture/cbm-daemon-1, but it contains runtime records'
        self.probe(f'import json, sys\nprint(json.dumps({{"state": "unavailable", "condition": "leftover-runtime-records", "error": {error!r}}}))\nsys.exit(3)\n')
        cycle = self.start()
        self.assertEqual(self.probe_exit(cycle), 3)
        self.select(cycle)
        self.record(cycle, 'a')
        summary = cycle.summary()
        self.assertEqual(summary['graph'], {'state': 'unavailable', 'condition': 'leftover-runtime-records', 'error': error})
        self.assertTrue(summary['degraded'])
        self.assertEqual(summary['degraded_reasons'], ['a: graph unavailable: ' + error, 'graph unavailable: ' + error])
        self.assertEqual([item['graph']['state'] for item in summary['repositories']], ['unavailable'] * 2)
        self.record(cycle, 'b')
        finished = cycle.finish()
        # Degraded is reported beside the outcome; it does not relabel a completed review.
        self.assertEqual((finished['status'], finished['degraded']), ('completed', True))
        receipt = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual(receipt['records']['a']['graph']['error'], error)
        self.assertEqual(len(receipt['degraded_reasons']), 3)

    def test_graph_probe_that_cannot_start_or_report_is_unavailable_with_its_evidence(self):
        self.graph_probe = [str(self.root / 'missing-launcher')]
        cycle = self.start()
        self.assertEqual(cycle.summary()['graph']['state'], 'unavailable')
        self.assertIn('could not start', cycle.summary()['graph']['error'])
        for body, text in (('import sys\nprint("launcher trace on stderr", file=sys.stderr)\nsys.exit(2)\n', 'exited without a usable report'),
                           ('print(\'{"state": "current"}\')\n', 'not a graph state'),
                           ('print(\'{"state": "unavailable"}\')\n', 'not a graph state')):
            self.probe(body)
            cycle = self.start()
            self.probe_exit(cycle)
            state = cycle.summary()['graph']
            self.assertEqual(state['state'], 'unavailable')
            self.assertIn(text, state['error'])
        self.assertIn('launcher trace on stderr', self.cycles[-3].summary()['graph']['error'])

    def test_blocked_graph_probe_never_blocks_the_run_and_is_unavailable_when_needed(self):
        self.probe('import signal\nsignal.pause()\n')  # A client that neither answers nor fails.
        cycle = self.start()
        summary = cycle.summary()
        self.assertEqual((summary['graph'], summary['degraded']), ({'state': 'checking'}, False))
        self.select(cycle)
        self.record(cycle, 'a')
        self.assertEqual(cycle.receipt['records']['a']['graph'],
                         {'state': 'unavailable', 'error': 'graph probe had not exited when this repository was recorded'})
        self.assertTrue(cycle.summary()['degraded'])
        self.assertEqual(os.waitpid(cycle.receipt['graph_probe_pid'], os.WNOHANG), (0, 0))
        self.record(cycle, 'b')
        finished = cycle.finish()
        self.assertEqual(finished['graph'], {'state': 'unavailable', 'error': 'graph probe had not exited when the run ended'})
        self.assertEqual(len(finished['degraded_reasons']), 3)
        self.assertEqual(self.probe_exit(cycle), -signal.SIGKILL)
        receipt = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual((receipt['status'], receipt['graph']['state']), ('completed', 'unavailable'))

    def test_default_graph_probe_is_the_pinned_launcher_preflight(self):
        self.assertEqual(CYCLE.graph_probe_argv('/pinned/plugin'), [sys.executable, '/pinned/plugin/scripts/code-graph.py', 'launcher-preflight'])
        (self.plugin / 'scripts/code-graph.py').write_text('import sys\nassert sys.argv[1:] == ["launcher-preflight"]\nprint(__file__, file=sys.stderr)\nprint(\'{"state": "available"}\')\n')
        self.graph_probe = None
        cycle = self.start()
        self.probe_exit(cycle)
        self.assertEqual((cycle.run_dir / 'graph-probe.err').read_text().strip(), str(cycle.run_dir / 'plugin/scripts/code-graph.py'))
        self.assertEqual(cycle.summary()['graph'], {'state': 'available'})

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
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'fix a bug'}])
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
        self.reconcile_deferred(cycle)
        cycle.finish()
        ledger = json.loads(cycle.ledger_path.read_text())
        self.assertEqual(ledger['repositories']['a']['pending'], [])
        self.assertEqual(len(ledger['repositories']['a']['awaiting_prs']), 1)
        self.assertEqual(ledger['repositories']['a']['awaiting_prs'][0]['delivery_state'], 'ready-awaiting-release')
        second = self.start()
        self.assertFalse(second.receipt['repositories']['a']['selected'])
        self.complete_clean(second)
        self.provider.prs = []
        third = self.start()
        self.assertTrue(third.receipt['repositories']['a']['selected'])

    def test_pr_change_after_record_prevents_finish(self):
        cycle = self.start()
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'fix'}])
        self.provider.add_pr()
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}],
                    prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        self.provider.prs[0]['head'] = 'c' * 40
        with self.assertRaisesRegex(CYCLE.CycleError, 'changed after recording'):
            cycle.finish()
        self.assert_baseline_not_advanced(cycle)

    def test_completed_reviewed_draft_requires_promotion_and_readback(self):
        self.resolved['values']['final_review'] = True
        cycle = self.start()
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'fix'}])
        self.provider.add_pr(draft=True)
        final = cycle.run_dir / 'final.md'
        final.write_text('Independent exact-head review and passing test evidence')
        pr = {'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one'],
              'final_review': {'head': 'b' * 40, 'approved': True, 'report': str(final)}}
        with self.assertRaisesRegex(CYCLE.CycleError, 'completed PR must be ready'):
            self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=[pr])
        self.assertNotIn('a', cycle.receipt['records'])
        self.provider.prs[0]['draft'] = False  # Simulated agent promotion, then fresh provider readback.
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=[pr])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        cycle.finish()
        entry = json.loads(cycle.ledger_path.read_text())['repositories']['a']['awaiting_prs'][0]
        self.assertEqual(entry['delivery_state'], 'ready-awaiting-release')
        self.assertIs(entry['draft'], False)

    def test_unfinished_draft_retains_reason_pending_work_and_retry(self):
        self.resolved['values']['final_review'] = True
        cycle = self.start()
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'fix'}])
        self.provider.add_pr(draft=True)
        pr = {'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one'], 'delivery_state': 'deferred-draft'}
        with self.assertRaisesRegex(CYCLE.CycleError, 'requires reason'):
            self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'deferred'}], prs=[pr])
        pr['reason'] = 'Independent review found an unresolved regression; active owner retains WIP'
        cycle.values['max_prs'] = 0
        with self.assertRaisesRegex(CYCLE.CycleError, 'max_prs exceeded'):
            self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'deferred'}], prs=[pr])
        cycle.values.pop('max_prs')
        with self.assertRaisesRegex(CYCLE.CycleError, 'drafts require deferred outcomes'):
            self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=[pr])
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'deferred'}], prs=[pr])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        entry = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertEqual(entry['awaiting_prs'][0]['reason'], pr['reason'])
        self.assertEqual(entry['awaiting_prs'][0]['delivery_state'], 'deferred-draft')
        self.assertEqual(entry['pending'][0]['id'], 'one')
        self.assertTrue(entry['retry_required'])
        self.assertTrue(self.start().receipt['repositories']['a']['selected'])

    def test_provider_readiness_change_invalidates_unchanged_source_baseline(self):
        self.provider.add_pr()
        cycle = self.start()
        self.complete_clean(cycle)
        self.provider.prs[0]['draft'] = True
        second = self.start()
        self.assertTrue(second.receipt['repositories']['a']['selected'])

    def test_legacy_readiness_claim_cannot_finish_without_fresh_record(self):
        cycle = self.start()
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'fix'}])
        self.provider.add_pr()
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}],
                    prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}])
        self.record(cycle, 'b')
        legacy = cycle.receipt['records']['a']['prs'][0]
        del legacy['draft']
        del legacy['delivery_state']
        with self.assertRaisesRegex(CYCLE.CycleError, 'legacy PR readiness is unverified'):
            self.reconcile_deferred(cycle)
        self.assertTrue(cycle.receipt['repair']['owner'])
        self.assert_baseline_not_advanced(cycle)

    def test_ready_pr_redrafted_after_record_prevents_finish(self):
        cycle = self.start()
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'fix'}])
        self.provider.add_pr()
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}],
                    prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        self.provider.prs[0]['draft'] = True
        with self.assertRaisesRegex(CYCLE.CycleError, 'readiness changed'):
            cycle.finish()
        self.assert_baseline_not_advanced(cycle)

    def test_prior_pending_requires_explicit_accounting(self):
        cycle = self.start()
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'later', 'repository': 'a', 'summary': 'needs work'}])
        self.record(cycle, status='deferred', reason='unable to fix now', issues=[{'id': 'later', 'status': 'deferred'}])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        cycle.finish()
        second = self.start()
        self.select(second)
        with self.assertRaisesRegex(CYCLE.CycleError, 'every prior pending'):
            self.record(second)
        self.record(second, pending_resolutions=[{'id': 'later', 'reason': 'Already corrected in refreshed source'}])
        second.finish()
        self.assertEqual(json.loads(second.ledger_path.read_text())['repositories']['a']['pending'], [])

    def test_closed_provider_does_not_erase_pending_without_explicit_resolution(self):
        self.resolved['repositories'] = self.resolved['repositories'][:1]
        self.provider.add_issue(7)
        first = self.start()
        self.select(first)
        self.record(first, status='deferred', reason='Historical pending observation',
                    deferred_findings=[{'id': 'observation', 'summary': 'Ordinary observation retained by old run'}],
                    issue_backlog=[{'number': 7, 'status': 'pending', 'reason': 'Original repair evidence pending'}])
        first.finish()
        historical = (first.run_dir / 'receipt.json').read_bytes()
        # Provider's current open-issue snapshot excludes the now-closed issue.
        self.provider.issues = []
        second = self.start()
        self.assertEqual(second.receipt['repositories']['a']['open_issues'], [])
        self.select(second)
        with self.assertRaisesRegex(CYCLE.CycleError, 'every prior pending'):
            self.record(second)
        self.record(second, pending_resolutions=[{'id': 'observation',
                    'reason': 'Provider issue 7 closed; source, required delivery and direct validation verified; no remaining defect'}])
        second.finish()
        self.assertEqual(json.loads(second.ledger_path.read_text())['repositories']['a']['pending'], [])
        self.assertEqual((first.run_dir / 'receipt.json').read_bytes(), historical)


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
        self.reconcile_deferred(cycle)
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
            self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'fix'}])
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
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'false-alarm', 'repository': 'a', 'summary': 'suspected bug'}])
        self.record(cycle, issues=[{'id': 'false-alarm', 'status': 'not-actionable', 'reason': 'Regression fixture disproves claim'}])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed')
        self.assertEqual(json.loads(cycle.ledger_path.read_text())['repositories']['a']['pending'], [])

    def test_complete_review_can_resolve_prior_pending_and_defer_new_work(self):
        cycle = self.start()
        self.select(cycle)
        self.record(cycle, status='deferred', reason='allowance', deferred_findings=[{'id': 'old', 'summary': 'older bug'}])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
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
        self.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'bug'}])
        self.provider.add_pr()
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}],
                    prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}])
        self.record(cycle, 'b')
        calls = []
        original = self.provider.open_prs
        def snapshot(remote):
            calls.append(remote)
            return original(remote)
        self.reconcile_deferred(cycle)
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


    def companion_fixture(self, draft=False, grouped=False):
        self.resolved['values']['final_review'] = True
        cycle = self.start()
        selected = [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'canonical', 'repository': 'a', 'summary': 'one underlying defect'}]
        if grouped:
            selected.append({'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'resolved', 'repository': 'a', 'summary': 'other fix in grouped primary'})
        self.select(cycle, selected)
        self.provider.add_pr(1)
        self.provider.add_pr(2, head='c' * 40, draft=draft)
        self.provider.prs[1].update(base_repository='owner/b', url='https://github.com/owner/b/pull/2')
        self.provider.open_prs = lambda remote: copy.deepcopy([pr for pr in self.provider.prs if pr['base_repository'] == remote.removeprefix('https://github.com/').removesuffix('.git')])
        final = cycle.run_dir / 'independent.md'
        final.write_text('Independent reviews of each destination exact head and integration tests')
        primary = {'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['canonical'],
                   'final_review': {'head': 'b' * 40, 'approved': True, 'report': str(final)}}
        if grouped:
            primary['issue_ids'].append('resolved')
        companion = {'number': 2, 'expected_head': 'c' * 40, 'companion_issue_ids': ['canonical'],
                     'final_review': {'head': 'c' * 40, 'approved': True, 'report': str(final)}}
        if draft:
            companion.update(delivery_state='deferred-draft', reason='Consumer integration remains unfinished')
        return cycle, primary, companion

    def record_primary(self, cycle, primary):
        self.record(cycle, 'a', status='pr-open', issues=[{'id': identity, 'status': 'pr-open'} for identity in primary['issue_ids']], prs=[primary])

    def test_cross_repository_companion_finish_and_ledger_restore(self):
        cycle, primary, companion = self.companion_fixture()
        # Destination may record first without manufacturing a local finding.
        self.record(cycle, 'b', status='pr-open', prs=[companion])
        self.record_primary(cycle, primary)
        self.assertEqual(cycle.selection_counts(cycle.receipt['selected_issues'])['total'], 1)
        self.assertEqual(cycle.receipt['records']['b']['selection_counts']['total'], 0)
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']
        self.assertEqual(ledger['b']['awaiting_prs'][0]['companion_issue_ids'], ['canonical'])
        restored = self.start()
        self.assertEqual(restored.receipt['repositories']['b']['prior_awaiting_prs'], ledger['b']['awaiting_prs'])
        self.assertFalse(restored.receipt['repositories']['b']['selected'])

    def test_multiple_same_destination_companions_and_primary_exact_once(self):
        cycle, primary, companion = self.companion_fixture()
        self.provider.prs[1].update(base_repository='owner/a', url='https://github.com/owner/a/pull/2')
        third = copy.deepcopy(self.provider.prs[1])
        third.update(number=3, url='https://github.com/owner/a/pull/3')
        self.provider.prs.append(third)
        another = {**companion, 'number': 3}
        self.record(cycle, 'a', status='pr-open', issues=[{'id': 'canonical', 'status': 'pr-open'}], prs=[primary, companion, another])
        invalid = {**companion, 'issue_ids': ['canonical']}
        del invalid['companion_issue_ids']
        with self.assertRaisesRegex(CYCLE.CycleError, 'exactly once'):
            self.record(cycle, 'a', status='pr-open', issues=[{'id': 'canonical', 'status': 'pr-open'}], prs=[primary, invalid])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        cycle.finish()
        self.assertEqual(len(json.loads(cycle.ledger_path.read_text())['repositories']['a']['awaiting_prs']), 3)

    def test_companion_relations_review_and_authority_guards(self):
        cycle, primary, companion = self.companion_fixture()
        variants = [({**companion, 'issue_ids': ['canonical']}, 'exactly one'),
                    ({key: value for key, value in companion.items() if key != 'companion_issue_ids'}, 'exactly one'),
                    ({**companion, 'companion_issue_ids': []}, 'unique selected'),
                    ({**companion, 'companion_issue_ids': ['foreign']}, 'canonical selected'),
                    ({**companion, 'companion_issue_ids': ['canonical', 'canonical']}, 'unique selected'),
                    ({**companion, 'expected_head': 'd' * 40}, 'head/base'),
                    ({**companion, 'final_review': {**companion['final_review'], 'head': 'b' * 40}}, 'exact PR head'),
                    ({**companion, 'final_review': {**companion['final_review'], 'approved': False}}, 'exact PR head')]
        for invalid, message in variants:
            with self.subTest(message=message), self.assertRaisesRegex(CYCLE.CycleError, message):
                self.record(cycle, 'b', status='pr-open', prs=[invalid])
        with self.assertRaises(KeyError):
            self.record(cycle, 'b', status='pr-open', prs=[{key: value for key, value in companion.items() if key != 'final_review'}])
        self.record_primary(cycle, primary)
        for field, value, message in [('max_prs', 1, 'max_prs'), ('max_issues', 0, 'positive max_issues'), ('delivery', 'review', 'review-only')]:
            with patch.dict(cycle.values, {field: value}), self.assertRaisesRegex(CYCLE.CycleError, message):
                self.record(cycle, 'b', status='pr-open', prs=[companion])
        with patch.dict(cycle.receipt['repair'], {'owner': False}), self.assertRaisesRegex(CYCLE.CycleError, 'repair owner'):
            self.record(cycle, 'b', status='pr-open', prs=[companion])
        with patch.dict(cycle.receipt['repositories']['b'], {'selected': False}), self.assertRaisesRegex(CYCLE.CycleError, 'not selected'):
            self.record(cycle, 'b', status='pr-open', prs=[companion])

    def test_companion_requires_canonical_primary_before_finish(self):
        cycle, primary, companion = self.companion_fixture()
        self.record(cycle, 'b', status='pr-open', prs=[companion])
        self.record(cycle, 'a', issues=[{'id': 'canonical', 'status': 'not-actionable', 'reason': 'Disproved'}])
        with self.assertRaisesRegex(CYCLE.CycleError, 'canonical primary'):
            cycle.finish()
        self.assert_baseline_not_advanced(cycle)

    def test_deferred_companion_retains_origin_pending_and_destination_retry(self):
        cycle, primary, companion = self.companion_fixture(draft=True)
        self.record_primary(cycle, primary)
        with self.assertRaisesRegex(CYCLE.CycleError, 'requires reason'):
            self.record(cycle, 'b', status='pr-open', prs=[{key: value for key, value in companion.items() if key != 'reason'}])
        self.record(cycle, 'b', status='pr-open', prs=[companion])
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']
        self.assertEqual([item['id'] for item in ledger['a']['pending']], ['canonical'])
        self.assertEqual(ledger['b']['pending'], [])
        self.assertTrue(ledger['a']['retry_required'])
        self.assertTrue(ledger['b']['retry_required'])
        restored = self.start()
        self.assertTrue(all(repo['selected'] for repo in restored.receipt['repositories'].values()))
        self.assertEqual(restored.receipt['repositories']['b']['prior_awaiting_prs'][0]['delivery_state'], 'deferred-draft')

    def merged_resume_fixture(self, grouped=False):
        first, primary, companion = self.companion_fixture(draft=True, grouped=grouped)
        self.record_primary(first, primary)
        self.record(first, 'b', status='pr-open', prs=[companion])
        self.reconcile_deferred(first)
        first.finish()
        merged = {**self.provider.prs[0], 'state': 'closed', 'merged': True, 'merge_commit': 'd' * 40}
        self.provider.prs = self.provider.prs[1:]
        self.provider.merged_pr = lambda remote, number: copy.deepcopy(merged)
        second = self.start()
        self.select(second, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'canonical', 'repository': 'a', 'summary': 'one underlying defect'}])
        final = second.run_dir / 'resume-final.md'
        final.write_text('Current independent exact-head primary and companion review')
        historical = {**primary, 'issue_ids': ['canonical'], 'delivery_state': 'merged-primary',
                      'final_review': {**primary['final_review'], 'report': str(final)}}
        companion['final_review']['report'] = str(final)
        return second, historical, companion, merged

    def record_historical_primary(self, cycle, historical):
        self.record(cycle, 'a', status='pr-open', issues=[{'id': 'canonical', 'status': 'pr-open'}], prs=[historical],
                    pending_resolutions=[{'id': 'canonical', 'reason': 'Verified historical primary; companion delivered or explicitly retained'}])

    def test_grouped_primary_resumes_only_remaining_canonical_subset(self):
        second, historical, companion, merged = self.merged_resume_fixture(grouped=True)
        self.assertEqual(second.receipt['repositories']['a']['prior_pending'][0]['primary_delivery']['issue_ids'], ['canonical', 'resolved'])
        self.assertEqual([item['id'] for item in second.receipt['selected_issues']], ['canonical'])
        with self.assertRaisesRegex(CYCLE.CycleError, 'unique delivered canonical'):
            self.record_historical_primary(second, {**historical, 'issue_ids': ['foreign']})
        origin = second.receipt['repositories']['a']
        with patch.dict(origin, {'prior_awaiting_prs': [], 'prior_pending': [{**item, 'primary_delivery': {**item['primary_delivery'], 'issue_ids': ['resolved']}} for item in origin['prior_pending']]}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'retained canonical'):
                self.record_historical_primary(second, historical)
        self.provider.prs[0]['draft'] = False
        del companion['delivery_state']
        del companion['reason']
        self.record_historical_primary(second, historical)
        self.assertEqual(second.receipt['records']['a']['prs'][0]['prior_delivery']['issue_ids'], ['canonical', 'resolved'])
        self.record(second, 'b', status='pr-open', prs=[companion])
        self.reconcile_deferred(second)
        self.assertEqual(second.finish()['status'], 'completed')
        ledger = json.loads(second.ledger_path.read_text())['repositories']
        self.assertEqual(ledger['a']['pending'], [])
        self.assertEqual(ledger['a']['awaiting_prs'], [])

    def test_merged_primary_resumes_companion_across_repeated_deferrals(self):
        second, historical, companion, merged = self.merged_resume_fixture()
        self.record_historical_primary(second, historical)
        self.record(second, 'b', status='pr-open', prs=[companion])
        self.reconcile_deferred(second)
        self.assertEqual(second.finish()['status'], 'completed-with-deferrals')
        ledger = json.loads(second.ledger_path.read_text())['repositories']
        self.assertEqual(ledger['a']['awaiting_prs'], [])
        self.assertEqual(ledger['a']['pending'][0]['primary_delivery']['head'], historical['expected_head'])
        self.provider.prs[0]['draft'] = False
        third = self.start()
        self.select(third, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'canonical', 'repository': 'a', 'summary': 'one underlying defect'}])
        final = third.run_dir / 'final.md'
        final.write_text('Independent final exact-head approvals')
        historical['final_review']['report'] = str(final)
        companion['final_review']['report'] = str(final)
        del companion['delivery_state']
        del companion['reason']
        self.record(third, 'b', status='pr-open', prs=[companion])
        self.record_historical_primary(third, historical)
        self.reconcile_deferred(third)
        self.assertEqual(third.finish()['status'], 'completed')
        ledger = json.loads(third.ledger_path.read_text())['repositories']
        self.assertEqual(ledger['a']['pending'], [])
        self.assertEqual(ledger['a']['awaiting_prs'], [])
        self.assertEqual(len(ledger['b']['awaiting_prs']), 1)

    def test_two_run_merged_primary_success_and_negative_evidence_controls(self):
        second, historical, companion, merged = self.merged_resume_fixture()
        self.provider.prs[0]['draft'] = False
        del companion['delivery_state']
        del companion['reason']
        for field, value, message in [('merged', False, 'provider-verified merged'), ('state', 'open', 'provider-verified merged'),
                                      ('merge_commit', None, 'provider-verified merged'), ('head', 'e' * 40, 'head/base'),
                                      ('base_ref', 'other', 'head/base'), ('base_repository', 'foreign/a', 'identity')]:
            original = merged[field]
            merged[field] = value
            with self.assertRaisesRegex(CYCLE.CycleError, message):
                self.record_historical_primary(second, historical)
            merged[field] = original
        with self.assertRaisesRegex(CYCLE.CycleError, 'retained canonical'):
            self.record_historical_primary(second, {**historical, 'expected_head': 'e' * 40})
        origin = second.receipt['repositories']['a']
        with patch.dict(origin, {'prior_awaiting_prs': [], 'prior_pending': [{key: value for key, value in item.items() if key != 'primary_delivery'} for item in origin['prior_pending']]}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'retained canonical'):
                self.record_historical_primary(second, historical)
        with self.assertRaises(KeyError):
            self.record_historical_primary(second, {key: value for key, value in historical.items() if key != 'final_review'})
        with patch.dict(second.values, {'max_prs': 1}):
            self.record_historical_primary(second, historical)
            with self.assertRaisesRegex(CYCLE.CycleError, 'max_prs'):
                self.record(second, 'b', status='pr-open', prs=[companion])
        self.record(second, 'b')
        with self.assertRaisesRegex(CYCLE.CycleError, 'current companion'):
            second.finish()
        self.record(second, 'b', status='pr-open', prs=[companion])
        self.reconcile_deferred(second)
        merged['merge_commit'] = 'e' * 40
        with self.assertRaisesRegex(CYCLE.CycleError, 'changed after recording'):
            second.finish()
        merged['merge_commit'] = 'd' * 40
        self.assertEqual(second.finish()['status'], 'completed')
        ledger = json.loads(second.ledger_path.read_text())['repositories']
        self.assertEqual(ledger['a']['awaiting_prs'], [])
        self.assertEqual(ledger['a']['pending'], [])
        self.assertEqual(len(ledger['b']['awaiting_prs']), 1)

    def test_interrupted_companion_receipt_remains_recovery_evidence(self):
        cycle, primary, companion = self.companion_fixture()
        self.record_primary(cycle, primary)
        self.record(cycle, 'b', status='pr-open', prs=[companion])
        cycle.close('incomplete', 'fixture interrupted before finish')
        resumed = self.start()
        self.assertTrue(all(repo['selected'] for repo in resumed.receipt['repositories'].values()))
        previous = json.loads(Path(resumed.receipt['previous_incomplete_cycle']['receipt_path']).read_text())
        self.assertEqual(previous['records']['b']['prs'][0]['companion_issue_ids'], ['canonical'])
        self.assert_baseline_not_advanced(resumed)

    def test_companion_provider_and_finish_negative_boundaries(self):
        cycle, primary, companion = self.companion_fixture()
        self.record_primary(cycle, primary)
        for identity in ('foreign/b', None):
            with patch.object(self.provider, 'open_prs', return_value=[{**self.provider.prs[1], 'base_repository': identity}]):
                with self.assertRaisesRegex(CYCLE.CycleError, 'identity'):
                    self.record(cycle, 'b', status='pr-open', prs=[companion])
        for field, value, message in [('url', 'https://github.com/foreign/b/pull/2', 'identity'), ('base_ref', 'other', 'head/base'), ('draft', True, 'completed PR must be ready')]:
            actual = self.provider.prs[1]
            original = actual[field]
            actual[field] = value
            with self.assertRaisesRegex(CYCLE.CycleError, message):
                self.record(cycle, 'b', status='pr-open', prs=[companion])
            actual[field] = original
        self.record(cycle, 'b', status='pr-open', prs=[companion])
        self.reconcile_deferred(cycle)
        saved = cycle.receipt['records']['b']['prs'][0].pop('delivery_state')
        with self.assertRaisesRegex(CYCLE.CycleError, 'legacy PR readiness'):
            cycle.finish()
        cycle.receipt['records']['b']['prs'][0]['delivery_state'] = saved
        for field, value, message in [('head', 'd' * 40, 'changed after recording'), ('url', 'https://github.com/foreign/b/pull/2', 'identity'), ('draft', True, 'readiness changed'), ('base_ref', 'other', 'changed after recording')]:
            original = self.provider.prs[1][field]
            self.provider.prs[1][field] = value
            with self.assertRaisesRegex(CYCLE.CycleError, message):
                cycle.finish()
            self.provider.prs[1][field] = original
        (cycle.run_dir / 'independent.md').write_text('Changed review')
        with self.assertRaisesRegex(CYCLE.CycleError, 'review report changed'):
            cycle.finish()
        self.assert_baseline_not_advanced(cycle)


    def merge_fixture(self, existing=False, startup_draft=False):
        self.resolved['values'].update(delivery='merge', final_review=True)
        if existing:
            self.provider.add_pr(draft=startup_draft)
        self.provider.open_prs = lambda remote: copy.deepcopy([pr for pr in self.provider.prs if pr['base_repository'] == remote.removeprefix('https://github.com/').removesuffix('.git')])
        cycle = self.start()
        cycle.acquire_repair(['a', 'b'])
        self.select(cycle, [] if existing else [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'Fixture repair'}])
        report = cycle.run_dir / 'merge.md'
        report.write_text('Independent exact-head approval; focused tests, base and dependencies verified; guarded merge')
        pr = {'number': 1, 'expected_head': 'b' * 40, 'delivery_state': 'merged-existing' if existing else 'merged',
              'final_review': {'head': 'b' * 40, 'approved': True, 'report': str(report)},
              'test_evidence': str(report)}
        if not existing:
            pr['issue_ids'] = ['one']
        merged = {'number': 1, 'head': 'b' * 40, 'base_ref': 'main', 'base_repository': 'owner/a',
                  'url': 'https://github.com/owner/a/pull/1', 'state': 'closed', 'draft': False, 'merged': True, 'merge_commit': 'd' * 40}
        self.provider.merged_pr = lambda remote, number: copy.deepcopy(merged)
        self.provider.prs = []
        return cycle, pr, merged

    def record_merge(self, cycle, pr, existing=False):
        return self.record(cycle, status='merged', issues=[] if existing else [{'id': 'one', 'status': 'merged'}], prs=[pr])

    def test_merge_delivery_lifecycle_and_reconciliation(self):
        cycle, pr, merged = self.merge_fixture()
        self.assertTrue(cycle.summary()['repair_allowed'])
        self.record_merge(cycle, pr)
        self.record(cycle, 'b')
        with self.assertRaisesRegex(CYCLE.CycleError, 'reconciliation'):
            cycle.finish()
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertEqual(ledger['awaiting_prs'], [])
        self.assertEqual(ledger['pending'], [])
        self.assertEqual(cycle.receipt['records']['a']['prs'][0]['merge_commit'], merged['merge_commit'])

    def test_existing_pr_merge_without_findings_requires_snapshot_and_reconciliation(self):
        cycle, pr, merged = self.merge_fixture(existing=True)
        self.record_merge(cycle, pr, existing=True)
        self.record(cycle, 'b')
        self.assertEqual(cycle.receipt['selected_issues'], [])
        with self.assertRaisesRegex(CYCLE.CycleError, 'reconciliation'):
            cycle.finish()
        CYCLE.reconciliation.snapshot(cycle)
        for rid in ('a', 'b'):
            CYCLE.reconciliation.record(cycle, {'repository': rid, 'status': 'reviewed', 'report': str(cycle.run_dir / 'merge.md'), 'decisions': []})
        self.assertEqual(cycle.finish()['status'], 'completed')
        self.assertEqual(cycle.receipt['records']['a']['prs'][0]['delivery_state'], 'merged-existing')

    def test_completed_startup_draft_merges_without_new_findings(self):
        cycle, pr, merged = self.merge_fixture(existing=True, startup_draft=True)
        self.assertTrue(cycle.receipt['repositories']['a']['open_prs'][0]['draft'])
        self.assertFalse(merged['draft'])  # Provider proves promotion and completed merge.
        self.record_merge(cycle, pr, existing=True)
        self.record(cycle, 'b')
        CYCLE.reconciliation.snapshot(cycle)
        for rid in ('a', 'b'):
            CYCLE.reconciliation.record(cycle, {'repository': rid, 'status': 'reviewed', 'report': str(cycle.run_dir / 'merge.md'), 'decisions': []})
        self.assertEqual(cycle.finish()['status'], 'completed')
        self.assertEqual(cycle.receipt['selected_issues'], [])

    def test_unfinished_existing_draft_defers_without_findings_and_checks_readiness(self):
        cycle, pr, merged = self.merge_fixture(existing=True, startup_draft=True)
        self.provider.add_pr(draft=True)
        opened = {'number': 1, 'expected_head': 'b' * 40, 'delivery_state': 'deferred-existing',
                  'draft': True, 'reason': 'Active owner has unfinished work; preserve draft'}
        with patch.dict(cycle.values, {'delivery': 'pr'}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'merge authority'):
                self.record(cycle, status='pr-open', prs=[opened])
        with patch.dict(opened, {'draft': False}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'readiness changed'):
                self.record(cycle, status='pr-open', prs=[opened])
        self.record(cycle, status='pr-open', prs=[opened])
        self.record(cycle, 'b')
        CYCLE.reconciliation.snapshot(cycle)
        for rid in ('a', 'b'):
            CYCLE.reconciliation.record(cycle, {'repository': rid, 'status': 'reviewed', 'report': str(cycle.run_dir / 'merge.md'), 'decisions': []})
        with patch.dict(self.provider.prs[0], {'draft': False}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'readiness changed'):
                cycle.finish()
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertTrue(ledger['retry_required'])
        self.assertTrue(ledger['awaiting_prs'][0]['draft'])
        self.assertEqual(ledger['awaiting_prs'][0]['reason'], opened['reason'])
        self.assertEqual(cycle.receipt['selected_issues'], [])
        resumed = self.start()
        self.assertTrue(resumed.receipt['repositories']['a']['selected'])
        self.assertTrue(resumed.receipt['repositories']['a']['prior_awaiting_prs'][0]['draft'])

    def test_existing_merge_provenance_authority_and_pr_ceiling(self):
        cycle, pr, merged = self.merge_fixture(existing=True)
        for field, value, message in [('head', 'e' * 40, 'startup PR'), ('base_ref', 'other', 'startup PR')]:
            with patch.dict(cycle.receipt['repositories']['a']['open_prs'][0], {field: value}):
                with self.assertRaisesRegex(CYCLE.CycleError, message):
                    self.record_merge(cycle, pr, existing=True)
        with patch.dict(pr, {'issue_ids': ['made-up']}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'invent canonical'):
                self.record_merge(cycle, pr, existing=True)
        with patch.dict(cycle.values, {'delivery': 'pr'}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'merge authority'):
                self.record_merge(cycle, pr, existing=True)
        with patch.dict(cycle.values, {'max_prs': 0}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'max_prs'):
                self.record_merge(cycle, pr, existing=True)

    def test_merge_delivery_rejects_missing_test_evidence_stale_review_and_provider_evidence(self):
        cycle, pr, merged = self.merge_fixture()
        with patch.dict(pr, {'merge_gate': {'head': 'b' * 40}}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'test_evidence'):
                self.record_merge(cycle, pr)
        without = {key: value for key, value in pr.items() if key != 'test_evidence'}
        with self.assertRaisesRegex(CYCLE.CycleError, 'test_evidence'):
            self.record_merge(cycle, without)
        with patch.dict(pr['final_review'], {'head': 'e' * 40}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'final review'):
                self.record_merge(cycle, pr)
        for field, value, message in [('head', 'e' * 40, 'head/base'), ('base_ref', 'other', 'head/base'),
                ('base_repository', 'other/a', 'identity'), ('merged', False, 'provider-verified'),
                ('state', 'open', 'provider-verified'), ('draft', True, 'provider-verified'), ('merge_commit', None, 'provider-verified')]:
            with patch.dict(merged, {field: value}):
                with self.assertRaisesRegex(CYCLE.CycleError, message):
                    self.record_merge(cycle, pr)
        with patch.dict(cycle.values, {'delivery': 'pr'}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'merge authority'):
                self.record_merge(cycle, pr)

    def squash_merged_run(self, criteria, assessed):
        """A repair squash-merged with an expected-head guard: the merge commit has one parent and
        the provider stub offers no commit lookup. The requests are written out as an agent sends them."""
        self.resolved['values'].update(delivery='merge', final_review=True)
        cycle = self.start()
        cycle.acquire_repair(['a'])
        issue = {'id': 'a:restart-helper', 'repository': 'a', 'summary': 'Restart helper calls the guard with a removed signature', **criteria}
        reply = cycle.handle({'op': 'select', 'issues': [issue]})
        cycle.handle({'op': 'declare-deliveries', 'deliveries': [{'id': 'primary', 'finding': 'a:restart-helper', 'repository': 'a',
            'role': 'primary', 'number': 1, 'owner': 'review-and-repair', 'reason': 'source repair'}]})
        for name in ('discovery.md', 'tests.md', 'review.md', 'acceptance.md', 'reconciliation.md'):
            (cycle.run_dir / name).write_text('Fixture ' + name)
        self.provider.merged_pr = lambda remote, number: {'number': 1, 'head': 'b' * 40, 'base_ref': 'main', 'base_repository': 'owner/a',
            'url': 'https://github.com/owner/a/pull/1', 'state': 'closed', 'draft': False, 'merged': True, 'merge_commit': 'd' * 40}
        record = {'op': 'record', 'repository': 'a', 'status': 'merged', 'reviewed_head': SHA, 'reports': {PERSONA: 'discovery.md'},
                  'issues': [{'id': 'a:restart-helper', 'status': 'merged'}],
                  'prs': [{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['a:restart-helper'], 'delivery_state': 'merged',
                           'test_evidence': 'tests.md', 'final_review': {'head': 'b' * 40, 'approved': True, 'report': 'review.md'}}],
                  'pending': [], 'pending_resolutions': [], 'deferred_findings': [], 'issue_backlog': [], 'filed_issues': [],
                  'completion_assessments': [{'finding': 'a:restart-helper', 'authority': 'Authorized source repair', 'report': 'acceptance.md',
                                              'criteria': assessed, 'review': {'reviewer': 'Independent reviewer', 'independent': True, 'approved': True}}]}
        self.assertEqual(cycle.handle(record), {'status': 'recorded', 'repository': 'a', 'outcome': 'merged'})
        self.record(cycle, 'b')
        self.assertEqual(cycle.handle({'op': 'reconciliation-snapshot'})['status'], 'frozen')
        self.assertEqual(cycle.handle({'op': 'reconcile', 'repository': 'a', 'status': 'reviewed', 'report': 'reconciliation.md', 'decisions': []})['status'], 'reconciled')
        return cycle, reply, cycle.handle({'op': 'finish'})

    def test_squash_merged_repair_is_recorded_from_pr_number_and_file_paths(self):
        cycle, reply, summary = self.squash_merged_run({}, [{'id': '1', 'status': 'satisfied', 'evidence': ['tests.md']}])
        criterion = {'id': '1', 'description': 'Restart helper calls the guard with a removed signature', 'scope': 'source'}
        self.assertEqual(reply['acceptance_criteria'], {'a:restart-helper': [criterion]})
        self.assertEqual(cycle.receipt['selected_issues'][0]['acceptance_criteria'], [criterion])
        self.assertEqual(summary['status'], 'completed')
        record = cycle.receipt['records']['a']
        tests = {'path': 'tests.md', 'sha256': hashlib.sha256(b'Fixture tests.md').hexdigest()}
        review = {'path': 'review.md', 'sha256': hashlib.sha256(b'Fixture review.md').hexdigest()}
        pr = record['prs'][0]
        self.assertEqual((pr['delivery_state'], pr['merge_commit'], pr['test_evidence'], pr['final_review']['report']), ('merged', 'd' * 40, tests, review))
        self.assertNotIn('merge_gate', pr)
        assessment = record['completion_assessments'][0]
        self.assertEqual(assessment['context'], CYCLE.completion.context(cycle.receipt['selected_issues'][0], record))
        self.assertEqual((assessment['version'], assessment['source_status'], assessment['operational_status']), (1, 'source_complete', 'not-applicable'))
        self.assertEqual((assessment['criteria'][0]['evidence'], assessment['review']['report']), ([tests], review))
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertEqual((ledger['retry_required'], ledger['pending'], ledger['awaiting_prs']), (False, [], []))
        delivery = importlib.util.spec_from_file_location('review_delivery', SCRIPT.with_name('review-delivery.py'))
        exporter = importlib.util.module_from_spec(delivery)
        delivery.loader.exec_module(exporter)
        exported = exporter.export([cycle.run_dir / 'receipt.json'])
        self.assertEqual(exported['findings'][0]['state'], 'source-verified')
        self.assertEqual(exported['deliveries'][0]['evidence']['gate_report'], tests)
        self.assertEqual(exporter.validate(exported), exported)

    def test_record_template_carries_every_required_entry_and_is_rejected_until_each_null_is_filled(self):
        self.resolved['values']['final_review'] = True
        first = self.start()
        self.select(first, [{'id': 'later', 'repository': 'a', 'summary': 'needs work'}])
        self.record(first, status='deferred', reason='unable to fix now', issues=[{'id': 'later', 'status': 'deferred'}])
        self.record(first, 'b')
        self.reconcile_deferred(first)
        first.finish()
        self.provider.add_issue(7)
        self.provider.add_pr()
        cycle = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, 'freeze issue selection'):
            cycle.handle({'op': 'record-template', 'repository': 'a'})
        cycle.handle({'op': 'acquire-repair', 'repositories': ['a']})
        cycle.handle({'op': 'select', 'issues': [{'id': 'fix', 'repository': 'a', 'summary': 'Fixture repair', 'acceptance_criteria': [
            {'description': 'Source defect resolved', 'scope': 'source'}, {'description': 'Owner confirms in service', 'scope': 'outside-authority'}]}]})
        before = json.loads((cycle.run_dir / 'receipt.json').read_text())
        reply = cycle.handle({'op': 'record-template', 'repository': 'a'})
        after = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual({key: value for key, value in after.items() if key != 'progress'}, {key: value for key, value in before.items() if key != 'progress'})
        request = reply['request']
        self.assertEqual(request, {
            'op': 'record', 'repository': 'a', 'status': None, 'reviewed_head': SHA, 'reports': {PERSONA: None},
            'issues': [{'id': 'fix', 'status': None}], 'prs': [], 'pending': [], 'pending_resolutions': [{'id': 'later', 'reason': None}],
            'deferred_findings': [], 'issue_backlog': [{'number': 7, 'status': None, 'reason': None}], 'filed_issues': [],
            'completion_assessments': [{'finding': 'fix', 'authority': None, 'report': None,
                                        'criteria': [{'id': '1', 'status': None, 'evidence': []}, {'id': '2', 'status': None, 'evidence': []}],
                                        'review': {'reviewer': None, 'independent': None, 'approved': None}}]})
        self.assertEqual(json.loads(Path(reply['request_file']).read_text()), request)
        self.assertEqual(Path(reply['request_file']).parent, cycle.run_dir)
        # Every value the template leaves null is named with what record accepts.
        fill = reply['fill']
        self.assertEqual((fill['status'], fill['issues[].status'], fill['issue_backlog[].status'], fill['completion_assessments']['criteria[].status']),
                         (['no-op', 'deferred', 'pr-open', 'merged'], ['pr-open', 'merged', 'deferred', 'not-actionable'],
                          ['pending', 'covered', 'not-actionable'], ['satisfied', 'unresolved']))
        self.assertEqual(set(fill['completion_assessments']['criteria[] with status unresolved']),
                         {'blocker_kind', 'blocker', 'why_stop', 'next_condition', 'alternatives'})
        for name in ('discovery.md', 'review.md', 'acceptance.md', 'tests.md'):
            (cycle.run_dir / name).write_text('Fixture ' + name)
        unresolved = {'blocker_kind': 'authority', 'blocker': 'Service confirmation belongs to the owner', 'why_stop': 'Outside this source run',
                      'next_condition': 'Owner confirms', 'alternatives': [{'approach': 'Fixture replay', 'result': 'Does not establish service state'}]}
        assessment = {**request['completion_assessments'][0], 'authority': 'Authorized source repair', 'report': 'acceptance.md',
                      'criteria': [{'id': '1', 'status': 'satisfied', 'evidence': ['tests.md']}, {'id': '2', 'status': 'unresolved', 'evidence': ['tests.md'], **unresolved}],
                      'review': {'reviewer': 'Independent reviewer', 'independent': True, 'approved': True}}
        filled = {**request, 'status': 'pr-open', 'reports': {PERSONA: 'discovery.md'}, 'issues': [{'id': 'fix', 'status': 'pr-open'}],
                  'prs': [{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['fix'], 'final_review': {'head': 'b' * 40, 'approved': True, 'report': 'review.md'}}],
                  'pending_resolutions': [{'id': 'later', 'reason': 'Corrected in refreshed source'}],
                  'issue_backlog': [{'number': 7, 'status': 'pending', 'reason': 'Reproduces on reviewed source'}], 'completion_assessments': [assessment]}
        self.assertEqual(set(filled), set(request))
        # One judgment left null at a time: the request the launcher printed is never accepted as it stands.
        for unfilled in ({'status': None}, {'reports': {PERSONA: None}}, {'issues': request['issues']}, {'pending_resolutions': request['pending_resolutions']},
                         {'issue_backlog': request['issue_backlog']}, {'completion_assessments': [{**assessment, 'authority': None}]},
                         {'completion_assessments': [{**assessment, 'report': None}]}, {'completion_assessments': [{**assessment, 'criteria': request['completion_assessments'][0]['criteria']}]},
                         {'completion_assessments': [{**assessment, 'review': request['completion_assessments'][0]['review']}]}):
            with self.subTest(unfilled=unfilled), self.assertRaises(ValueError):
                cycle.handle({**filled, **unfilled})
            self.assertNotIn('a', cycle.receipt['records'])
        self.assertEqual(cycle.handle(filled), {'status': 'recorded', 'repository': 'a', 'outcome': 'pr-open'})

    def test_record_template_omits_what_a_repository_does_not_require(self):
        self.resolved['values']['selection'] = 'all'
        first = self.start()
        self.select(first, [{'id': 'later', 'repository': 'a', 'summary': 'needs work'}])
        self.record(first, status='deferred', reason='unable to fix now', issues=[{'id': 'later', 'status': 'deferred'}])
        self.record(first, 'b')
        self.reconcile_deferred(first)
        first.finish()
        self.provider.failed = {'a'}
        cycle = self.start()
        self.select(cycle)
        # Without final review no reviewer entry is required; an unprepared repository can only be deferred with its pending work kept.
        unprepared = cycle.handle({'op': 'record-template', 'repository': 'a'})['request']
        self.assertEqual(unprepared, {'op': 'record', 'repository': 'a', 'status': 'deferred', 'reason': None, 'issues': [], 'prs': [],
                                      'pending': ['later'], 'pending_resolutions': [], 'deferred_findings': [], 'issue_backlog': [],
                                      'filed_issues': [], 'completion_assessments': []})
        with self.assertRaisesRegex(CYCLE.CycleError, 'deferred requires reason'):
            cycle.handle(unprepared)
        self.assertEqual(cycle.handle({**unprepared, 'reason': 'Fetch failed'})['outcome'], 'deferred')
        clean = cycle.handle({'op': 'record-template', 'repository': 'b'})['request']
        self.assertEqual((clean['reviewed_head'], clean['reports'], clean['completion_assessments']), (SHA, {PERSONA: None}, []))
        (cycle.run_dir / 'b.md').write_text('Evidence review for b')
        self.assertEqual(cycle.handle({**clean, 'status': 'no-op', 'reports': {PERSONA: 'b.md'}})['outcome'], 'no-op')
        for request in ({'op': 'record-template'}, {'op': 'record-template', 'repository': 'a', 'status': 'no-op'}, {'op': 'record-template', 'repository': 'unknown'}):
            with self.assertRaises((CYCLE.CycleError, KeyError)):
                cycle.handle(request)

    def test_reconcile_template_carries_one_decision_per_frozen_issue_and_a_failed_snapshot_is_deferred(self):
        self.provider.add_issue(7)
        self.provider.add_issue(8)
        self.provider.add_pr()
        cycle = self.start()
        self.select(cycle, [{'id': 'fix', 'repository': 'a', 'summary': 'Fixture repair'}])
        self.record(cycle, status='pr-open', issues=[{'id': 'fix', 'status': 'pr-open'}], prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['fix']}],
                    issue_backlog=[{'number': number, 'status': 'pending', 'reason': 'Reproduces'} for number in (7, 8)])
        self.record(cycle, 'b', status='deferred', reason='Backlog left for a later run',
                    issue_backlog=[{'number': number, 'status': 'pending', 'reason': 'Reproduces'} for number in (7, 8)])
        with self.assertRaisesRegex(CYCLE.CycleError, 'freeze reconciliation snapshot first'):
            cycle.handle({'op': 'reconcile-template', 'repository': 'a'})
        self.provider.failed.add('b')
        cycle.handle({'op': 'reconciliation-snapshot'})
        with self.assertRaisesRegex(CYCLE.CycleError, 'repair records are frozen'):
            cycle.handle({'op': 'record-template', 'repository': 'a'})
        reply = cycle.handle({'op': 'reconcile-template', 'repository': 'a'})
        request = reply['request']
        self.assertEqual(request, {'op': 'reconcile', 'repository': 'a', 'status': None, 'report': None, 'decisions': [
            {'number': number, 'status': None, 'reason': None, 'write_status': None} for number in (7, 8)]})
        self.assertEqual(json.loads(Path(reply['request_file']).read_text()), request)
        self.assertEqual((reply['fill']['status'], reply['fill']['decisions[].status'], reply['fill']['decisions[] with status deferred']),
                         (['reviewed', 'deferred'], ['remaining', 'redundant', 'deferred'], {'write_status': ['not-attempted', 'unknown', 'failed']}))
        (cycle.run_dir / 'reconciliation.md').write_text('Fixture final pass')
        decisions = [{'number': number, 'status': 'deferred', 'reason': 'Unrelated future work', 'write_status': 'not-attempted'} for number in (7, 8)]
        filled = {**request, 'status': 'reviewed', 'report': 'reconciliation.md', 'decisions': decisions}
        for unfilled in ({'status': None}, {'report': None}, {'decisions': request['decisions']}, {'decisions': [decisions[0], {**decisions[1], 'reason': None}]},
                         {'decisions': [decisions[0], {**decisions[1], 'write_status': None}]}):
            with self.subTest(unfilled=unfilled), self.assertRaises(CYCLE.CycleError):
                cycle.handle({**filled, **unfilled})
        self.assertEqual(cycle.handle(filled), {'status': 'reconciled', 'repository': 'a'})
        failed = cycle.handle({'op': 'reconcile-template', 'repository': 'b'})['request']
        self.assertEqual(failed, {'op': 'reconcile', 'repository': 'b', 'status': 'deferred', 'reason': None, 'report': None, 'decisions': []})
        for unfilled in ({}, {'report': 'reconciliation.md'}):
            with self.assertRaises(CYCLE.CycleError):
                cycle.handle({**failed, **unfilled})
        self.assertEqual(cycle.handle({**failed, 'report': 'reconciliation.md', 'reason': 'Provider refresh failed'})['status'], 'reconciled')
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')

    def test_ready_check_prints_the_ready_command_or_what_differs_and_changes_nothing(self):
        self.provider.add_pr(draft=True)
        cycle = self.start()
        request = {'op': 'ready-check', 'repository': 'a', 'number': 1, 'expected_head': 'b' * 40}
        with self.assertRaisesRegex(CYCLE.CycleError, 'authorized repair owner'):
            cycle.handle(request)
        cycle.handle({'op': 'acquire-repair', 'repositories': ['a']})
        before = (json.loads((cycle.run_dir / 'receipt.json').read_text()), copy.deepcopy(self.provider.prs))
        self.assertEqual(cycle.handle(request), {'status': 'go', 'command': 'gh pr ready 1 --repo github.com/owner/a',
                                                 'verified': {'head': 'b' * 40, 'base_ref': 'main'}})
        for field, value, differs in [('head', 'c' * 40, {'field': 'head', 'expected': 'b' * 40, 'actual': 'c' * 40}),
                                      ('base_ref', 'release', {'field': 'base_ref', 'expected': 'main', 'actual': 'release'}),
                                      ('base_repository', 'other/a', {'field': 'repository', 'expected': 'owner/a', 'actual': 'other/a'}),
                                      ('head_repository', 'fork/a', {'field': 'head_repository', 'expected': 'owner/a', 'actual': 'fork/a'}),
                                      ('draft', False, {'field': 'draft', 'expected': True, 'actual': False})]:
            with self.subTest(field=field), patch.dict(self.provider.prs[0], {field: value}):
                reply = cycle.handle(request)
                self.assertEqual((reply['status'], differs in reply['differs']), ('stop', True))
                self.assertNotIn('command', reply)
        self.assertEqual(cycle.handle({**request, 'number': 2}), {'status': 'stop', 'differs': [{'field': 'state', 'expected': 'open', 'actual': 'not open'}]})
        for invalid in ({**request, 'expected_head': 'b' * 7}, {**request, 'number': '1'}, {**request, 'tested_base': SHA},
                        {**request, 'repository': 'b'}, {'op': 'ready-check', 'repository': 'a', 'number': 1}):
            with self.subTest(invalid=invalid), self.assertRaises(CYCLE.CycleError):
                cycle.handle(invalid)
        after = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual(({key: value for key, value in after.items() if key != 'progress'}, self.provider.prs),
                         ({key: value for key, value in before[0].items() if key != 'progress'}, before[1]))
        # The checks reach the provider only through its read methods and run no command themselves.
        self.assertNotRegex(Path(CYCLE.gate.__file__).read_text(), r'subprocess|command\(|import os')

    def merge_check_fixture(self):
        self.resolved['values'].update(delivery='merge', final_review=True)
        cycle = self.start()
        cycle.handle({'op': 'acquire-repair', 'repositories': ['a']})
        for name in ('tests.md', 'review.md'):
            (cycle.run_dir / name).write_text(f'Fixture {name} for head ' + 'b' * 40)
        live = {'number': 1, 'head': 'b' * 40, 'base_ref': 'main', 'base_repository': 'owner/a', 'url': 'https://github.com/owner/a/pull/1',
                'state': 'open', 'draft': False, 'merged': False, 'merge_commit': None, 'mergeable': True, 'mergeable_state': 'clean'}
        self.provider.merged_pr = lambda remote, number: copy.deepcopy(live)
        self.provider.checks = [{'name': 'unit', 'state': 'success'}, {'name': 'docs', 'state': 'skipped'}]
        request = {'op': 'merge-check', 'repository': 'a', 'number': 1, 'expected_head': 'b' * 40, 'tested_base': SHA,
                   'test_evidence': 'tests.md', 'review': 'review.md'}
        return cycle, request, live

    def test_merge_check_prints_the_guarded_squash_merge_for_the_head_it_verified(self):
        cycle, request, live = self.merge_check_fixture()
        before = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual(cycle.handle(request), {
            'status': 'go', 'command': 'gh pr merge 1 --repo github.com/owner/a --squash --delete-branch --match-head-commit ' + 'b' * 40,
            'verified': {'head': 'b' * 40, 'base_ref': 'main', 'default_head': SHA, 'mergeable_state': 'clean', 'checks': 2, 'checks_not_passed': []}})
        self.provider.checks = []  # A repository with no checks at all is go.
        self.assertEqual((cycle.handle(request)['status'], cycle.handle(request)['verified']['checks']), ('go', 0))
        # A check the provider does not require is reported and never stops.
        failing = [{'name': 'unit', 'state': 'success'}, {'name': 'preview', 'state': 'failure'}, {'name': 'slow', 'state': 'in_progress'}]
        with patch.object(self.provider, 'checks', failing), patch.dict(live, {'mergeable_state': 'unstable'}):
            reply = cycle.handle(request)
            self.assertEqual((reply['status'], reply['verified']['checks_not_passed']), ('go', failing[1:]))
        # tested_base is optional. A default branch that moved since is a note on a go reply, naming both commits.
        without = {key: value for key, value in request.items() if key != 'tested_base'}
        with patch.object(self.provider, 'default_head', 'e' * 40):
            self.assertEqual((cycle.handle(without)['status'], 'note' in cycle.handle(without)), ('go', False))
            moved = cycle.handle(request)
            self.assertEqual((moved['status'], moved['command'], moved['note']), ('go', cycle.handle(without)['command'],
                             f"default branch moved from tested base {SHA} to {'e' * 40}"))
        # The evidence files exist and are nonempty; what they say is the agent's.
        (cycle.run_dir / 'plain.md').write_text('Independent review')
        self.assertEqual(cycle.handle({**request, 'review': 'plain.md', 'test_evidence': 'plain.md'})['status'], 'go')
        after = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual({key: value for key, value in after.items() if key != 'progress'}, {key: value for key, value in before.items() if key != 'progress'})

    def test_merge_check_stops_on_each_difference_and_prints_no_command(self):
        cycle, request, live = self.merge_check_fixture()
        for field, value, differs in [('head', 'c' * 40, {'field': 'head', 'expected': 'b' * 40, 'actual': 'c' * 40}),
                                      ('base_ref', 'release', {'field': 'base_ref', 'expected': 'main', 'actual': 'release'}),
                                      ('base_repository', 'other/a', {'field': 'repository', 'expected': 'owner/a', 'actual': 'other/a'}),
                                      ('draft', True, {'field': 'draft', 'expected': False, 'actual': True}),
                                      ('state', 'closed', {'field': 'state', 'expected': 'open', 'actual': 'closed'}),
                                      ('merged', True, {'field': 'merged', 'expected': False, 'actual': True}),
                                      ('mergeable', False, {'field': 'mergeable', 'expected': True, 'actual': False}),
                                      ('mergeable', None, {'field': 'mergeable', 'expected': True, 'actual': None}),
                                      ('mergeable_state', 'dirty', {'field': 'mergeable_state', 'expected': 'none of blocked, behind, dirty', 'actual': 'dirty', 'checks_not_passed': []})]:
            with self.subTest(field=field, value=value), patch.dict(live, {field: value}):
                self.assertEqual(cycle.handle(request), {'status': 'stop', 'differs': [differs]})
        # A required check that is failing or pending: the provider reports the PR blocked, and the reply names the checks.
        for state in ('failure', 'in_progress'):
            required = [{'name': 'unit', 'state': 'success'}, {'name': 'integration', 'state': state}]
            with self.subTest(check=state), patch.object(self.provider, 'checks', required), patch.dict(live, {'mergeable_state': 'blocked'}):
                self.assertEqual(cycle.handle(request), {'status': 'stop', 'differs': [
                    {'field': 'mergeable_state', 'expected': 'none of blocked, behind, dirty', 'actual': 'blocked', 'checks_not_passed': required[1:]}]})
        with patch.dict(live, {'head': 'c' * 40, 'draft': True}):
            self.assertEqual([item['field'] for item in cycle.handle(request)['differs']], ['draft', 'head'])
        self.assertEqual(cycle.handle(request)['status'], 'go')

    def test_merge_check_requires_merge_authority_ownership_and_named_evidence_files(self):
        cycle, request, live = self.merge_check_fixture()
        (cycle.run_dir / 'empty.md').write_text('')
        for invalid, message in (({**request, 'review': 'missing.md'}, None), ({**request, 'test_evidence': 'empty.md'}, 'must not be empty'),
                                 ({**request, 'repository': 'b'}, 'repair ownership'),
                                 ({key: value for key, value in request.items() if key != 'review'}, 'takes repository'),
                                 ({**request, 'extra': 1}, 'takes repository'),
                                 ({**request, 'expected_head': 'b' * 12}, 'full commit SHA')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex((CYCLE.CycleError, OSError), message or ''):
                cycle.handle(invalid)
        with patch.dict(cycle.values, {'delivery': 'pr'}), self.assertRaisesRegex(CYCLE.CycleError, 'merge authority'):
            cycle.handle(request)
        unowned = self.start()
        with self.assertRaisesRegex(CYCLE.CycleError, 'authorized repair owner'):
            unowned.handle(request)

    def test_squash_merged_repair_with_outside_authority_criterion_finishes_with_that_deferral(self):
        """The selection shape of run 238879a7db724d5a887bc53829eff6e9, which could only abort."""
        criteria = [{'id': 'A', 'description': 'The helper uses the guard maintenance block and a test runs it', 'scope': 'source'},
                    {'id': 'B', 'description': 'Observed on a scheduled run after installation', 'scope': 'outside-authority'}]
        waiting = {'id': 'B', 'status': 'unresolved', 'evidence': ['acceptance.md'], 'blocker_kind': 'authority',
                   'blocker': 'Installation and scheduled runs belong to release', 'why_stop': 'This run has source authority only',
                   'next_condition': 'A scheduled run after installation',
                   'alternatives': [{'approach': 'Run the installed job here', 'result': 'Outside source authority'}]}
        cycle, _, summary = self.squash_merged_run({'acceptance_criteria': criteria},
                                                   [{'id': 'A', 'status': 'satisfied', 'evidence': ['tests.md']}, waiting])
        self.assertEqual(summary['status'], 'completed-with-deferrals')
        assessment = cycle.receipt['records']['a']['completion_assessments'][0]
        self.assertEqual((assessment['source_status'], assessment['operational_status']), ('source_complete', 'outside-authority'))
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertEqual((ledger['retry_required'], ledger['pending'], ledger['awaiting_prs']), (False, [], []))

    def test_merge_finish_rechecks_commit_and_artifacts(self):
        cycle, pr, merged = self.merge_fixture()
        self.record_merge(cycle, pr)
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        with patch.dict(merged, {'merge_commit': 'e' * 40}):
            with self.assertRaisesRegex(CYCLE.CycleError, 'changed after recording'):
                cycle.finish()
        (cycle.run_dir / 'merge.md').write_text('Changed evidence')
        with self.assertRaisesRegex(CYCLE.CycleError, 'evidence changed'):
            cycle.finish()

    def test_merge_mode_open_ready_and_existing_prs_remain_deferred(self):
        cycle, pr, merged = self.merge_fixture()
        self.provider.add_pr()
        opened = {'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}
        with self.assertRaisesRegex(CYCLE.CycleError, 'deferred-ready'):
            self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=[opened])
        opened.update(delivery_state='deferred-ready', reason='Current base integration requires follow-up')
        self.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'deferred'}], prs=[opened])
        self.record(cycle, 'b')
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertTrue(ledger['retry_required'])
        self.assertEqual(ledger['pending'][0]['id'], 'one')
        self.assertEqual(ledger['awaiting_prs'][0]['delivery_state'], 'deferred-ready')

    def test_merged_grouped_primary_retains_provenance_for_deferred_companion(self):
        self.resolved['values'].update(delivery='merge', final_review=True)
        cycle, primary, companion = self.companion_fixture(grouped=True)
        merged = {**self.provider.prs[0], 'state': 'closed', 'merged': True, 'merge_commit': 'd' * 40}
        self.provider.merged_pr = lambda remote, number: copy.deepcopy(merged)
        self.provider.prs.pop(0)
        primary.update(delivery_state='merged', test_evidence=primary['final_review']['report'])
        companion.update(delivery_state='deferred-ready', reason='Consumer integration remains blocked')
        self.record(cycle, 'a', status='merged', issues=[{'id': identity, 'status': 'merged'} for identity in primary['issue_ids']], prs=[primary])
        self.record(cycle, 'b', status='pr-open', prs=[companion])
        self.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']
        self.assertEqual([item['id'] for item in ledger['a']['pending']], ['canonical'])
        self.assertEqual(ledger['a']['pending'][0]['primary_delivery']['delivery_state'], 'merged')
        self.assertEqual(ledger['a']['awaiting_prs'], [])
        resumed = self.start()
        self.select(resumed, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'canonical', 'repository': 'a', 'summary': 'Retain consumer repair'}])
        refreshed_review = resumed.run_dir / 'independent.md'
        refreshed_review.write_text('Independent current-run verification of retained primary')
        historical = {**primary, 'issue_ids': ['canonical'], 'delivery_state': 'merged-primary',
                      'final_review': {**primary['final_review'], 'report': str(refreshed_review)}}
        self.record_historical_primary(resumed, historical)
        self.assertEqual(resumed.receipt['records']['a']['prs'][0]['prior_delivery']['issue_ids'], ['canonical', 'resolved'])

    def test_existing_open_merge_deferral_survives_without_findings(self):
        cycle, pr, merged = self.merge_fixture(existing=True)
        self.provider.add_pr()
        opened = {'number': 1, 'expected_head': 'b' * 40, 'delivery_state': 'deferred-existing', 'draft': False, 'reason': 'Owner review remains required'}
        self.record(cycle, status='pr-open', prs=[opened])
        self.record(cycle, 'b')
        CYCLE.reconciliation.snapshot(cycle)
        for rid in ('a', 'b'):
            CYCLE.reconciliation.record(cycle, {'repository': rid, 'status': 'reviewed', 'report': str(cycle.run_dir / 'merge.md'), 'decisions': []})
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertTrue(ledger['retry_required'])
        self.assertEqual(ledger['awaiting_prs'][0]['delivery_state'], 'deferred-existing')


class CommandTests(unittest.TestCase):
    """The real main: each command loads the run from its receipt, performs one step, prints one result and exits."""

    def setUp(self):
        self.fixture = CycleTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def record_request(self, packet, rid, **extra):
        report = Path(packet['run_directory']) / f'{rid}.md'
        report.write_text(f'Evidence review for {rid} 漢🙂')
        return {'op': 'record', 'repository': rid, 'status': 'no-op', 'reviewed_head': SHA, 'reports': {PERSONA: str(report)},
                'issues': [], 'prs': [], 'pending': [], 'pending_resolutions': [], 'deferred_findings': [], 'issue_backlog': [],
                'filed_issues': [], 'completion_assessments': [], **extra}

    def test_start_then_inline_and_file_requests_malformed_input_and_finish(self):
        code, packet = self.fixture.command('manual')
        self.assertEqual((code, packet['status'], packet['next']), (0, 'active', {'op': 'select'}))
        run_id, receipt_path = packet['run_id'], Path(packet['receipt_path'])
        # No process holds the run once the start command has returned.
        CYCLE.acquire_lock(Path(packet['run_directory']) / 'active.lock').close()
        before = receipt_path.read_bytes()
        for argv in (['{bad json}'], ['{"op":'], [], ['{"op":"summary"}', '--request-file', str(receipt_path)], ['{"op":"unknown"}']):
            code, reply = self.fixture.command('op', '--run-id', run_id, *argv)
            self.assertEqual((code, reply['status']), (2, 'error'), argv)
        self.assertEqual(receipt_path.read_bytes(), before)
        self.assertEqual(self.fixture.command('op', '--run-id', run_id, '{"op":"select","issues":[]}'), (0, {'status': 'selected', 'count': 0,
            'selection_counts': {'total': 0, 'existing_backlog': 0, 'new_findings': 0}, 'acceptance_criteria': {}, 'max_issues': 5}))
        reason = 'Verified fixture disproof 漢🙂 ' * 600
        request_file = Path(packet['run_directory']) / 'request.json'
        for rid in ('a', 'b'):
            request = self.record_request(packet, rid, reason=reason)
            if rid == 'a':
                missing = dict(request)
                del missing['completion_assessments']
                before = receipt_path.read_bytes()
                code, rejected = self.fixture.command('op', '--run-id', run_id, json.dumps(missing))
                self.assertEqual(code, 2)
                self.assertIn('explicit completion_assessments', rejected['error'])
                self.assertEqual(receipt_path.read_bytes(), before)
            request_file.write_text(json.dumps(request, ensure_ascii=rid == 'a'))
            self.assertEqual(self.fixture.command('op', '--run-id', run_id, '--request-file', str(request_file)),
                             (0, {'status': 'recorded', 'repository': rid, 'outcome': 'no-op'}))
            self.assertEqual(json.loads(receipt_path.read_text())['records'][rid]['reason'], reason)
        code, finished = self.fixture.command('op', '--run-id', run_id, '{"op":"finish"}')
        self.assertEqual((code, finished['status'], finished['next']), (0, 'completed', None))
        self.assertEqual(json.loads(receipt_path.read_text())['status'], 'completed')
        code, reply = self.fixture.command('op', '--run-id', run_id, '{"op":"summary"}')
        self.assertEqual((code, reply['error']), (2, 'cannot continue: run already finished'))

    def test_abort_ends_the_run_and_later_commands_are_refused(self):
        _, packet = self.fixture.command('manual')
        code, reply = self.fixture.command('op', '--run-id', packet['run_id'], '{"op":"abort"}')
        self.assertEqual((code, reply['status']), (0, 'incomplete'))
        receipt = json.loads(Path(packet['receipt_path']).read_text())
        self.assertEqual((receipt['status'], receipt['end_reason']), ('incomplete', CYCLE.ABORTED))
        self.assertFalse(list((self.fixture.root / 'state').glob('ledger-*.json')))
        code, reply = self.fixture.command('op', '--run-id', packet['run_id'], '{"op":"select","issues":[]}')
        self.assertEqual((code, reply['error']), (2, 'cannot continue: run was explicitly aborted'))
        self.assertEqual(self.fixture.command('manual')[0], 0)

    def test_second_command_on_a_run_with_an_operation_in_progress_reports_busy(self):
        cycle = self.fixture.start()  # This object holds the run as a command does while it works.
        before = (cycle.run_dir / 'receipt.json').read_bytes()
        self.assertEqual(self.fixture.command('op', '--run-id', cycle.run_id, '{"op":"summary"}'),
                         (75, {'status': 'busy', 'error': 'another operation of this run is in progress'}))
        self.assertEqual((cycle.run_dir / 'receipt.json').read_bytes(), before)
        cycle.detach()
        self.assertEqual(self.fixture.command('op', '--run-id', cycle.run_id, '{"op":"summary"}')[0], 0)

    def test_whole_repair_cycle_runs_as_separate_processes(self):
        root = self.fixture.root / 'separate'

        def run(*argv):
            result = subprocess.run([sys.executable, __file__, '--command-fixture', str(root), *argv], capture_output=True, text=True)
            replies = result.stdout.splitlines()
            self.assertEqual(len(replies), 1, result.stderr)
            return result.returncode, json.loads(replies[0])

        code, packet = run('manual', '--host-application', 'claude')
        self.assertEqual((code, packet['status'], packet['next'], packet['host_application']['value']), (0, 'active', {'op': 'select'}, 'claude'))
        run_dir, receipt_path = Path(packet['run_directory']), Path(packet['receipt_path'])

        def op(request):
            (run_dir / 'request.json').write_text(json.dumps(request))
            code, reply = run('op', '--run-id', packet['run_id'], '--request-file', str(run_dir / 'request.json'))
            self.assertEqual(code, 0, reply)
            return reply

        # The probe started by the start command outlives it; wait for its exit the way a later command detects it.
        with open(run_dir / 'graph-probe.lock') as probe:
            fcntl.flock(probe, fcntl.LOCK_EX)
        issue = {'id': 'fix', 'repository': 'a', 'summary': 'Fixture repair',
                 'acceptance_criteria': [{'id': 'source', 'scope': 'source', 'description': 'Resolve the synthetic source defect'}]}
        self.assertTrue(op({'op': 'acquire-repair', 'repositories': ['a']})['owner'])
        repair = json.loads(receipt_path.read_text())['repair']
        self.assertEqual((repair['owner'], repair['owner_run']), (True, packet['run_id']))
        self.assertEqual(op({'op': 'select', 'issues': [issue]})['count'], 1)
        # The fixture PR is already ready: the check stops, exits 0 and prints no command.
        self.assertEqual(op({'op': 'ready-check', 'repository': 'a', 'number': 1, 'expected_head': 'b' * 40}),
                         {'status': 'stop', 'differs': [{'field': 'draft', 'expected': True, 'actual': False}]})

        def completed(template, **judgments):
            """Edit the request file the launcher wrote and send that file back, as an agent does."""
            printed = op({'op': template, 'repository': judgments.pop('repository')})
            path = Path(printed['request_file'])
            self.assertEqual(json.loads(path.read_text()), printed['request'])
            path.write_text(json.dumps({**printed['request'], **judgments}))
            code, reply = run('op', '--run-id', packet['run_id'], '--request-file', str(path))
            self.assertEqual(code, 0, reply)
            return reply

        for rid in ('a', 'b'):
            (run_dir / f'{rid}.md').write_text(f'Evidence review for {rid}')
        self.assertEqual(completed('record-template', repository='a', status='pr-open', reports={PERSONA: 'a.md'},
                                   issues=[{'id': 'fix', 'status': 'pr-open'}], prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['fix']}],
                                   completion_assessments=[{'finding': 'fix', 'authority': 'Synthetic source repair', 'report': 'a.md',
                                                            'criteria': [{'id': 'source', 'status': 'satisfied', 'evidence': ['a.md']}]}])['outcome'], 'pr-open')
        self.assertEqual(completed('record-template', repository='b', status='no-op', reports={PERSONA: 'b.md'})['outcome'], 'no-op')
        self.assertEqual(op({'op': 'summary'})['next'], {'op': 'reconciliation-snapshot'})
        self.assertEqual(set(op({'op': 'reconciliation-snapshot'})['repositories']), {'a'})
        self.assertFalse(json.loads(receipt_path.read_text())['repair']['owner'])
        report = run_dir / 'reconciliation.md'
        report.write_text('Owned source and open PRs checked; no open issue needs a disposition.')
        self.assertEqual(completed('reconcile-template', repository='a', status='reviewed', report='reconciliation.md'),
                         {'status': 'reconciled', 'repository': 'a'})
        finished = op({'op': 'finish'})
        self.assertEqual((finished['status'], finished['next'], finished['graph']), ('completed', None, {'state': 'available'}))
        receipt = json.loads(receipt_path.read_text())
        self.assertEqual((receipt['status'], receipt['end_reason']), ('completed', 'explicit finish'))
        self.assertEqual({rid: record['graph'] for rid, record in receipt['records'].items()}, {'a': {'state': 'available'}, 'b': {'state': 'available'}})
        # The graph was probed once, by the start command, however many processes followed.
        self.assertEqual((root / 'probes').read_text(), 'probe\n')
        self.assertEqual(run('status'), (0, {'job': 'weekly', 'runs': []}))
        self.assertEqual(run('op', '--run-id', packet['run_id'], '{"op":"summary"}')[0], 2)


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
            with patch.object(provider, 'open_prs', return_value=[]), patch.object(provider, 'open_issues', return_value=[]), \
                    patch.object(provider, 'repository_identity', return_value={'host': 'github.com', 'id': 1, 'name': 'fixture/source'}):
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
    if len(sys.argv) > 2 and sys.argv[1] == '--command-fixture':
        # One launcher command in this process, against the fixture provider with
        # one open PR; every invocation shares the state kept under the given directory.
        fixture = CycleTests()
        fixture.setUp(root=sys.argv[2])
        fixture.provider.add_pr()
        fixture.graph_probe = [sys.executable, '-c', 'import sys\nopen(sys.argv[1], "a").write("probe\\n")\nprint(\'{"state": "available"}\')',
                               str(fixture.root / 'probes')]
        code, reply = fixture.command(*sys.argv[3:])
        print(json.dumps(reply))
        sys.exit(code)
    else:
        unittest.main()
