# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Outcome-only selection and host application attribution, on the lifecycle fixture."""
import copy
import io
import json
import sys
import unittest
from unittest.mock import patch
import test_review_cycle as fixture

CYCLE = fixture.CYCLE
PERSONA = fixture.PERSONA
OUTCOME = CYCLE.OUTCOME_PERSONA
SOURCES = {'window_days': 14, 'paths': [{'id': 'run-history', 'path': '/state/history.json'}]}
FINDING = {'id': 'a:stuck-state', 'summary': 'Health check stops for a retired checkpoint format, which is housekeeping, 14 times in the window'}


class OutcomeSelectionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        # Repository a has scheduled operations; repository b is reviewed for code only.
        values = self.f.resolved['repositories'][0]['values']
        values['personas'] = [PERSONA, OUTCOME]
        values['outcome_sources'] = copy.deepcopy(SOURCES)

    def ledger(self, cycle):
        return json.loads(cycle.ledger_path.read_text())['repositories']

    def baseline(self):
        first = self.f.start()
        self.assertEqual([repo['selection_reason'] for repo in first.receipt['repositories'].values()], ['review-required'] * 2)
        self.assertEqual(first.summary()['repositories'][0]['required_reports'], [PERSONA, OUTCOME])
        self.f.complete_clean(first)
        return first

    def test_unchanged_code_with_outcome_sources_selects_only_the_outcome_persona(self):
        first = self.baseline()
        before = self.ledger(first)
        for _ in range(2):
            cycle = self.f.start()
            a, b = cycle.receipt['repositories']['a'], cycle.receipt['repositories']['b']
            self.assertTrue(a['selected'])
            self.assertEqual(a['selection_reason'], CYCLE.OUTCOME_ONLY)
            self.assertTrue(a['worktree'])
            packet = {item['id']: item for item in cycle.summary()['repositories']}
            self.assertEqual(packet['a']['required_reports'], [OUTCOME])
            self.assertEqual(packet['a']['selection_reason'], 'outcome-review-only')
            # No outcome sources: exactly today's behavior.
            self.assertFalse(b['selected'])
            self.assertEqual(b['selection_reason'], 'unchanged-without-pending-work')
            self.assertIsNone(b['worktree'])
            self.assertEqual(packet['b']['required_reports'], [PERSONA])
            self.f.select(cycle)
            report = cycle.run_dir / 'a.md'
            report.write_text('Outcome review evidence')
            request = {'repository': 'a', 'status': 'no-op', 'reviewed_head': fixture.SHA, 'issues': [], 'prs': [], 'pending': [],
                       'pending_resolutions': [], 'deferred_findings': [], 'issue_backlog': [], 'filed_issues': [], 'completion_assessments': []}
            with self.assertRaisesRegex(CYCLE.CycleError, 'reports must cover every configured persona exactly'):
                cycle.record({**request, 'reports': {PERSONA: str(report), OUTCOME: str(report)}})
            cycle.record({**request, 'reports': {OUTCOME: str(report)}})
            self.assertEqual(cycle.finish()['status'], 'completed')
            # The code review baseline is the first run's, byte for byte.
            self.assertEqual(self.ledger(cycle), before)
            self.assertEqual(before['a']['last_run'], first.run_id)

    def test_changed_code_selects_every_assigned_persona_and_advances_the_baseline(self):
        first = self.baseline()
        before = self.ledger(first)
        self.f.provider.add_pr()
        cycle = self.f.start()
        for rid, personas in (('a', [PERSONA, OUTCOME]), ('b', [PERSONA])):
            repo = cycle.receipt['repositories'][rid]
            self.assertEqual(repo['selection_reason'], 'review-required')
            self.assertEqual(cycle.required_reports(repo), personas)
        self.f.complete_clean(cycle)
        after = self.ledger(cycle)
        self.assertNotEqual(after['a']['fingerprint'], before['a']['fingerprint'])
        self.assertEqual(after['a']['last_run'], cycle.run_id)
        self.assertEqual(self.f.start().receipt['repositories']['a']['selection_reason'], CYCLE.OUTCOME_ONLY)

    def test_repositories_without_outcome_sources_select_exactly_as_before(self):
        values = self.f.resolved['repositories'][0]['values']
        values['personas'] = [PERSONA]
        del values['outcome_sources']
        first = self.f.start()
        self.f.complete_clean(first)
        second = self.f.start()
        self.assertEqual({rid: (repo['selected'], repo['selection_reason']) for rid, repo in second.receipt['repositories'].items()},
                         {'a': (False, 'unchanged-without-pending-work'), 'b': (False, 'unchanged-without-pending-work')})
        self.assertFalse((second.run_dir / 'worktrees').exists())
        self.f.complete_clean(second)
        # An entry written by a finish that selected nothing is the entry the first finish wrote.
        self.assertEqual(self.ledger(second), self.ledger(first))

    def test_naming_a_priorities_document_does_not_reselect_code_review(self):
        first = self.baseline()
        before = self.ledger(first)
        self.f.resolved['values']['priorities'] = '/config/priorities.md'
        cycle = self.f.start()
        self.assertEqual(cycle.summary()['settings']['priorities'], '/config/priorities.md')
        self.assertEqual(cycle.receipt['repositories']['a']['selection_reason'], CYCLE.OUTCOME_ONLY)
        self.assertFalse(cycle.receipt['repositories']['b']['selected'])
        self.f.complete_clean(cycle)
        self.assertEqual(self.ledger(cycle), before)

    def test_selection_all_and_first_review_use_every_persona(self):
        self.f.resolved['values']['selection'] = 'all'
        self.f.complete_clean(self.f.start())
        again = self.f.start()
        self.assertEqual(again.receipt['repositories']['a']['selection_reason'], 'review-required')
        self.assertEqual(again.required_reports(again.receipt['repositories']['a']), [PERSONA, OUTCOME])

    def test_outcome_finding_left_pending_makes_the_next_run_a_full_review_once(self):
        first = self.baseline()
        before = self.ledger(first)
        cycle = self.f.start()
        self.f.select(cycle)
        self.f.record(cycle, 'a', status='deferred', reason='Finding recorded for a later repair',
                      deferred_findings=[FINDING])
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        entry = self.ledger(cycle)['a']
        self.assertEqual(entry['pending'], [{**FINDING, 'repository': 'a'}])
        # Only the pending list changed; the code review's own bookkeeping is as the code review left it.
        self.assertEqual({key: value for key, value in entry.items() if key != 'pending'},
                         {key: value for key, value in before['a'].items() if key != 'pending'})
        follow = self.f.start()
        repo = follow.receipt['repositories']['a']
        self.assertEqual(repo['selection_reason'], 'review-required')
        self.assertEqual(repo['prior_pending'], [{**FINDING, 'repository': 'a'}])
        self.assertEqual(follow.required_reports(repo), [PERSONA, OUTCOME])
        self.f.select(follow)
        self.f.record(follow, 'a', pending_resolutions=[{'id': FINDING['id'], 'reason': 'Corrected in refreshed source'}])
        follow.finish()
        self.assertEqual(self.f.start().receipt['repositories']['a']['selection_reason'], CYCLE.OUTCOME_ONLY)

    def test_filed_outcome_issue_must_be_read_back_and_an_open_issue_is_not_new_again(self):
        self.f.resolved['values']['max_filed_issues'] = 1
        self.baseline()
        cycle = self.f.start()
        self.assertEqual(cycle.receipt['repositories']['a']['selection_reason'], CYCLE.OUTCOME_ONLY)
        self.f.select(cycle)
        self.f.provider.add_issue(7)
        cycle.refresh_prs({'repository': 'a'})
        backlog = [{'number': 7, 'status': 'pending', 'reason': 'Filed by this run; repair not started'}]
        self.f.record(cycle, 'a', status='deferred', reason='Issue filed for a later repair', issue_backlog=backlog, filed_issues=[7])
        cycle.finish()
        # The issue is a provider change: the next run reviews with every persona and sees it at startup.
        follow = self.f.start()
        repo = follow.receipt['repositories']['a']
        self.assertEqual(repo['selection_reason'], 'review-required')
        self.assertEqual([issue['number'] for issue in repo['open_issues']], [7])
        self.f.select(follow)
        with self.assertRaisesRegex(CYCLE.CycleError, 'filed issue already existed at startup'):
            self.f.record(follow, 'a', status='deferred', reason='Same cause', issue_backlog=backlog, filed_issues=[7])
        with self.assertRaisesRegex(CYCLE.CycleError, 'account explicitly for every open issue'):
            self.f.record(follow, 'a')

    def test_interrupted_outcome_only_run_does_not_force_a_code_review(self):
        self.baseline()
        interrupted = self.f.start()
        self.assertEqual(interrupted.receipt['repositories']['a']['selection_reason'], CYCLE.OUTCOME_ONLY)
        interrupted.close('incomplete', 'agent disconnected')
        cycle = self.f.start()
        repo = cycle.receipt['repositories']['a']
        self.assertEqual(repo['selection_reason'], CYCLE.OUTCOME_ONLY)
        self.assertFalse(repo['incomplete_prior_cycle'])
        self.assertEqual(cycle.summary()['previous_incomplete_cycle']['run_id'], interrupted.run_id)
        self.assertFalse(cycle.receipt['repositories']['b']['selected'])

    def test_intake_mode_never_requires_the_outcome_persona(self):
        self.f.resolved['values']['max_filed_issues'] = 1
        self.f.resolved['repositories'][0]['model_assignments']['roles']['investigator'] = {
            'values': {'model': 'm', 'reasoning_effort': 'medium'}, 'sources': {}}
        self.baseline()
        cycle = self.f.start('intake', repository='a')
        repo = cycle.receipt['repositories']['a']
        self.assertEqual(repo['selection_reason'], 'review-required')
        self.assertEqual(cycle.required_reports(repo), ['investigator'])


class HostApplicationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.calls = []

    def resolver(self, path, job, host_application=None):
        self.calls.append(host_application)
        resolved = copy.deepcopy(self.f.resolved)
        if host_application is not None:
            for repo in resolved['repositories']:
                repo['model_assignments_shared'] = copy.deepcopy(repo['model_assignments'])
                repo['model_assignments'] = {'roles': {'reviewer': {'values': {'model': host_application + '-model', 'reasoning_effort': 'medium'}, 'sources': {}}}, 'personas': {}}
        return resolved

    def start(self, host=None):
        cycle = CYCLE.Cycle(self.f.config, 'weekly', 'manual', plugin_root=self.f.plugin, resolver=self.resolver,
                            provider=self.f.provider, graph_probe=self.f.graph_probe, host_application=host)
        self.f.cycles.append(cycle)
        return cycle

    def test_host_identity_comes_only_from_an_explicit_statement(self):
        variable = CYCLE.HOST_ENVIRONMENT
        self.assertEqual(CYCLE.host_identity(None, {}), {'value': 'unknown', 'source': 'absent'})
        self.assertEqual(CYCLE.host_identity(None, {variable: 'claude'}), {'value': 'claude', 'source': 'environment'})
        self.assertEqual(CYCLE.host_identity('codex', {variable: 'claude'}), {'value': 'codex', 'source': 'argument'})
        for bad in ('', 'Claude Code', 'unknown value'):
            with self.assertRaisesRegex(CYCLE.CycleError, 'lowercase identifier'):
                CYCLE.host_identity(bad, {})

    def test_receipt_summary_and_status_record_the_host_application(self):
        cycle = self.start()
        self.assertEqual(self.calls, [None])
        self.assertEqual(cycle.receipt['host_application'], {'value': 'unknown', 'source': 'absent'})
        cycle.close('incomplete', 'done')
        cycle = self.start({'value': 'claude', 'source': 'argument'})
        self.assertEqual(self.calls, [None, 'claude'])
        receipt = json.loads((cycle.run_dir / 'receipt.json').read_text())
        self.assertEqual(receipt['host_application'], {'value': 'claude', 'source': 'argument'})
        self.assertEqual(cycle.summary()['host_application'], receipt['host_application'])
        self.assertEqual(cycle.summary()['repositories'][0]['model_assignments']['roles']['reviewer']['values']['model'], 'claude-model')
        cycle.close('incomplete', 'done')
        listed = CYCLE.run_status(self.f.config, 'weekly', plugin_root=self.f.plugin, resolver=self.resolver)['runs']
        self.assertEqual([run['host_application']['value'] for run in listed], ['unknown', 'claude'])

    def test_alternating_host_applications_share_one_baseline(self):
        first = self.start({'value': 'codex', 'source': 'argument'})
        self.f.complete_clean(first)
        second = self.start({'value': 'claude', 'source': 'environment'})
        self.assertNotEqual(second.receipt['repositories']['a']['configuration']['model_assignments'],
                            first.receipt['repositories']['a']['configuration']['model_assignments'])
        self.assertFalse(any(repo['selected'] for repo in second.receipt['repositories'].values()))
        self.f.complete_clean(second)
        # A run that states no host application matches the same baseline; a real change still selects under any.
        self.assertFalse(any(repo['selected'] for repo in self.start().receipt['repositories'].values()))
        self.f.provider.add_issue()
        self.assertTrue(all(repo['selected'] for repo in self.start({'value': 'claude', 'source': 'argument'}).receipt['repositories'].values()))

    def test_resume_records_the_resuming_host_application_and_keeps_resolved_settings(self):
        first = self.start({'value': 'codex', 'source': 'argument'})
        first.close('incomplete', 'agent disconnected')
        resumed = CYCLE.Cycle.resume(self.f.config, 'weekly', first.run_id, plugin_root=self.f.plugin, resolver=self.resolver,
                                     provider=self.f.provider, graph_probe=self.f.graph_probe,
                                     host_application={'value': 'claude', 'source': 'argument'})
        self.f.cycles.append(resumed)
        receipt = json.loads((resumed.run_dir / 'receipt.json').read_text())
        self.assertEqual(receipt['host_application'], {'value': 'codex', 'source': 'argument'})
        self.assertEqual([entry['host_application'] for entry in receipt['resumed_by']], [{'value': 'claude', 'source': 'argument'}])
        self.assertEqual(resumed.summary()['repositories'][0]['model_assignments']['roles']['reviewer']['values']['model'], 'codex-model')

    def test_main_passes_the_argument_or_environment_to_the_cycle(self):
        for argv, environment, expected in (
                (['--host-application', 'claude'], {CYCLE.HOST_ENVIRONMENT: 'codex'}, {'value': 'claude', 'source': 'argument'}),
                ([], {CYCLE.HOST_ENVIRONMENT: 'codex'}, {'value': 'codex', 'source': 'environment'}),
                ([], {}, {'value': 'unknown', 'source': 'absent'})):
            cycle = self.f.start()
            output = io.StringIO()
            with patch.object(CYCLE, 'Cycle', return_value=cycle) as started, \
                    patch.dict(CYCLE.os.environ, environment, clear=False), \
                    patch.object(sys, 'argv', ['review-cycle', 'manual', '--config', str(self.f.config), '--job', 'weekly', *argv]), \
                    patch.object(sys, 'stdin', fixture.pipe_input(self, '')), patch.object(sys, 'stdout', output):
                if not environment:
                    CYCLE.os.environ.pop(CYCLE.HOST_ENVIRONMENT, None)
                self.assertEqual(CYCLE.main(), 1)
            self.assertEqual(started.call_args.kwargs['host_application'], expected)
        with patch.object(sys, 'argv', ['review-cycle', 'manual', '--config', str(self.f.config), '--job', 'weekly', '--host-application', 'Not Valid']), \
                patch.object(sys, 'stdout', io.StringIO()) as output:
            self.assertEqual(CYCLE.main(), 2)
        self.assertIn('lowercase identifier', json.loads(output.getvalue())['error'])


if __name__ == '__main__':
    unittest.main()
