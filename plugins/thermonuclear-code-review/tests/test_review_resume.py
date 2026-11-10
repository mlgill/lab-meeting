# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Interrupted runs: durable progress, resume by run id in a new OS process, lease semantics."""
import copy
import io
import json
import os
from pathlib import Path
import shutil
import signal
import sys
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

    def resume(self, run_id, take_over=False):
        cycle = CYCLE.Cycle.resume(self.f.config, 'weekly', run_id, take_over=take_over, plugin_root=self.f.plugin,
                                   resolver=self.resolver, provider=self.f.provider, graph_probe=self.f.graph_probe)
        self.f.cycles.append(cycle)
        return cycle

    def status(self, run_id=None):
        return CYCLE.run_status(self.f.config, 'weekly', run_id, plugin_root=self.f.plugin, resolver=self.resolver)

    def ledger(self):
        return json.loads(next(self.state.glob('ledger-v2-*.json')).read_text())

    def process(self, body):
        """Run body(emit, wait) in a separate OS process that shares no lease with this one."""
        read_fd, write_fd = os.pipe()
        go_read, go_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            os.close(go_write)
            for old in self.f.cycles:  # Close inherited descriptors; never unlock the parent's leases.
                if old.lock is not None:
                    old.lock.close()
                for lock in old.repair_locks:
                    lock.close()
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

    def test_killed_process_resumes_by_run_id_with_ledger_equal_to_uninterrupted_run(self):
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
                self.assertFalse(run['resident_active'])
                self.assertEqual(self.status()['runs'], [run])
                if count > 2:
                    self.assertEqual(run['deliveries'], [{key: DELIVERY[key] for key in ('id', 'finding', 'repository', 'role', 'number')}])
                if count > 3:
                    # The PR is in run state and in the ledger at record, long before finish.
                    self.assertEqual(run['prs']['a'][0]['number'], 1)
                    self.assertEqual(self.ledger()['repositories']['a']['awaiting_prs'][0]['head'], 'b' * 40)
                    self.assertIsNone(self.ledger()['repositories']['a']['fingerprint'])

                def body(emit, wait):
                    cycle = CYCLE.Cycle.resume(self.f.config, 'weekly', run_id, plugin_root=self.f.plugin,
                                               resolver=self.resolver, provider=self.f.provider, graph_probe=self.f.graph_probe)
                    position = cycle.summary()
                    for step in STEPS[count:]:
                        step(self.f, cycle)
                    emit({'run_id': cycle.run_id, 'phase': position['phase'], 'next': position['next'],
                          'status': cycle.receipt['status'], 'closed': cycle.closed})
                receive, control, end = self.process(body)
                result = receive()
                self.assertEqual(end(), 0)
                self.assertEqual((result['run_id'], result['phase'], result['next']), (run_id, *NEXT[count]))
                self.assertEqual((result['status'], result['closed']), (expected_status, True))
                self.assertEqual(json.dumps(self.ledger()).replace(run_id, 'RUN'), expected)
                final = self.status(run_id)['runs'][0]
                self.assertEqual((final['phase'], final['next'], final['resumable']), ('finish', None, False))
                self.assertEqual(self.status()['runs'], [])
                shutil.rmtree(self.state)

    def test_unrelated_run_is_refused_while_a_live_run_holds_the_repository(self):
        def original(emit, wait):
            cycle = self.f.start()
            emit({'run_id': cycle.run_id, 'repair': cycle.handle({'op': 'acquire-repair', 'repositories': ['a']})})
            wait()
        receive, control, end = self.process(original)
        started = receive()
        self.assertTrue(started['repair']['owner'])
        self.assertTrue(self.status(started['run_id'])['runs'][0]['resident_active'])
        self.assertEqual(self.f.start().acquire_repair(['a']), {'permission': 'busy', 'owner': False})
        end(signal.SIGKILL)

        def resumed(emit, wait):
            cycle = CYCLE.Cycle.resume(self.f.config, 'weekly', started['run_id'], plugin_root=self.f.plugin,
                                       resolver=self.resolver, provider=self.f.provider, graph_probe=self.f.graph_probe)
            emit({'repair': cycle.summary()['repair']})
            wait()
        receive, control, end = self.process(resumed)
        self.assertTrue(receive()['repair']['owner'])
        # The resumed run is live again: the same repository is refused, a disjoint one is not.
        self.assertEqual(self.f.start().acquire_repair(['a']), {'permission': 'busy', 'owner': False})
        self.assertEqual(self.f.start().acquire_repair(['a', 'b'])['permission'], 'busy')
        self.assertTrue(self.f.start().acquire_repair(['b'])['owner'])

    def test_resume_is_refused_unchanged_while_another_live_run_owns_the_repository(self):
        run_id = self.killed_after(2)
        path = self.state / 'runs' / run_id / 'receipt.json'
        before = path.read_bytes()
        other = self.f.start()
        self.assertTrue(other.acquire_repair(['a'])['owner'])
        with self.assertRaisesRegex(CYCLE.Busy, 'another live run'):
            self.resume(run_id)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(self.status(run_id)['runs'][0]['resident_active'])
        self.assertTrue(other.receipt['repair']['owner'])
        other.close('incomplete', 'fixture release')
        cycle = self.resume(run_id)
        self.assertTrue(cycle.receipt['repair']['owner'])
        self.assertEqual(self.f.start().acquire_repair(['a'])['permission'], 'busy')

    def resident(self, fifo_error=None):
        """The real main loop in another process, its stdin held open by this one: alive but idle."""
        stdin_read, stdin_write = os.pipe()
        stdout_read, stdout_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(stdin_write)
            os.close(stdout_read)
            sys.stdin = os.fdopen(stdin_read, encoding='utf-8')
            sys.stdout = os.fdopen(stdout_write, 'w', encoding='utf-8')
            try:
                cycle = self.f.start()
                with patch.object(CYCLE, 'Cycle', return_value=cycle), patch.object(sys, 'argv',
                        ['review-cycle', 'manual', '--config', str(self.f.config), '--job', 'weekly']), \
                        patch.object(CYCLE.os, 'mkfifo', side_effect=fifo_error or os.mkfifo):
                    result = CYCLE.main()
            except BaseException:
                result = 99
            sys.stdout.flush()
            os._exit(result)
        os.close(stdin_read)
        os.close(stdout_write)
        requests, replies = os.fdopen(stdin_write, 'w'), os.fdopen(stdout_read)
        reaped = []

        def end():
            if not reaped:
                reaped.append(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
            return reaped[0]

        def cleanup():
            if not reaped:
                os.kill(pid, signal.SIGKILL)
                end()
            requests.close()
            replies.close()
        self.addCleanup(cleanup)

        def send(request):
            requests.write(json.dumps(request) + '\n')
            requests.flush()
            return json.loads(replies.readline())
        return json.loads(replies.readline()), send, replies, end

    def test_resume_takes_over_from_idle_resident_of_same_run_but_unrelated_run_stays_refused(self):
        packet, send, replies, end = self.resident()
        self.assertTrue(send({'op': 'acquire-repair', 'repositories': ['a']})['owner'])
        self.assertEqual(send({'op': 'select', 'issues': [ISSUE]})['status'], 'selected')
        # Stdin is still open, so the resident lives and holds its leases, but no session will write again.
        self.assertTrue(self.status(packet['run_id'])['runs'][0]['resident_active'])
        run = self.status(packet['run_id'])['runs'][0]
        self.assertEqual((run['takeover'], run['plugin_version'], run['state_format']), ('available', '0.0.0-fixture', 1))
        self.assertEqual(self.f.start().acquire_repair(['a'])['permission'], 'busy')
        # Plain resume never disturbs a live resident: busy, receipt unchanged, resident still serving.
        path = self.state / 'runs' / packet['run_id'] / 'receipt.json'
        before = path.read_bytes()
        with self.assertRaisesRegex(CYCLE.Busy, 'live resident; resume --take-over'):
            self.resume(packet['run_id'])
        self.assertEqual(self.main(['resume', '--run-id', packet['run_id']])[0], 75)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(send({'op': 'summary'})['next'], {'op': 'record', 'repositories': ['a', 'b']})
        cycle = self.resume(packet['run_id'], take_over=True)
        self.assertEqual(json.loads(replies.readline()), {'status': 'error', 'error': 'released to a resume of this run'})
        self.assertEqual(end(), 2)
        self.assertEqual(cycle.summary()['next'], {'op': 'record', 'repositories': ['a', 'b']})
        self.assertTrue(cycle.receipt['repair']['owner'])
        self.assertNotIn('end_reason', cycle.receipt)
        self.assertEqual(self.f.start().acquire_repair(['a'])['permission'], 'busy')
        for step in STEPS[2:]:
            step(self.f, cycle)
        self.assertEqual(cycle.receipt['status'], 'completed-with-deferrals')

    def test_reader_frames_requests_and_notices_signals_and_release_only_while_waiting(self):
        directory = self.f.root / 'control'
        directory.mkdir()
        with self.assertRaisesRegex(CYCLE.Busy, 'accepts no release request'):
            CYCLE.Takeover.request(directory)  # No resident is listening.
        takeover = CYCLE.Takeover(directory)
        self.addCleanup(takeover.close)
        read_fd, write_fd = os.pipe()
        stream = os.fdopen(read_fd, encoding='utf-8')
        self.addCleanup(stream.close)
        self.addCleanup(os.close, write_fd)
        received = []
        previous = signal.signal(signal.SIGTERM, lambda signum, frame: received.append(signum))
        self.addCleanup(signal.signal, signal.SIGTERM, previous)
        with CYCLE.signal_wakeup() as wakeup:
            lines = CYCLE.requests(stream, wakeup, takeover)
            # A release request and a signal both arrive before the reader next waits.
            # Complete requests already received are answered first.
            os.write(write_fd, '{"op":"summary"}\n{"op":"漢'.encode())
            CYCLE.Takeover.request(directory)
            os.kill(os.getpid(), signal.SIGTERM)
            self.assertEqual(next(lines), '{"op":"summary"}\n')
            self.assertFalse(takeover.requested)
            # The signal that landed before the wait still wakes it; then the release ends the read.
            with self.assertRaisesRegex(KeyboardInterrupt, 'released to a resume of this run'):
                next(lines)
            self.assertEqual(received, [signal.SIGTERM])
            self.assertTrue(takeover.requested)
        takeover.close()
        with self.assertRaisesRegex(CYCLE.Busy, 'accepts no release request'):
            CYCLE.Takeover.request(directory)

    def test_reader_yields_unterminated_tail_at_end_of_input(self):
        takeover = CYCLE.Takeover(self.f.root)
        self.addCleanup(takeover.close)
        with CYCLE.signal_wakeup() as wakeup:
            self.assertEqual(list(CYCLE.requests(fixture.pipe_input(self, 'one\ntwo'), wakeup, takeover)), ['one\n', 'two'])
            self.assertEqual(list(CYCLE.requests(fixture.pipe_input(self, ''), wakeup, takeover)), [])

    def test_start_survives_unavailable_control_fifo_and_take_over_reports_the_reason(self):
        packet, send, replies, end = self.resident(fifo_error=PermissionError(1, 'Operation not permitted'))
        self.assertEqual(packet['status'], 'active')
        self.assertTrue(send({'op': 'acquire-repair', 'repositories': ['a']})['owner'])
        run = self.status(packet['run_id'])['runs'][0]
        self.assertEqual((run['takeover'], run['resident_active']), ('unavailable', True))
        self.assertIn('Operation not permitted', run['takeover_error'])
        receipt = json.loads((self.state / 'runs' / packet['run_id'] / 'receipt.json').read_text())
        self.assertEqual((receipt['takeover'], receipt['takeover_error']), ('unavailable', run['takeover_error']))
        self.assertFalse((self.state / 'runs' / packet['run_id'] / 'control').exists())
        for take_over, reason in ((False, 'live resident; resume --take-over'), (True, 'accepts no release request: .*Operation not permitted')):
            with self.assertRaisesRegex(CYCLE.Busy, reason):
                self.resume(packet['run_id'], take_over=take_over)
        code, replies_ = self.main(['resume', '--take-over', '--run-id', packet['run_id']])
        self.assertEqual((code, replies_[0]['status']), (75, 'busy'))
        self.assertIn('Operation not permitted', replies_[0]['error'])
        # The run is unaffected and completes over its own stdin; after it exits a plain resume would apply.
        self.assertEqual(send({'op': 'select', 'issues': []})['status'], 'selected')
        self.assertEqual(send({'op': 'abort'})['status'], 'incomplete')
        self.assertEqual(end(), 1)

    def test_lease_held_by_resident_without_control_channel_refuses_resume(self):
        cycle = self.f.start()  # Holds the run lease in this process; no main loop, no FIFO.
        self.f.select(cycle)
        with self.assertRaisesRegex(CYCLE.Busy, 'live resident; resume --take-over'):
            self.resume(cycle.run_id)
        with self.assertRaisesRegex(CYCLE.Busy, 'accepts no release request: resident opened no control channel'):
            self.resume(cycle.run_id, take_over=True)
        self.assertFalse(cycle.closed)
        self.f.record(cycle, 'a')

    def test_concurrent_resume_of_same_run_fails_fast(self):
        run_id = self.killed_after(1)
        held = CYCLE.acquire_lock(self.state / 'runs' / run_id / 'resume.lock')
        self.addCleanup(held.close)
        with self.assertRaisesRegex(CYCLE.Busy, 'another resume'):
            self.resume(run_id)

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
                self.resume(cycle.run_id)
            self.assertEqual((cycle.run_dir / 'receipt.json').read_bytes(), before)
        self.assertEqual({run['run_id'] for run in self.status()['runs']}, {aborted.run_id, legacy.run_id})
        for run_id in ('0' * 32, '../' + finished.run_id, None):
            with self.assertRaisesRegex(CYCLE.CycleError, 'unknown run|invalid run identity'):
                self.resume(run_id)
        with self.assertRaisesRegex(CYCLE.CycleError, 'another job'):
            CYCLE.run_status(self.f.config, 'other-job', finished.run_id, plugin_root=self.f.plugin, resolver=self.resolver)

    def test_receipt_of_another_state_format_is_refused_naming_both_formats(self):
        run_id = self.killed_after(2)
        path = self.state / 'runs' / run_id / 'receipt.json'
        original = json.loads(path.read_text())
        for written in ('absent', CYCLE.STATE_FORMAT + 1, str(CYCLE.STATE_FORMAT)):
            receipt = copy.deepcopy(original)
            if written == 'absent':
                del receipt['state_format']  # Every receipt written before resumable state existed.
            else:
                receipt['state_format'] = written
            CYCLE.write_json(path, receipt)
            before = path.read_bytes()
            message = f'receipt state format {written} cannot be read by this launcher, which reads state format {CYCLE.STATE_FORMAT}'
            for refused in (lambda: self.resume(run_id), lambda: self.resume(run_id, take_over=True), lambda: self.status(run_id)):
                with self.assertRaises(CYCLE.CycleError) as caught:
                    refused()
                self.assertEqual(str(caught.exception), message)
            self.assertEqual(self.status()['runs'], [{'run_id': run_id, 'receipt_path': str(path), 'resumable': False, 'not_resumable': message}])
            self.assertEqual(self.main(['resume', '--run-id', run_id]), (2, [{'status': 'error', 'error': message}]))
            self.assertEqual(path.read_bytes(), before)
        CYCLE.write_json(path, original)
        self.assertEqual(self.resume(run_id).summary()['next'], {'op': 'record', 'repositories': ['a', 'b']})

    def test_kill_between_record_ledger_write_and_receipt_save_resumes_to_the_uninterrupted_ledger(self):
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
                    cycle = CYCLE.Cycle.resume(self.f.config, 'weekly', run_id, plugin_root=self.f.plugin,
                                               resolver=self.resolver, provider=self.f.provider, graph_probe=self.f.graph_probe)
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
        cycle.close('incomplete', 'session ended')
        receipt = json.loads((cycle.run_dir / 'receipt.json').read_text())
        receipt['ledger_intent'] = {'a': None}  # As left by a kill before the ledger write.
        CYCLE.write_json(cycle.run_dir / 'receipt.json', receipt)
        other = {'fingerprint': None, 'pending': [{'id': 'other', 'summary': 'Concurrent finding'}], 'awaiting_prs': [],
                 'retry_required': True, 'last_run': 'f' * 32}
        CYCLE.write_json(cycle.ledger_path, {'schema_version': 1, 'repositories': {'a': other}})
        resumed = self.resume(cycle.run_id)
        self.assertEqual(resumed.receipt['ledger_intent'], {})
        self.assertNotIn('a', resumed.ledger['repositories'])
        self.assertEqual(self.ledger()['repositories']['a'], other)
        for step in STEPS[4:]:
            step(self.f, resumed)
        entry = self.ledger()['repositories']['a']
        self.assertEqual(([item['id'] for item in entry['pending']], entry['retry_required']), (['fix', 'other'], True))

    def test_snapshot_interrupted_during_provider_refresh_is_completed_after_resume(self):
        cycle = self.f.start()
        for step in STEPS[:5]:
            step(self.f, cycle)
        with patch.object(self.f.provider, 'prepare', side_effect=KeyboardInterrupt('session ended')):
            with self.assertRaises(KeyboardInterrupt):
                cycle.handle({'op': 'reconciliation-snapshot'})
        cycle.close('incomplete', 'session ended')
        resumed = self.resume(cycle.run_id)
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
        interrupted.close('incomplete', 'session ended')
        later = self.f.start()
        repo = later.receipt['repositories']['a']
        self.assertTrue(repo['selected'] and repo['incomplete_prior_cycle'])
        self.assertEqual(repo['prior_awaiting_prs'][0]['issue_ids'], ['fix'])
        self.assertEqual(later.summary()['previous_incomplete_cycle']['run_id'], interrupted.run_id)

    def main(self, argv, stdin=''):
        output = io.StringIO()
        with patch.object(CYCLE, 'load_resolver', return_value=self.resolver), patch.object(CYCLE, 'Provider', return_value=self.f.provider), \
                patch.object(sys, 'argv', ['review-cycle', *argv, '--config', str(self.f.config), '--job', 'weekly']), \
                patch.object(sys, 'stdin', fixture.pipe_input(self, stdin)), patch.object(sys, 'stdout', output):
            code = CYCLE.main()
        return code, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_command_line_status_and_resume_entry_points(self):
        cycle = self.f.start()
        self.f.select(cycle)
        self.f.record(cycle, 'a')
        cycle.close('incomplete', 'session ended')
        code, replies = self.main(['status'])
        self.assertEqual(code, 0)
        self.assertEqual([(run['run_id'], run['next'], run['end_reason']) for run in replies[0]['runs']],
                         [(cycle.run_id, {'op': 'record', 'repositories': ['b']}, 'session ended')])
        self.assertEqual(self.main(['status', '--run-id', cycle.run_id])[1], replies)
        self.assertEqual(self.main(['status', '--run-id', 'f' * 32]), (2, [{'status': 'error', 'error': 'unknown run'}]))
        for argv, flag in ((['resume'], '--run-id'), (['manual', '--run-id', cycle.run_id], '--run-id'), (['manual', '--take-over'], '--take-over')):
            with patch.object(CYCLE.Cycle, '__init__', side_effect=AssertionError('must not start a run')):
                code, replies = self.main(argv)
            self.assertEqual((code, replies[0]['status']), (2, 'error'))
            self.assertIn(flag, replies[0]['error'])
        # EOF interrupts the resumed resident again; a second resume continues from the same state.
        code, replies = self.main(['resume', '--run-id', cycle.run_id])
        self.assertEqual((code, replies[0]['status'], replies[0]['next'], replies[-1]['status']),
                         (1, 'active', {'op': 'record', 'repositories': ['b']}, 'incomplete'))
        report = cycle.run_dir / 'b.md'
        report.write_text('Evidence review for b')
        record = {'op': 'record', 'repository': 'b', 'status': 'no-op', 'reviewed_head': fixture.SHA,
                  'reports': {fixture.PERSONA: str(report)}, 'issues': [], 'prs': [], 'pending': [], 'pending_resolutions': [],
                  'deferred_findings': [], 'issue_backlog': [], 'filed_issues': [], 'completion_assessments': []}
        code, replies = self.main(['resume', '--run-id', cycle.run_id], json.dumps(record) + '\n{"op":"finish"}\n')
        self.assertEqual((code, replies[1]['status'], replies[2]['status'], replies[2]['next']), (0, 'recorded', 'completed', None))

    def test_command_line_resume_reports_busy_without_starting_or_changing_the_run(self):
        run_id = self.killed_after(2)
        before = (self.state / 'runs' / run_id / 'receipt.json').read_bytes()
        other = self.f.start()
        self.assertTrue(other.acquire_repair(['a'])['owner'])
        code, replies = self.main(['resume', '--run-id', run_id])
        self.assertEqual((code, len(replies), replies[0]['status']), (75, 1, 'busy'))
        self.assertEqual((self.state / 'runs' / run_id / 'receipt.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
