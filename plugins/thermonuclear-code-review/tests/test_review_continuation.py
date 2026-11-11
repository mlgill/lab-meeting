# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Runs continued from their receipt: durable progress, each step in a new OS process, repair ownership in the receipt."""
import copy
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import unittest
from unittest.mock import patch
import test_review_cycle as fixture

CYCLE = fixture.CYCLE
ISSUE = {'id': 'fix', 'repository': 'a', 'summary': 'Fixture repair',
         'acceptance_criteria': [{'id': 'source', 'scope': 'source', 'description': 'Resolve the synthetic source defect'}]}
DELIVERY = {'id': 'source', 'finding': 'fix', 'repository': 'a', 'role': 'primary', 'number': 1,
            'owner': 'review-and-repair', 'reason': 'source repair'}


def reconcile(f, cycle):
    report = cycle.run_dir / 'reconciliation.md'
    report.write_text('Owned source and open PRs checked; no open issue needs a disposition.')
    return cycle.handle({'op': 'reconcile', 'repository': 'a', 'status': 'reviewed', 'report': str(report), 'decisions': []})


# One complete repair run. Every prefix is a point at which the driving session can vanish.
STEPS = [
    lambda f, cycle: cycle.handle({'op': 'acquire-repair', 'repositories': ['a']}),
    lambda f, cycle: cycle.handle({'op': 'select', 'issues': [ISSUE]}),
    lambda f, cycle: cycle.handle({'op': 'declare-deliveries', 'deliveries': [DELIVERY]}),
    lambda f, cycle: f.record(cycle, 'a', status='pr-open', issues=[{'id': 'fix', 'status': 'pr-open'}],
                              prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['fix']}]),
    lambda f, cycle: f.record(cycle, 'b'),
    lambda f, cycle: cycle.handle({'op': 'reconciliation-snapshot'}),
    reconcile,
    lambda f, cycle: cycle.handle({'op': 'finish'}),
]
# The deterministic answer to "what is the next step" after each prefix of STEPS.
NEXT = [
    ('review', {'op': 'select'}),
    ('review', {'op': 'select'}),
    ('delivery', {'op': 'record', 'repositories': ['a', 'b']}),
    ('delivery', {'op': 'record', 'repositories': ['a', 'b']}),
    ('delivery', {'op': 'record', 'repositories': ['b']}),
    ('delivery', {'op': 'reconciliation-snapshot'}),
    ('reconciliation', {'op': 'reconcile', 'repositories': ['a']}),
    ('finish', {'op': 'finish'}),
    ('finish', None),
]


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.provider.add_pr()
        self.state = Path(self.f.resolved['values']['state_dir'])

    def resolver(self, path, job):
        return copy.deepcopy(self.f.resolved)

    def load(self, run_id):
        cycle = CYCLE.Cycle.load(self.f.config, 'weekly', run_id, plugin_root=self.f.plugin,
                                 resolver=self.resolver, provider=self.f.provider)
        self.f.cycles.append(cycle)
        return cycle

    def receipt(self, run_id):
        return json.loads((self.state / 'runs' / run_id / 'receipt.json').read_text())

    def status(self, run_id=None):
        return CYCLE.run_status(self.f.config, 'weekly', run_id, plugin_root=self.f.plugin, resolver=self.resolver)

    def ledger(self):
        return json.loads(next(self.state.glob('ledger-v2-*.json')).read_text())

    def process(self, body):
        """Run body(emit, wait) in a separate OS process."""
        read_fd, write_fd = os.pipe()
        go_read, go_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            os.close(go_write)
            for old in self.f.cycles:  # Close inherited descriptors; never unlock the parent's run locks.
                if old.lock is not None:
                    old.lock.close()
            self.f.cycles = []
            try:
                with os.fdopen(write_fd, 'w') as output, os.fdopen(go_read) as control:
                    def emit(value):
                        output.write(json.dumps(value) + '\n')
                        output.flush()
                    body(emit, control.readline)
                os._exit(0)
            except BaseException as error:
                os.write(write_fd, (json.dumps({'error': repr(error)}) + '\n').encode())
                os._exit(1)
        os.close(write_fd)
        os.close(go_read)
        output, control = os.fdopen(read_fd), os.fdopen(go_write, 'w')
        reaped = []

        def end(sig=None):
            if not reaped:
                if sig is not None:
                    os.kill(pid, sig)
                reaped.append(os.waitpid(pid, 0)[1])
            return reaped[0]

        def cleanup():
            end(signal.SIGKILL)
            output.close()
            control.close()
        self.addCleanup(cleanup)

        def receive():
            value = json.loads(output.readline())
            self.assertNotIn('error', value)
            return value
        return receive, control, end

    def killed_after(self, count):
        """Start a run in another process, apply STEPS[:count], then SIGKILL that process."""
        def body(emit, wait):
            cycle = self.f.start()
            for step in STEPS[:count]:
                step(self.f, cycle)
            emit({'run_id': cycle.run_id})
            wait()
        receive, control, end = self.process(body)
        run_id = receive()['run_id']
        self.assertEqual(end(signal.SIGKILL), signal.SIGKILL)
        return run_id

    def uninterrupted_ledger(self):
        cycle = self.f.start()
        for step in STEPS:
            step(self.f, cycle)
        ledger = json.dumps(self.ledger()).replace(cycle.run_id, 'RUN')
        shutil.rmtree(self.state)
        return ledger, cycle.receipt['status']

    def test_killed_process_continues_one_process_per_step_with_ledger_equal_to_uninterrupted_run(self):
        expected, expected_status = self.uninterrupted_ledger()
        self.assertEqual(json.loads(expected)['repositories']['a']['awaiting_prs'][0]['number'], 1)
        for count in range(len(STEPS)):
            with self.subTest(completed_operations=count):
                run_id = self.killed_after(count)
                # The kill ran no shutdown code: only per-operation state survives.
                receipt = json.loads((self.state / 'runs' / run_id / 'receipt.json').read_text())
                self.assertEqual(receipt['status'], 'incomplete')
                self.assertNotIn('ended_at', receipt)
                self.assertEqual(receipt['progress'], dict(zip(('phase', 'next'), NEXT[count])))
                run = self.status(run_id)['runs'][0]
                self.assertEqual((run['phase'], run['next']), NEXT[count])
                self.assertTrue(run['resumable'])
                self.assertEqual(self.status()['runs'], [run])
                if count > 2:
                    self.assertEqual(run['deliveries'], [{key: DELIVERY[key] for key in ('id', 'finding', 'repository', 'role', 'number')}])
                if count > 3:
                    # The PR is in run state and in the ledger at record, long before finish.
                    self.assertEqual(run['prs']['a'][0]['number'], 1)
                    self.assertEqual(self.ledger()['repositories']['a']['awaiting_prs'][0]['head'], 'b' * 40)
                    self.assertIsNone(self.ledger()['repositories']['a']['fingerprint'])

                # Every remaining step is its own process: load from the receipt, one operation, exit.
                for index in range(count, len(STEPS)):
                    def body(emit, wait):
                        cycle = CYCLE.Cycle.load(self.f.config, 'weekly', run_id, plugin_root=self.f.plugin,
                                                 resolver=self.resolver, provider=self.f.provider)
                        position = cycle.summary()
                        STEPS[index](self.f, cycle)
                        emit({'phase': position['phase'], 'next': position['next'], 'status': cycle.receipt['status']})
                        cycle.detach()
                    receive, control, end = self.process(body)
                    result = receive()
                    self.assertEqual(end(), 0)
                    self.assertEqual((result['phase'], result['next']), NEXT[index])
                self.assertEqual(result['status'], expected_status)
                self.assertEqual(json.dumps(self.ledger()).replace(run_id, 'RUN'), expected)
                final = self.status(run_id)['runs'][0]
                self.assertEqual((final['phase'], final['next'], final['resumable']), ('finish', None, False))
                self.assertEqual(self.status()['runs'], [])
                shutil.rmtree(self.state)

    def test_repair_ownership_lives_in_the_receipt_until_snapshot_finish_or_abort(self):
        for ending, count in (('abort', 2), ('reconciliation-snapshot', 6), ('finish', 8)):
            with self.subTest(released_by=ending):
                def body(emit, wait):
                    cycle = self.f.start()
                    for step in STEPS[:min(count, 5)]:
                        step(self.f, cycle)
                    emit({'run_id': cycle.run_id})
                receive, control, end = self.process(body)
                run_id = receive()['run_id']
                self.assertEqual(end(), 0)
                # The owning process is gone; the receipt alone carries ownership.
                repair = self.receipt(run_id)['repair']
                self.assertEqual((repair['permission'], repair['owner'], repair['owner_run'], repair['repositories']),
                                 ('authorized', True, run_id, ['a']))
                self.assertIn('started_at', repair)
                self.assertEqual(self.f.start().acquire_repair(['a']), {'permission': 'busy', 'owner': False, 'held_by': [run_id]})
                self.assertEqual(self.f.start().acquire_repair(['a', 'b'])['permission'], 'busy')
                disjoint = self.f.start()
                self.assertTrue(disjoint.acquire_repair(['b'])['owner'])
                disjoint.handle({'op': 'abort'})
                cycle = self.load(run_id)
                if ending == 'abort':
                    cycle.handle({'op': 'abort'})
                else:
                    for step in STEPS[5:count]:
                        step(self.f, cycle)
                    cycle.detach()
                self.assertFalse(self.receipt(run_id)['repair']['owner'])
                self.assertTrue(self.f.start().acquire_repair(['a'])['owner'])
                for cycle in self.f.cycles:
                    cycle.detach()
                self.f.cycles.clear()
                shutil.rmtree(self.state)

    def test_take_over_is_explicit_and_ends_the_other_runs_ownership_in_its_receipt(self):
        abandoned = self.f.start()
        for step in STEPS[:2]:
            step(self.f, abandoned)
        later = self.f.start()
        self.assertEqual(later.acquire_repair(['a']), {'permission': 'busy', 'owner': False, 'held_by': [abandoned.run_id]})
        with self.assertRaisesRegex(CYCLE.CycleError, 'final'):
            later.acquire_repair(['a'])
        # While the owner has an operation in progress it cannot be displaced, and nothing changes.
        before = (abandoned.run_dir / 'receipt.json').read_bytes()
        with self.assertRaisesRegex(CYCLE.Busy, f'run {abandoned.run_id} owns repair and has an operation in progress'):
            later.acquire_repair(['a'], take_over=True)
        self.assertEqual((abandoned.run_dir / 'receipt.json').read_bytes(), before)
        self.assertEqual(later.receipt['repair']['permission'], 'busy')
        abandoned.detach()
        later.detach()
        request = json.dumps({'op': 'acquire-repair', 'repositories': ['a']})
        code, reply = self.f.command('op', '--run-id', later.run_id, '--take-over', request)
        self.assertEqual((code, reply), (0, {'permission': 'authorized', 'owner': True, 'context_refreshed': True}))
        repair = self.receipt(abandoned.run_id)['repair']
        self.assertEqual((repair['permission'], repair['owner'], repair['taken_over_by']), ('taken-over', False, later.run_id))
        self.assertEqual(self.receipt(later.run_id)['repair']['owner_run'], later.run_id)
        self.assertEqual(self.f.start().acquire_repair(['a'])['held_by'], [later.run_id])
        # The displaced run can no longer deliver; it still accounts for its work and needs no reconciliation pass.
        displaced = self.load(abandoned.run_id)
        with self.assertRaisesRegex(CYCLE.CycleError, 'repair ownership'):
            STEPS[2](self.f, displaced)
        with self.assertRaisesRegex(CYCLE.CycleError, 'authorized repair owner'):
            STEPS[3](self.f, displaced)
        self.f.record(displaced, 'a', status='deferred', reason='Repair ownership was taken over', issues=[{'id': 'fix', 'status': 'deferred'}])
        self.f.record(displaced, 'b')
        self.assertEqual(displaced.summary()['next'], {'op': 'finish'})
        self.assertEqual(displaced.finish()['status'], 'completed-with-deferrals')
        self.assertEqual(self.f.start().acquire_repair(['a'])['held_by'], [later.run_id])

    def test_receipt_ended_by_an_earlier_release_takes_its_repair_ownership_again_unless_another_run_holds_it(self):
        run_id = self.killed_after(2)
        path = self.state / 'runs' / run_id / 'receipt.json'
        receipt = self.receipt(run_id)
        # As an earlier release left it: its process dropped the repair lock and recorded an end when its input closed.
        del receipt['repair']['owner_run']
        receipt['repair']['owner'] = False
        receipt.update(ended_at=receipt['started_at'], end_reason='stdin EOF before finish', takeover='unavailable',
                       takeover_error='resident opened no control channel',
                       resumed_by=[{'at': receipt['started_at'], 'host_application': {'value': 'unknown', 'source': 'absent'}}])
        CYCLE.write_json(path, receipt)
        before = path.read_bytes()
        run = self.status(run_id)['runs'][0]
        self.assertEqual((run['resumable'], run['next'], run['end_reason']),
                         (True, {'op': 'record', 'repositories': ['a', 'b']}, 'stdin EOF before finish'))
        other = self.f.start()
        self.assertTrue(other.acquire_repair(['a'])['owner'])
        with self.assertRaisesRegex(CYCLE.Busy, 'now held by run ' + other.run_id):
            self.load(run_id)
        self.assertEqual(self.f.command('op', '--run-id', run_id, '{"op":"summary"}')[0], 75)
        self.assertEqual(path.read_bytes(), before)
        other.handle({'op': 'abort'})
        cycle = self.load(run_id)
        self.assertTrue(cycle.receipt['repair']['owner'])
        self.assertNotIn('end_reason', cycle.receipt)
        self.assertEqual(self.f.start().acquire_repair(['a'])['held_by'], [run_id])
        for step in STEPS[2:]:
            step(self.f, cycle)
        self.assertEqual(cycle.receipt['status'], 'completed-with-deferrals')

    def test_finished_aborted_unstarted_and_unknown_runs_are_not_resumable(self):
        finished = self.f.start()
        self.f.complete_clean(finished)
        aborted = self.f.start()
        aborted.handle({'op': 'abort'})
        self.f.provider.failed.update({'a', 'b'})
        legacy = self.f.start()
        legacy.close('incomplete', 'fixture interruption')
        receipt = json.loads((legacy.run_dir / 'receipt.json').read_text())
        del receipt['progress']  # A receipt written before progress existed, or by a failed startup.
        CYCLE.write_json(legacy.run_dir / 'receipt.json', receipt)
        self.assertEqual(json.loads((finished.run_dir / 'receipt.json').read_text())['state_format'], CYCLE.STATE_FORMAT)
        for cycle, reason in ((finished, 'already finished'), (aborted, 'explicitly aborted'), (legacy, 'never completed startup')):
            run = self.status(cycle.run_id)['runs'][0]
            self.assertFalse(run['resumable'])
            self.assertIn(reason, run['not_resumable'])
            before = (cycle.run_dir / 'receipt.json').read_bytes()
            with self.assertRaisesRegex(CYCLE.CycleError, reason):
                self.load(cycle.run_id)
            self.assertEqual((cycle.run_dir / 'receipt.json').read_bytes(), before)
        self.assertEqual({run['run_id'] for run in self.status()['runs']}, {aborted.run_id, legacy.run_id})
        for run_id in ('0' * 32, '../' + finished.run_id, None):
            with self.assertRaisesRegex(CYCLE.CycleError, 'unknown run|invalid run identity'):
                self.load(run_id)
        with self.assertRaisesRegex(CYCLE.CycleError, 'another job'):
            CYCLE.run_status(self.f.config, 'other-job', finished.run_id, plugin_root=self.f.plugin, resolver=self.resolver)

    def test_receipt_of_another_state_format_is_refused_naming_both_formats(self):
        run_id = self.killed_after(2)
        path = self.state / 'runs' / run_id / 'receipt.json'
        original = json.loads(path.read_text())
        for written in ('absent', CYCLE.STATE_FORMAT + 1, str(CYCLE.STATE_FORMAT)):
            receipt = copy.deepcopy(original)
            if written == 'absent':
                del receipt['state_format']  # Every receipt written before run state had a format.
            else:
                receipt['state_format'] = written
            CYCLE.write_json(path, receipt)
            before = path.read_bytes()
            message = f'receipt state format {written} cannot be read by this launcher, which reads state format {CYCLE.STATE_FORMAT}'
            for refused in (lambda: self.load(run_id), lambda: self.status(run_id)):
                with self.assertRaises(CYCLE.CycleError) as caught:
                    refused()
                self.assertEqual(str(caught.exception), message)
            self.assertEqual(self.status()['runs'], [{'run_id': run_id, 'receipt_path': str(path), 'resumable': False, 'not_resumable': message}])
            self.assertEqual(self.f.command('op', '--run-id', run_id, '{"op":"summary"}'), (2, {'status': 'error', 'error': message}))
            self.assertEqual(path.read_bytes(), before)
        CYCLE.write_json(path, original)
        self.assertEqual(self.load(run_id).summary()['next'], {'op': 'record', 'repositories': ['a', 'b']})

    def test_kill_between_record_ledger_write_and_receipt_save_continues_to_the_uninterrupted_ledger(self):
        expected, expected_status = self.uninterrupted_ledger()
        for moment in ('before', 'after'):
            with self.subTest(killed=moment + ' the ledger write'):
                def body(emit, wait):
                    cycle = self.f.start()
                    for step in STEPS[:3]:
                        step(self.f, cycle)
                    emit({'run_id': cycle.run_id})
                    write = CYCLE.write_json
                    def fatal(path, value):
                        if path == cycle.ledger_path:
                            if moment == 'after':
                                write(path, value)
                            os.kill(os.getpid(), signal.SIGKILL)
                        write(path, value)
                    with patch.object(CYCLE, 'write_json', side_effect=fatal):
                        STEPS[3](self.f, cycle)
                    emit({'error': 'record survived the injected kill'})
                receive, control, end = self.process(body)
                run_id = receive()['run_id']
                self.assertEqual(end(), signal.SIGKILL)
                receipt = json.loads((self.state / 'runs' / run_id / 'receipt.json').read_text())
                # The receipt named the write before the ledger changed.
                self.assertEqual(receipt['ledger_intent'], {'a': None})
                self.assertEqual(receipt['progress']['next'], {'op': 'record', 'repositories': ['b']})
                self.assertEqual(bool(list(self.state.glob('ledger-v2-*.json'))), moment == 'after')

                def resumed(emit, wait):
                    cycle = CYCLE.Cycle.load(self.f.config, 'weekly', run_id, plugin_root=self.f.plugin,
                                             resolver=self.resolver, provider=self.f.provider)
                    emit({'intent': cycle.receipt['ledger_intent'], 'awaiting': self.ledger()['repositories']['a']['awaiting_prs'][0]['number']})
                    for step in STEPS[4:]:
                        step(self.f, cycle)
                    emit({'status': cycle.receipt['status']})
                receive, control, end = self.process(resumed)
                self.assertEqual(receive(), {'intent': {}, 'awaiting': 1})
                self.assertEqual(receive()['status'], expected_status)
                self.assertEqual(end(), 0)
                self.assertEqual(json.dumps(self.ledger()).replace(run_id, 'RUN'), expected)
                shutil.rmtree(self.state)

    def test_interrupted_ledger_write_overtaken_by_another_run_is_withdrawn_as_divergence(self):
        cycle = self.f.start()
        for step in STEPS[:4]:
            step(self.f, cycle)
        cycle.detach()
        receipt = json.loads((cycle.run_dir / 'receipt.json').read_text())
        receipt['ledger_intent'] = {'a': None}  # As left by a kill before the ledger write.
        CYCLE.write_json(cycle.run_dir / 'receipt.json', receipt)
        other = {'fingerprint': None, 'pending': [{'id': 'other', 'summary': 'Concurrent finding'}], 'awaiting_prs': [],
                 'retry_required': True, 'last_run': 'f' * 32}
        CYCLE.write_json(cycle.ledger_path, {'schema_version': 1, 'repositories': {'a': other}})
        resumed = self.load(cycle.run_id)
        self.assertEqual(resumed.receipt['ledger_intent'], {})
        self.assertNotIn('a', resumed.ledger['repositories'])
        self.assertEqual(self.ledger()['repositories']['a'], other)
        for step in STEPS[4:]:
            step(self.f, resumed)
        entry = self.ledger()['repositories']['a']
        self.assertEqual(([item['id'] for item in entry['pending']], entry['retry_required']), (['fix', 'other'], True))

    def test_snapshot_interrupted_during_provider_refresh_is_completed_by_a_later_command(self):
        cycle = self.f.start()
        for step in STEPS[:5]:
            step(self.f, cycle)
        with patch.object(self.f.provider, 'prepare', side_effect=KeyboardInterrupt('session ended')):
            with self.assertRaises(KeyboardInterrupt):
                cycle.handle({'op': 'reconciliation-snapshot'})
        cycle.detach()
        resumed = self.load(cycle.run_id)
        self.assertEqual(resumed.summary()['next'], {'op': 'reconciliation-snapshot'})
        # Ownership ended at the interrupted freeze and is not reacquired; another run may repair.
        self.assertFalse(resumed.receipt['repair']['owner'])
        self.assertTrue(self.f.start().acquire_repair(['a'])['owner'])
        with self.assertRaisesRegex(CYCLE.CycleError, 'reconciliation pass'):
            resumed.handle({'op': 'finish'})
        for step in STEPS[5:]:
            step(self.f, resumed)
        self.assertEqual(resumed.receipt['status'], 'completed-with-deferrals')
        with self.assertRaisesRegex(CYCLE.CycleError, 'already frozen'):
            CYCLE.reconciliation.snapshot(resumed)

    def test_recorded_pr_reaches_later_run_without_finish_and_never_advances_baseline(self):
        first = self.f.start()
        self.f.complete_clean(first)
        baseline = self.ledger()['repositories']['a']
        self.assertIsNotNone(baseline['fingerprint'])
        self.f.provider.add_issue()
        interrupted = self.f.start()
        for step in STEPS[:3]:
            step(self.f, interrupted)
        self.assertEqual(self.ledger()['repositories']['a'], baseline)  # Declaration alone binds no verified PR.
        self.f.record(interrupted, 'a', status='pr-open', issues=[{'id': 'fix', 'status': 'pr-open'}],
                      prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['fix']}],
                      issue_backlog=[{'number': 7, 'status': 'covered', 'reason': 'Fixture patch covers trigger', 'pr_number': 1}])
        entry = self.ledger()['repositories']['a']
        self.assertEqual((entry['fingerprint'], entry['pending'], entry['retry_required'], entry['last_run']),
                         (baseline['fingerprint'], [], True, interrupted.run_id))
        self.assertEqual(entry['awaiting_prs'], interrupted.receipt['records']['a']['prs'])
        interrupted.handle({'op': 'abort'})
        later = self.f.start()
        repo = later.receipt['repositories']['a']
        self.assertTrue(repo['selected'] and repo['incomplete_prior_cycle'])
        self.assertEqual(repo['prior_awaiting_prs'][0]['issue_ids'], ['fix'])
        self.assertEqual(later.summary()['previous_incomplete_cycle']['run_id'], interrupted.run_id)

    def test_command_line_status_and_op_entry_points(self):
        cycle = self.f.start()
        self.f.select(cycle)
        self.f.record(cycle, 'a')
        cycle.detach()
        code, reply = self.f.command('status')
        self.assertEqual(code, 0)
        self.assertEqual([(run['run_id'], run['next'], run['resumable']) for run in reply['runs']],
                         [(cycle.run_id, {'op': 'record', 'repositories': ['b']}, True)])
        self.assertAlmostEqual(datetime.fromisoformat(reply['runs'][0]['updated_at']).timestamp(),
                               (cycle.run_dir / 'receipt.json').stat().st_mtime, places=3)
        self.assertFalse({'resident_active', 'takeover', 'resumed_by'} & set(reply['runs'][0]))
        self.assertEqual(self.f.command('status', '--run-id', cycle.run_id)[1], reply)
        self.assertEqual(self.f.command('status', '--run-id', 'f' * 32), (2, {'status': 'error', 'error': 'unknown run'}))
        summary = '{"op":"summary"}'
        for argv, text in ((['op', summary], '--run-id'), (['manual', '--run-id', cycle.run_id], '--run-id'),
                           (['manual', '--take-over'], 'op only'), (['manual', summary], 'op only'), (['status', summary], 'op only'),
                           (['status', '--request-file', str(self.f.config)], 'op only'),
                           (['op', '--run-id', cycle.run_id, '--host-application', 'claude', summary], 'host application from the run'),
                           (['op', '--run-id', cycle.run_id, '--repository', 'a', summary], 'repository scope'),
                           (['op', '--run-id', cycle.run_id, '--take-over', summary], 'acquire-repair request only')):
            with patch.object(CYCLE.Cycle, '__init__', side_effect=AssertionError('must not start a run')), \
                    patch.object(CYCLE.Cycle, 'load', side_effect=AssertionError('must not open a run')):
                code, reply = self.f.command(*argv)
            self.assertEqual((code, reply['status']), (2, 'error'), argv)
            self.assertIn(text, reply['error'])
        code, reply = self.f.command('op', '--run-id', cycle.run_id, summary)
        self.assertEqual((code, reply['status'], reply['next']), (0, 'active', {'op': 'record', 'repositories': ['b']}))
        report = cycle.run_dir / 'b.md'
        report.write_text('Evidence review for b')
        record = {'op': 'record', 'repository': 'b', 'status': 'no-op', 'reviewed_head': fixture.SHA,
                  'reports': {fixture.PERSONA: str(report)}, 'issues': [], 'prs': [], 'pending': [], 'pending_resolutions': [],
                  'deferred_findings': [], 'issue_backlog': [], 'filed_issues': [], 'completion_assessments': []}
        (cycle.run_dir / 'request.json').write_text(json.dumps(record))
        code, reply = self.f.command('op', '--run-id', cycle.run_id, '--request-file', str(cycle.run_dir / 'request.json'))
        self.assertEqual((code, reply['status']), (0, 'recorded'))
        code, reply = self.f.command('op', '--run-id', cycle.run_id, '{"op":"finish"}')
        self.assertEqual((code, reply['status'], reply['next']), (0, 'completed', None))


if __name__ == '__main__':
    unittest.main()
