# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Whole-issue acceptance through the resident, real Git and local providers."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_review_cycle as fixture
import test_review_delivery as delivery

CYCLE = fixture.CYCLE


def blocked(identifier, atom, kind='external'):
    return {'id': identifier, 'status': 'unresolved', 'evidence': [atom], 'blocker_kind': kind,
            'blocker': 'Required original signing record is absent from retained fixture history',
            'why_stop': 'Authorized read-only source and history inspection cannot reconstruct original identity',
            'next_condition': 'Owner provides an independently authenticated original signing record',
            'alternatives': [{'approach': 'Inspect retained Git history and provider fixture',
                              'result': 'Original signing record absent; replay would not recover historical intent'},
                             {'approach': 'Create a replacement operation', 'result': 'Outside source authority and would fabricate provenance'}]}


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def selected(self):
        cycle = self.f.start()
        self.f.select(cycle, [{'id': 'one', 'repository': 'a', 'summary': 'A and B fail',
                              'acceptance_criteria': [{'id': key, 'description': 'Repair ' + key, 'scope': 'source'} for key in ('A', 'B')]}])
        return cycle

    def test_schema_linkage_missing_and_contradictory_evidence_before_release(self):
        cycle = self.selected()
        self.f.record(cycle, status='deferred', reason='Concrete fixture deferral', issues=[{'id': 'one', 'status': 'deferred'}])
        stored = cycle.receipt['records']['a']['completion_assessments'][0]
        self.assertEqual(stored['context'], CYCLE.completion.context(cycle.receipt['selected_issues'][0], cycle.receipt['records']['a']))
        self.assertEqual(stored['report'], cycle.artifact('a.md'))
        good = self.f.assessments(cycle, 'a', {'prs': []}, cycle.run_dir / 'a.md')
        # The launcher computes version, context, statuses and hashes; a request that restates one is rejected.
        mutations = [lambda a: a.clear(), lambda a: a[0].update(version=1),
                     lambda a: a[0].update(finding='other'), lambda a: a[0].update(context=stored['context']),
                     lambda a: a[0]['criteria'].pop(),
                     lambda a: a[0]['criteria'][1].update(id='unknown'),
                     lambda a: a[0].update(source_status='source_complete'),
                     lambda a: a[0].update(report=stored['report']), lambda a: a[0].update(report='absent.md'),
                     lambda a: a[0]['criteria'][0].update(evidence=[stored['report']]),
                     lambda a: a[0]['criteria'][1].update(status='unresolved')]
        for mutate in mutations:
            value = copy.deepcopy(good)
            mutate(value)
            with self.subTest(value=value), self.assertRaises((ValueError, KeyError, OSError)):
                self.f.record(cycle, status='deferred', reason='Concrete fixture deferral', issues=[{'id': 'one', 'status': 'deferred'}], completion_assessments=value)
            self.assertTrue(cycle.receipt['repair']['owner'])
        # A repaired assessment can replace a record in this SAME selected batch.
        self.f.record(cycle, status='deferred', reason='Concrete fixture deferral', issues=[{'id': 'one', 'status': 'deferred'}], completion_assessments=good)
        self.f.record(cycle, 'b')
        cycle.receipt['completion_contract_version'] = 99
        with self.assertRaisesRegex(ValueError, 'legacy completion'):
            CYCLE.reconciliation.snapshot(cycle)
        self.assertTrue(cycle.receipt['repair']['owner'])

    def test_outside_authority_separate_from_source_retry_and_export_validates_actual_producer(self):
        cycle = self.f.start()
        for rid, repo in cycle.receipt['repositories'].items():
            repo['repository_identity'] = {'host': 'github.com', 'id': 1 if rid == 'a' else 2, 'name': 'owner/' + rid}
        issue = {'id': 'one', 'repository': 'a', 'summary': 'Repair source; live acceptance separately authorized',
                 'acceptance_criteria': [{'id': 'A', 'description': 'Source implementation', 'scope': 'source'},
                                         {'id': 'live', 'description': 'User-only operational acceptance', 'scope': 'outside-authority'}]}
        self.f.select(cycle, [issue])
        self.f.provider.add_pr()
        report = cycle.run_dir / 'assessment.md'
        report.write_text('Source verified; live operation not authorized or performed')
        request = {'reviewed_head': fixture.SHA, 'reports': {fixture.PERSONA: str(report)},
                   'prs': [{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}]}
        assessments = self.f.assessments(cycle, 'a', request, report)
        assessments[0]['criteria'][1] = blocked('live', str(report), 'authority')
        self.f.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=request['prs'], reports=request['reports'], completion_assessments=assessments)
        self.f.record(cycle, 'b')
        self.f.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        ledger = json.loads(cycle.ledger_path.read_text())['repositories']['a']
        self.assertFalse(ledger['retry_required'])
        self.assertFalse(ledger['pending'])
        path = cycle.run_dir / 'receipt.json'
        exported = delivery.DELIVERY.export([path])
        self.assertEqual(exported['findings'][0]['completion']['state'], 'source_complete')
        self.assertEqual(exported['findings'][0]['completion']['operational_status'], 'outside-authority')
        self.assertEqual(delivery.DELIVERY.validate(exported), exported)
        raw = json.loads(path.read_text())
        del raw['completion_contract_version']
        path.write_text(json.dumps(raw))
        self.assertEqual(delivery.DELIVERY.export([path])['findings'][0]['completion']['state'], 'unknown')
        raw['completion_contract_version'] = 99
        path.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, 'unsupported completion'):
            delivery.DELIVERY.export([path])

    def test_changed_PR_head_rejected_before_release_and_assessment_rechecked_at_finish(self):
        cycle = self.selected()
        self.f.provider.add_pr()
        self.f.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}],
                      prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one']}])
        self.f.record(cycle, 'b')
        self.f.provider.prs[0]['head'] = 'c' * 40
        with self.assertRaisesRegex(ValueError, 'PR head/base/readiness changed'):
            CYCLE.reconciliation.snapshot(cycle)
        self.assertTrue(cycle.receipt['repair']['owner'])
        self.f.provider.prs[0]['head'] = 'b' * 40
        self.f.reconcile_deferred(cycle)
        cycle.receipt['records']['a']['completion_assessments'][0]['criteria'].pop()
        with self.assertRaisesRegex(ValueError, 'every selected criterion'):
            cycle.finish()
        self.f.assert_baseline_not_advanced(cycle)

    def test_same_independent_patch_reviewer_must_assess_all_criteria(self):
        self.f.resolved['values']['final_review'] = True
        cycle = self.selected()
        self.f.provider.add_pr()
        report = cycle.run_dir / 'patch.md'
        report.write_text('Independent review of A and B at exact head')
        pr = {'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['one'],
              'final_review': {'approved': True, 'head': 'b' * 40, 'report': str(report)}}
        self.f.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=[pr])
        self.assertEqual(cycle.receipt['records']['a']['completion_assessments'][0]['review']['report'], cycle.artifact(str(report)))
        good = self.f.assessments(cycle, 'a', {'prs': [pr]}, cycle.run_dir / 'a.md')
        for change in ('independent', 'approved', 'report'):
            invalid = copy.deepcopy(good)
            invalid[0]['review'][change] = False if change != 'report' else 'a.md'
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'independent'):
                self.f.record(cycle, status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=[pr], completion_assessments=invalid)
        cycle.close('incomplete', 'Fixture interruption; no acceptance claim')
        cycle.receipt['repositories']['a']['repository_identity'] = {'host': 'github.com', 'id': 1, 'name': 'owner/a'}
        cycle.save()
        self.assertEqual(delivery.DELIVERY.export([cycle.run_dir / 'receipt.json'])['findings'][0]['completion']['state'], 'unknown')

    def test_real_commands_git_patch_A_only_rejected_blocked_or_complete_pass(self):
        # Each case uses actual Git commits, one launcher command per step and the
        # existing provider adapter fixture. No live provider or service writes.
        for complete in (False, True):
            f = fixture.CycleTests()
            f.setUp()
            self.addCleanup(f.doCleanups)
            source = f.root / 'git-source'
            CYCLE.command(['git', 'init', str(source)])
            def git(*args):
                return CYCLE.command(['git', '-C', str(source), *args])
            git('config', 'user.email', 'fixture@example.invalid')
            git('config', 'user.name', 'Fixture')
            (source / 'acceptance.json').write_text(json.dumps({'A': False, 'B': False}))
            git('add', 'acceptance.json'); git('commit', '-m', 'baseline')
            baseline = git('rev-parse', 'HEAD').strip()
            (source / 'acceptance.json').write_text(json.dumps({'A': True, 'B': False}))
            git('commit', '-am', 'repair A')
            patch_a = git('rev-parse', 'HEAD').strip()
            self.assertEqual(json.loads(git('show', patch_a + ':acceptance.json')), {'A': True, 'B': False})
            if complete:
                (source / 'acceptance.json').write_text(json.dumps({'A': True, 'B': True}))
                git('commit', '-am', 'repair B')
                patch_a = git('rev-parse', 'HEAD').strip()
                self.assertEqual(json.loads(git('show', patch_a + ':acceptance.json')), {'A': True, 'B': True})
            f.provider.add_pr(head=patch_a)
            f.provider.prs[0]['base'] = baseline
            f.resolved['values']['final_review'] = True
            with patch.object(fixture, 'SHA', baseline):
                ready = f.command('manual')[1]
            run_dir = Path(ready['run_directory'])
            def send(request):
                (run_dir / 'request.json').write_text(json.dumps(request))
                with patch.object(fixture, 'SHA', baseline):
                    return f.command('op', '--run-id', ready['run_id'], '--request-file', str(run_dir / 'request.json'))[1]
            self.assertEqual(send({'op': 'acquire-repair', 'repositories': ['a', 'b']})['permission'], 'authorized')
            issue = {'id': 'AB', 'repository': 'a', 'summary': 'A and B acceptance',
                     'acceptance_criteria': [{'id': key, 'description': 'Source accepts ' + key, 'scope': 'source'} for key in ('A', 'B')]}
            self.assertEqual(send({'op': 'select', 'issues': [issue]})['status'], 'selected')
            report = run_dir / 'whole-issue.md'
            report.write_text('Git patch ' + patch_a + (' passes source tests A and B.' if complete else ' repairs A; retained history has no original signing record for B.') + ' Independent reviewer inspected both criteria and bounded alternatives.')
            atom = report.name
            pr = {'number': 1, 'expected_head': patch_a, 'issue_ids': ['AB'],
                  'final_review': {'head': patch_a, 'approved': True, 'report': str(report)}}
            request = {'op': 'record', 'repository': 'a', 'status': 'pr-open', 'reviewed_head': baseline,
                       'reports': {fixture.PERSONA: str(report)}, 'issues': [{'id': 'AB', 'status': 'pr-open'}],
                       'prs': [pr], 'pending': [], 'pending_resolutions': [], 'deferred_findings': [], 'issue_backlog': [], 'filed_issues': []}
            assessment = {'finding': 'AB', 'authority': 'Source repair only; original signatures cannot be fabricated',
                          'report': atom, 'criteria': [{'id': 'A', 'status': 'satisfied', 'evidence': [atom]}],
                          'review': {'reviewer': 'Independent fixture reviewer', 'approved': True, 'independent': True}}
            request['completion_assessments'] = [assessment]
            self.assertEqual(send(request)['status'], 'error')  # Patch approval for A cannot settle A+B.
            receipt = json.loads((run_dir / 'receipt.json').read_text())
            self.assertTrue(receipt['repair']['owner'])
            self.assertFalse(receipt['records'])
            if complete:
                self.assertTrue(json.loads(git('show', patch_a + ':acceptance.json'))['B'])
                assessment['criteria'].append({'id': 'B', 'status': 'satisfied', 'evidence': [atom]})
            else:
                assessment['criteria'].append(blocked('B', atom, 'unrecoverable'))
            self.assertEqual(send(request)['status'], 'recorded')
            empty = {**request, 'repository': 'b', 'status': 'no-op', 'issues': [], 'prs': [], 'completion_assessments': []}
            self.assertEqual(send(empty)['status'], 'recorded')
            # Editing reviewed bytes is rejected before release, then the SAME
            # selected batch can replace its record after renewed review.
            report.write_text(report.read_text() + '\nChanged evidence')
            self.assertEqual(send({'op': 'reconciliation-snapshot'})['status'], 'error')
            self.assertTrue(json.loads((run_dir / 'receipt.json').read_text())['repair']['owner'])
            report.write_text(report.read_text().removesuffix('\nChanged evidence'))
            self.assertEqual(send({'op': 'reconciliation-snapshot'})['status'], 'frozen')
            self.assertEqual(send({'op': 'select', 'issues': []})['status'], 'error')
            self.assertEqual(send({'op': 'acquire-repair', 'repositories': ['a', 'b']})['status'], 'error')
            for rid in ('a', 'b'):
                self.assertEqual(send({'op': 'reconcile', 'repository': rid, 'status': 'reviewed', 'report': str(report), 'decisions': []})['status'], 'reconciled')
            self.assertEqual(send({'op': 'finish'})['status'], 'completed' if complete else 'completed-with-deferrals')
            ledger = json.loads(next((f.root / 'state').glob('ledger-v2-*.json')).read_text())
            self.assertEqual(bool(ledger['repositories']['a']['pending']), not complete)


if __name__ == '__main__':
    unittest.main()
