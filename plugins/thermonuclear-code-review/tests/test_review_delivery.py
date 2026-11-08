# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Deterministic receipt handoffs; no live provider or operational effects."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


DELIVERY = module('review_delivery', ROOT / 'scripts/review-delivery.py')
CYCLE_TESTS = module('delivery_cycle_tests', ROOT / 'tests/test_review_cycle.py')
ORIGIN = {'host': 'github.com', 'id': 101, 'name': 'example/source'}
TARGET = {'host': 'github.com', 'id': 102, 'name': 'example/consumer'}
HEAD, BASE, MERGE = 'a' * 40, 'b' * 40, 'c' * 40


def fixture(root, run='one', *, completed=True, companion=False, previous=None):
    directory = root / run
    directory.mkdir()
    report = directory / 'report.md'
    report.write_text('Independent review and source-linked test evidence')
    atom = {'path': 'report.md', 'sha256': hashlib.sha256(report.read_bytes()).hexdigest()}
    gate = {'head': HEAD, 'base_head': BASE, 'tests_passed': True, 'dependencies_ready': True,
            'base_reassessed': True, 'expected_head_guard': True, 'report': atom}
    pr = {'number': 1, 'head': HEAD, 'url': 'https://github.com/example/source/pull/1',
          'issue_ids': ['finding'], 'draft': False, 'delivery_state': 'merged', 'merge_commit': MERGE,
          'merge_gate': gate, 'final_review': {'head': HEAD, 'approved': True, 'report': atom}}
    requirements = [{'id': 'source', 'finding': 'finding', 'repository': 'source', 'role': 'primary', 'number': 1,
                     'owner': 'review-and-repair', 'reason': 'source repair', 'origin_identity': ORIGIN, 'repository_identity': ORIGIN},
                    {'id': 'catalog', 'finding': 'finding', 'repository': 'consumer', 'role': 'companion',
                     'number': 2 if companion else None, 'owner': 'review-and-repair', 'reason': 'pin approved source',
                     'origin_identity': ORIGIN, 'repository_identity': TARGET}]
    value = {'schema_version': 1, 'delivery_contract_version': 1, 'run_id': run, 'started_at': run,
             'status': 'completed' if completed else 'incomplete',
             'selected_issues': [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'finding', 'repository': 'source', 'summary': 'canonical defect'}],
             'delivery_requirements': requirements,
             'repositories': {'source': {'repository_identity': ORIGIN}, 'consumer': {'repository_identity': TARGET}},
             'records': {'source': {'prs': [pr]}, 'consumer': {'prs': []}}}
    if companion:
        other = copy.deepcopy(pr)
        other.update(number=2, url='https://github.com/example/consumer/pull/2', companion_issue_ids=['finding'])
        del other['issue_ids']
        value['records']['consumer']['prs'] = [other]
    path = directory / 'receipt.json'
    path.write_text(json.dumps(value))
    return path, value


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_explicit_correction_preserves_both_prs_and_revalidates_provenance(self):
        first, _ = fixture(self.root, 'one', companion=True)
        second, raw = fixture(self.root, 'two', companion=True)
        raw['delivery_requirements'][0]['number'] = 3
        raw['records']['source']['prs'][0].update(number=3, url='https://github.com/example/source/pull/3')
        second.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            DELIVERY.export([first, second])
        correction = {'schema_version': 1, 'kind': 'delivery-label-correction',
                      'source': {'path': str(second.resolve()), 'sha256': DELIVERY.sha(second), 'run_id': 'two'},
                      'delivery': raw['delivery_requirements'][0], 'new_id': 'source-pr3', 'reason': 'distinct recurrence'}
        path = self.root / 'correction.json'
        path.write_text(json.dumps(correction))
        result = DELIVERY.export([first, second], [path])
        self.assertEqual({item['number'] for item in result['deliveries'] if item['role'] == 'primary'}, {1, 3})
        self.assertEqual(DELIVERY.validate(result), result)
        cli = subprocess.run([sys.executable, str(ROOT / 'scripts/review-delivery.py'), 'export',
                              '--correction', str(path), str(first), str(second)], capture_output=True, text=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)
        for mutation, error in (({'new_id': 'catalog'}, 'already declared'),
                                ({'source': {**correction['source'], 'sha256': 'f' * 64}}, 'source receipt/hash'),
                                ({'source': {**correction['source'], 'run_id': 'one'}}, 'source receipt/hash'),
                                ({'delivery': {**correction['delivery'], 'repository_identity': TARGET}}, 'declaration differs')):
            path.write_text(json.dumps({**correction, **mutation}))
            with self.assertRaisesRegex(ValueError, error):
                DELIVERY.export([first, second], [path])
            with self.assertRaisesRegex(ValueError, 'correction hash/path'):
                DELIVERY.validate(result)
        path.write_text(json.dumps(correction))
        with self.assertRaisesRegex(ValueError, 'source receipt/hash'):
            DELIVERY.export([first], [path])
        with self.assertRaisesRegex(ValueError, 'duplicate|already declared'):
            DELIVERY.export([first, second], [path, path])
        self.assertEqual(json.loads(second.read_text()), raw)
        for malformed in ({**correction, 'unexpected': True}, {**correction, 'schema_version': True},
                          {key: value for key, value in correction.items() if key != 'reason'}):
            path.write_text(json.dumps(malformed))
            with self.assertRaisesRegex(ValueError, 'invalid delivery label correction'):
                DELIVERY.export([first, second], [path])
        # A genuinely different earlier target cannot be renamed into a recurrence.
        earlier = json.loads(first.read_text())
        earlier['delivery_requirements'][0]['repository_identity'] = TARGET
        first.write_text(json.dumps(earlier))
        path.write_text(json.dumps(correction))
        with self.assertRaisesRegex(ValueError, 'same-repository delivery label collision'):
            DELIVERY.export([first, second], [path])

    def test_resident_rejects_recurrent_label_before_save_and_finish(self):
        case = CYCLE_TESTS.CycleTests('runTest')
        case.setUp()
        case.provider.identities = {'a': ORIGIN, 'b': TARGET}
        self.addCleanup(case.doCleanups)
        cycle = case.start()
        for rid, repo in cycle.receipt['repositories'].items():
            repo['repository_identity'] = ORIGIN if rid == 'a' else TARGET
        case.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve recurrence', 'scope': 'source'}],
                             'id': 'finding', 'repository': 'a', 'summary': 'recurrence'}])
        item = {'id': 'source', 'finding': 'finding', 'repository': 'a', 'role': 'primary',
                'number': 3, 'owner': 'review-and-repair', 'reason': 'new recurrence'}
        old, _ = fixture(cycle.state / 'runs', 'old', companion=True)
        for number in (3, None):
            with self.assertRaisesRegex(CYCLE_TESTS.CYCLE.CycleError, 'historical delivery label'):
                cycle.declare_deliveries({'deliveries': [{**item, 'number': number}]})
        self.assertEqual(cycle.receipt['delivery_requirements'], [])
        cycle.declare_deliveries({'deliveries': [{**item, 'id': 'source-pr3'}]})
        self.assertEqual(cycle.receipt['delivery_requirements'][0]['number'], 3)
        cycle.receipt['delivery_requirements'][0]['id'] = 'source'
        with self.assertRaisesRegex(CYCLE_TESTS.CYCLE.CycleError, 'historical delivery label'):
            cycle.finish()

    def test_empty_export_cli_has_no_claims_and_cannot_forge_delivery(self):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/review-delivery.py'), 'export'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        empty = json.loads(result.stdout)
        self.assertNotIn('corrections', empty)
        self.assertEqual(DELIVERY.validate(empty), DELIVERY.export([]))
        self.assertTrue(all(empty[key] == [] for key in ('sources', 'findings', 'deliveries', 'unverified_legacy')))
        first, _ = fixture(self.root)
        forged = DELIVERY.export([first])
        forged['sources'] = []
        with self.assertRaisesRegex(ValueError, 'differs from source receipts'):
            DELIVERY.validate(forged)

    def test_missing_companion_and_multi_run_resume_preserve_requirement(self):
        first, _ = fixture(self.root)
        initial = DELIVERY.export([first])
        self.assertEqual(initial['findings'][0]['state'], 'pending')
        self.assertIn('no recorded PR', next(d['reason'] for d in initial['deliveries'] if d['role'] == 'companion'))
        second, _ = fixture(self.root, 'two', companion=True)
        final = DELIVERY.export([first, second])
        self.assertEqual(final['findings'][0]['state'], 'source-verified')
        self.assertEqual(DELIVERY.validate(final), final)
        self.assertEqual(DELIVERY.export([first, second]), final)
        # A later run cannot erase a required companion by omitting it.
        third, raw = fixture(self.root, 'zzz', completed=False)
        raw['delivery_requirements'] = []
        third.write_text(json.dumps(raw))
        pending = DELIVERY.export([first, second, third])
        self.assertEqual(len(pending['deliveries']), 2)
        self.assertEqual(pending['findings'][0]['state'], 'pending')
        self.assertIn('interrupted', next(d['reason'] for d in pending['deliveries'] if d['role'] == 'primary'))

    def test_unreviewed_stale_draft_and_interrupted_evidence_stay_pending(self):
        path, raw = fixture(self.root, companion=True)
        for state in ('deferred-draft', 'deferred-ready', 'merged-primary'):
            value = copy.deepcopy(raw)
            value['records']['consumer']['prs'][0]['delivery_state'] = state
            path.write_text(json.dumps(value))
            self.assertEqual(DELIVERY.export([path])['findings'][0]['state'], 'pending')
        raw['records']['consumer']['prs'][0]['final_review']['head'] = 'd' * 40
        path.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, 'stale'):
            DELIVERY.export([path])

    def test_unknown_versions_tampering_and_repository_collision_reject(self):
        path, raw = fixture(self.root, companion=True)
        export = DELIVERY.export([path])
        boolean_version = copy.deepcopy(export)
        boolean_version['completion_contract_version'] = True
        with self.assertRaisesRegex(ValueError, 'unsupported export'):
            DELIVERY.validate(boolean_version)
        forged = copy.deepcopy(export)
        forged['findings'][0]['state'] = 'complete'
        with self.assertRaisesRegex(ValueError, 'differs'):
            DELIVERY.validate(forged)
        for field in ('schema_version', 'delivery_contract_version'):
            changed = {**raw, field: 99}
            path.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, 'unsupported'):
                DELIVERY.export([path])
        path.write_text(json.dumps(raw))
        (path.parent / 'report.md').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'hash/path'):
            DELIVERY.export([path])
        # Same repo name and PR number with a different stable ID never fills a requirement.
        raw['repositories']['consumer']['repository_identity'] = {**TARGET, 'id': 999}
        raw['records']['source']['prs'] = []
        path.write_text(json.dumps(raw))
        result = DELIVERY.export([path])
        self.assertTrue(all(d['state'] == 'pending' for d in result['deliveries']))

    def test_legacy_receipts_preserved_without_inventing_identity_or_delivery(self):
        path, raw = fixture(self.root)
        del raw['delivery_contract_version']
        for repo in raw['repositories'].values():
            repo.clear()
        path.write_text(json.dumps(raw))
        result = DELIVERY.export([path])
        self.assertTrue(result['unverified_legacy'])
        self.assertFalse(result['deliveries'])
        self.assertEqual(json.loads(path.read_text()), raw)

    def test_resident_declaration_persists_missing_companion_and_forbids_rebind(self):
        case = CYCLE_TESTS.CycleTests('runTest')
        case.setUp()
        case.provider.identities = {'a': ORIGIN, 'b': TARGET}
        self.addCleanup(case.doCleanups)
        cycle = case.start()
        for rid, repo in cycle.receipt['repositories'].items():
            repo['repository_identity'] = ORIGIN if rid == 'a' else TARGET
        case.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'finding', 'repository': 'a', 'summary': 'fixture'}])
        item = {'id': 'catalog', 'finding': 'finding', 'repository': 'b', 'role': 'companion',
                'number': None, 'owner': 'review-and-repair', 'reason': 'required pin update missing'}
        cycle.handle({'op': 'declare-deliveries', 'deliveries': [item]})
        with self.assertRaisesRegex(CYCLE_TESTS.CYCLE.CycleError, 'cannot be rebound'):
            cycle.declare_deliveries({'deliveries': [{**item, 'repository': 'a'}]})
        case.record(cycle, 'a', status='deferred', issues=[{'id': 'finding', 'status': 'deferred'}], reason='missing companion')
        case.record(cycle, 'b')
        case.reconcile_deferred(cycle)
        cycle.finish()
        restored = case.start()
        self.assertEqual(restored.receipt['delivery_requirements'][0]['number'], None)
        self.assertTrue(restored.receipt['repositories']['a']['selected'])
        self.assertTrue(restored.receipt['repositories']['b']['selected'])

    def test_repository_provider_rejects_archived_or_renamed_identity_with_reads_only(self):
        provider = CYCLE_TESTS.CYCLE.Provider()
        for value in ({'id': 101, 'full_name': 'example/source', 'archived': True},
                      {'id': 101, 'full_name': 'example/archive', 'archived': False}):
            with patch.object(CYCLE_TESTS.CYCLE, 'command', return_value=json.dumps(value)):
                with self.assertRaisesRegex(CYCLE_TESTS.CYCLE.CycleError, 'identity'):
                    provider.repository_identity('https://github.com/example/source.git')
        with patch.object(CYCLE_TESTS.CYCLE, 'command', return_value=json.dumps({'id': 101, 'full_name': 'example/source', 'archived': False})) as command:
            self.assertEqual(provider.repository_identity('https://github.com/example/source.git'), ORIGIN)
            self.assertEqual(command.call_args.args[0], ['gh', 'api', '--hostname', 'github.com', 'repos/example/source'])

    def test_real_resident_missing_companion_then_continuation_then_settled_noop(self):
        case = CYCLE_TESTS.CycleTests('runTest')
        case.setUp()
        case.provider.identities = {'a': ORIGIN, 'b': TARGET}
        self.addCleanup(case.doCleanups)
        identities = {'a': {**ORIGIN, 'name': 'owner/a'}, 'b': {**TARGET, 'name': 'owner/b'}}
        case.resolved['values']['max_filed_issues'] = 0
        for repo in case.resolved['repositories']:
            repo['model_assignments']['roles']['investigator'] = {'model': 'fixture', 'reasoning_effort': 'medium'}
        prepare = case.provider.prepare
        case.provider.prepare = lambda repo, run, path: {**prepare(repo, run, path), 'repository_identity': identities[repo['id']]}
        first, primary, source_merge = case.merge_fixture()
        declarations = [{'id': 'primary', 'finding': 'one', 'repository': 'a', 'role': 'primary', 'number': 1,
                         'owner': 'review-and-repair', 'reason': 'source repair'},
                        {'id': 'catalog', 'finding': 'one', 'repository': 'b', 'role': 'companion', 'number': None,
                         'owner': 'review-and-repair', 'reason': 'catalog missing'}]
        first.declare_deliveries({'deliveries': declarations})
        case.record_merge(first, primary)
        case.record(first, 'b')
        case.reconcile_deferred(first)
        self.assertEqual(first.finish()['status'], 'completed-with-deferrals')
        first_path = first.run_dir / 'receipt.json'
        self.assertEqual(DELIVERY.export([first_path])['findings'][0]['state'], 'pending')
        intake = case.start(mode='intake', repository='b')
        case.select(intake)
        case.record(intake, 'b')
        self.assertEqual(intake.finish()['status'], 'completed-with-deferrals')
        self.assertEqual(len(json.loads(intake.ledger_path.read_text())['repositories']['b']['delivery_requirements']), 1)
        second = case.start()
        case.select(second, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'resume catalog'}])
        second.declare_deliveries({'deliveries': [{**declarations[1], 'number': 2}]})
        report = second.run_dir / 'resume.md'
        report.write_text('Independent current head review and test evidence')
        historical = {**primary, 'delivery_state': 'merged-primary',
                      'final_review': {**primary['final_review'], 'report': str(report)}}
        companion = {**primary, 'number': 2, 'expected_head': 'c' * 40, 'companion_issue_ids': ['one'],
                     'merge_gate': {**primary['merge_gate'], 'head': 'c' * 40, 'report': str(report)},
                     'final_review': {'head': 'c' * 40, 'approved': True, 'report': str(report)}}
        del companion['issue_ids']
        companion_merge = {**source_merge, 'number': 2, 'head': 'c' * 40, 'base_repository': 'owner/b',
                           'url': 'https://github.com/owner/b/pull/2', 'merge_commit': 'e' * 40}
        case.provider.merged_pr = lambda remote, number: copy.deepcopy(source_merge if number == 1 else companion_merge)
        case.provider.commit_parents = lambda remote, head: [CYCLE_TESTS.SHA, 'b' * 40 if head == 'd' * 40 else 'c' * 40]
        case.record(second, 'a', status='pr-open', issues=[{'id': 'one', 'status': 'pr-open'}], prs=[historical],
                    pending_resolutions=[{'id': 'one', 'reason': 'source verified; companion completed'}])
        case.record(second, 'b', status='merged', prs=[companion])
        case.reconcile_deferred(second)
        self.assertEqual(second.finish()['status'], 'completed')
        second_path = second.run_dir / 'receipt.json'
        delivered = DELIVERY.export([first_path, second_path])
        self.assertEqual(delivered['findings'][0]['state'], 'source-verified')
        source = next(item for item in delivered['deliveries'] if item['role'] == 'primary')
        self.assertEqual(source['evidence']['run_id'], first.run_id)
        third = case.start()
        self.assertFalse(third.receipt['delivery_requirements'])
        self.assertFalse(any(repo['selected'] for repo in third.receipt['repositories'].values()))
        case.select(third)
        self.assertEqual(third.finish()['status'], 'completed')
        self.assertEqual(DELIVERY.export([first_path, second_path, third.run_dir / 'receipt.json'])['findings'][0]['state'], 'source-verified')
        settled_intake = case.start(mode='intake', repository='b')
        self.assertFalse(settled_intake.receipt['delivery_requirements'])
        case.select(settled_intake)
        case.record(settled_intake, 'b')
        self.assertEqual(settled_intake.finish()['status'], 'completed')

    def test_concurrent_requirements_with_same_local_label_are_preserved(self):
        case = CYCLE_TESTS.CycleTests('runTest')
        case.setUp()
        case.provider.identities = {'a': ORIGIN, 'b': TARGET}
        self.addCleanup(case.doCleanups)
        case.resolved['values']['max_filed_issues'] = 0
        for repo in case.resolved['repositories']:
            repo['model_assignments']['roles']['investigator'] = {'model': 'fixture', 'reasoning_effort': 'medium'}
        cycle = case.start()
        cycle.receipt['repositories']['a']['repository_identity'] = ORIGIN
        cycle.receipt['repositories']['b']['repository_identity'] = TARGET
        case.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'first'}, {'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'two', 'repository': 'a', 'summary': 'second'}])
        item = {'id': 'catalog', 'finding': 'one', 'repository': 'b', 'role': 'companion', 'number': None,
                'owner': 'review-and-repair', 'reason': 'missing'}
        cycle.declare_deliveries({'deliveries': [item, {**item, 'finding': 'two'}]})
        self.assertEqual(len(cycle.receipt['delivery_requirements']), 2)
        case.record(cycle, 'a', status='deferred', issues=[{'id': value, 'status': 'deferred'} for value in ('one', 'two')], reason='missing deliveries')
        case.record(cycle, 'b')
        case.reconcile_deferred(cycle)
        cycle.finish()
        intake = case.start(mode='intake', repository='b')
        case.select(intake)
        case.record(intake, 'b')
        live = json.loads(intake.ledger_path.read_text())
        third = {**live['repositories']['b']['delivery_requirements'][0], 'finding': 'three'}
        live['repositories']['b']['delivery_requirements'].append(third)
        intake.ledger_path.write_text(json.dumps(live))
        intake.finish()
        retained = json.loads(intake.ledger_path.read_text())['repositories']['b']['delivery_requirements']
        self.assertEqual({item['finding'] for item in retained}, {'one', 'two', 'three'})
        # Reused aliases cannot settle or rebind an obligation to a new provider repository.
        rebound = case.start()
        case.select(rebound, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'one', 'repository': 'a', 'summary': 'same finding'}])
        rebound.receipt['repositories']['a']['repository_identity'] = ORIGIN
        rebound.receipt['repositories']['b']['repository_identity'] = {**TARGET, 'id': 999}
        with self.assertRaisesRegex(CYCLE_TESTS.CYCLE.CycleError, 'cannot be rebound'):
            rebound.declare_deliveries({'deliveries': [{**item, 'number': 1}]})

    def test_actual_existing_pr_merge_exports_delivery_without_finding(self):
        case = CYCLE_TESTS.CycleTests('runTest')
        case.setUp()
        case.provider.identities = {'a': ORIGIN, 'b': TARGET}
        self.addCleanup(case.doCleanups)
        cycle, pr, _ = case.merge_fixture(existing=True)
        cycle.receipt['repositories']['a']['repository_identity'] = {**ORIGIN, 'name': 'owner/a'}
        cycle.receipt['repositories']['b']['repository_identity'] = {**TARGET, 'name': 'owner/b'}
        case.record_merge(cycle, pr, existing=True)
        case.record(cycle, 'b')
        CYCLE_TESTS.CYCLE.reconciliation.snapshot(cycle)
        for rid in ('a', 'b'):
            CYCLE_TESTS.CYCLE.reconciliation.record(cycle, {'repository': rid, 'status': 'reviewed', 'report': str(cycle.run_dir / 'merge.md'), 'decisions': []})
        cycle.finish()
        result = DELIVERY.export([cycle.run_dir / 'receipt.json'])
        self.assertFalse(result['findings'])
        self.assertEqual(result['deliveries'][0]['role'], 'existing')
        self.assertEqual(result['deliveries'][0]['state'], 'source-verified')

    def test_real_disproved_candidate_and_legacy_noop_claim_no_delivery(self):
        case = CYCLE_TESTS.CycleTests('runTest')
        case.setUp()
        case.provider.identities = {'a': ORIGIN, 'b': TARGET}
        self.addCleanup(case.doCleanups)
        cycle = case.start()
        cycle.receipt['repositories']['a']['repository_identity'] = {**ORIGIN, 'name': 'owner/a'}
        cycle.receipt['repositories']['b']['repository_identity'] = {**TARGET, 'name': 'owner/b'}
        case.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'candidate', 'repository': 'a', 'summary': 'attempted disproof'}])
        case.record(cycle, 'a', issues=[{'id': 'candidate', 'status': 'not-actionable', 'reason': 'existing protection disproves trigger'}])
        case.record(cycle, 'b')
        case.reconcile_deferred(cycle)
        cycle.finish()
        result = DELIVERY.export([cycle.run_dir / 'receipt.json'])
        self.assertEqual(result['findings'][0]['state'], 'not-actionable')
        self.assertTrue(result['findings'][0]['disposition_evidence']['reports'])
        self.assertFalse(result['deliveries'])
        noop = case.start()
        case.complete_clean(noop)
        old_path = noop.run_dir / 'receipt.json'
        legacy = json.loads(old_path.read_text())
        legacy.pop('delivery_contract_version')
        for repo in legacy['repositories'].values():
            repo.pop('repository_identity', None)
        old_path.write_text(json.dumps(legacy))
        self.assertFalse(DELIVERY.export([old_path])['unverified_legacy'])
        self.assertEqual(DELIVERY.export([cycle.run_dir / 'receipt.json', old_path])['findings'][0]['state'], 'not-actionable')

    def test_not_actionable_cannot_erase_declared_pending_companion(self):
        case = CYCLE_TESTS.CycleTests('runTest')
        case.setUp()
        case.provider.identities = {'a': ORIGIN, 'b': TARGET}
        self.addCleanup(case.doCleanups)
        cycle = case.start()
        cycle.receipt['repositories']['a']['repository_identity'] = ORIGIN
        cycle.receipt['repositories']['b']['repository_identity'] = TARGET
        case.select(cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'candidate', 'repository': 'a', 'summary': 'candidate'}])
        cycle.declare_deliveries({'deliveries': [{'id': 'consumer', 'finding': 'candidate', 'repository': 'b',
            'role': 'companion', 'number': None, 'owner': 'review-and-repair', 'reason': 'required consumer'}]})
        case.record(cycle, 'a', issues=[{'id': 'candidate', 'status': 'not-actionable', 'reason': 'candidate disproved but prior delivery needs reconciliation'}])
        case.record(cycle, 'b')
        case.reconcile_deferred(cycle)
        self.assertEqual(cycle.finish()['status'], 'completed-with-deferrals')
        result = DELIVERY.export([cycle.run_dir / 'receipt.json'])
        self.assertEqual(result['findings'][0]['state'], 'pending')
        self.assertEqual(result['deliveries'][0]['state'], 'pending')


if __name__ == '__main__':
    unittest.main()
