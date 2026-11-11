# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""OS-process coordination and finite post-repair evidence tests; no services."""
import copy
import json
import os
from pathlib import Path
import signal
import unittest
from unittest.mock import patch
import test_review_cycle as fixture

CYCLE = fixture.CYCLE


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def child(self, action, job='weekly'):
        read_fd, write_fd = os.pipe()
        go_read, go_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            os.close(go_write)
            # Close inherited descriptors, never unlock the parent's leases.
            for old in self.f.cycles:
                if old.lock is not None:
                    old.lock.close()
                for lock in old.repair_locks:
                    lock.close()
            self.f.cycles = []
            try:
                cycle = CYCLE.Cycle(self.f.config, job, 'manual', plugin_root=self.f.plugin,
                    resolver=lambda path, job: copy.deepcopy(self.f.resolved), provider=self.f.provider, graph_probe=self.f.graph_probe)
                with os.fdopen(write_fd, 'w') as output, os.fdopen(go_read) as control:
                    action(cycle, output, control)
                os._exit(0)
            except BaseException as error:
                os.write(write_fd, (json.dumps({'error': repr(error)}) + '\n').encode())
                os._exit(1)
        os.close(write_fd)
        os.close(go_read)
        output, control = os.fdopen(read_fd), os.fdopen(go_write, 'w')
        reaped = []
        def cleanup():
            if not reaped:
                waited, status = os.waitpid(pid, os.WNOHANG)
                if not waited:
                    os.kill(pid, signal.SIGKILL)
                    _, status = os.waitpid(pid, 0)
                reaped.append(status)
            output.close()
            control.close()
        self.addCleanup(cleanup)
        def receive():
            value = json.loads(output.readline())
            self.assertNotIn('error', value)
            return value
        def wait():
            _, status = os.waitpid(pid, 0)
            reaped.append(status)
            self.assertEqual(os.waitstatus_to_exitcode(status), 0)
        return receive, control, wait

    def test_disjoint_process_repairs_succeed_while_same_repository_is_busy(self):
        owner = self.f.start()
        self.assertTrue(owner.handle({'op': 'acquire-repair', 'repositories': ['a']})['owner'])
        def action(cycle, output, control):
            output.write(json.dumps(cycle.handle({'op': 'acquire-repair', 'repositories': ['b']})) + '\n')
            output.flush()
            control.readline()
        receive, control, wait = self.child(action, 'other-job')
        self.assertTrue(receive()['owner'])
        # Both owners are alive. Each destination excludes another writer.
        for rid in ('a', 'b'):
            blocked = self.f.start()
            self.assertEqual(blocked.acquire_repair([rid])['permission'], 'busy')
        control.write('done\n'); control.flush(); wait()
        fresh = self.f.start()
        self.assertTrue(fresh.acquire_repair(['b'])['owner'])
        self.assertTrue(owner.receipt['repair']['owner'])

    def test_overlap_rolls_back_partial_acquisition(self):
        # Hold the last identity in acquisition order, forcing a partial lock.
        owner = self.f.start()
        owner.acquire_repair(['b'])
        blocked = self.f.start()
        self.assertEqual(blocked.acquire_repair(['a', 'b'])['permission'], 'busy')
        self.assertEqual(blocked.repair_locks, [])
        independent = self.f.start()
        self.assertTrue(independent.acquire_repair(['a'])['owner'])

    def test_aliases_share_provider_identity_and_unowned_selection_is_rejected(self):
        owner = self.f.start()
        owner.acquire_repair(['a'])
        # A different config key and remote spelling still identifies repository 1.
        self.f.resolved['repositories'][0]['id'] = 'alias'
        self.f.resolved['repositories'][0]['values']['remote'] = 'git@github.com:OWNER/A.git'
        self.f.provider.identities['alias'] = {'host': 'GITHUB.COM', 'id': 1, 'name': 'OWNER/A'}
        original = self.f.provider.prepare
        def aliased(repo, run, worktree):
            result = original(repo, run, worktree)
            if repo['id'] == 'alias':
                result['repository_identity'] = {'host': 'GITHUB.COM', 'id': 1, 'name': 'OWNER/A'}
            return result
        with patch.object(self.f.provider, 'prepare', side_effect=aliased):
            alias = self.f.start()
            self.assertEqual(alias.acquire_repair(['alias'])['permission'], 'busy')
        with self.assertRaisesRegex(CYCLE.CycleError, 'scoped repair ownership'):
            owner.select({'issues': [{'id': 'outside', 'repository': 'b', 'summary': 'Unowned repair'}]})
        self.assertFalse(owner.receipt['selection_frozen'])

    def test_scope_validation_and_refresh_failure_release_ownership(self):
        for scope in ([], ['a', 'a'], 'a', [None], ['unknown']):
            cycle = self.f.start()
            with self.assertRaises(CYCLE.CycleError):
                cycle.acquire_repair(scope)
            self.assertEqual(cycle.repair_locks, [])
        cycle = self.f.start()
        self.f.provider.failed.add('a')
        with self.assertRaisesRegex(CYCLE.CycleError, 'fetch failure'):
            cycle.acquire_repair(['a'])
        self.assertEqual(cycle.repair_locks, [])
        self.f.provider.failed.clear()
        self.assertTrue(self.f.start().acquire_repair(['a'])['owner'])

    def test_unowned_companion_declaration_and_pr_record_are_rejected(self):
        cycle = self.f.start()
        cycle.acquire_repair(['a'])
        self.f.select(cycle, [{'id': 'fix', 'repository': 'a', 'summary': 'Scoped repair',
            'acceptance_criteria': [{'id': 'source', 'scope': 'source', 'description': 'Resolve fixture defect'}]}])
        with self.assertRaisesRegex(CYCLE.CycleError, 'scoped repair ownership'):
            cycle.declare_deliveries({'deliveries': [{'id': 'consumer', 'finding': 'fix',
                'repository': 'b', 'role': 'companion', 'number': None,
                'owner': 'fixture', 'reason': 'Required companion'}]})
        self.f.provider.add_pr()
        with self.assertRaisesRegex(CYCLE.CycleError, 'scoped repair ownership'):
            self.f.record(cycle, 'b', status='pr-open', prs=[{'number': 1,
                'expected_head': 'b' * 40, 'companion_issue_ids': ['fix']}])

    def test_changed_identity_during_refresh_releases_all_locks(self):
        cycle = self.f.start()
        self.f.provider.identities['a']['id'] = 99
        with self.assertRaisesRegex(CYCLE.CycleError, 'identity changed'):
            cycle.acquire_repair(['a'])
        self.assertEqual(cycle.repair_locks, [])
        self.assertFalse(cycle.receipt['repair']['owner'])
        self.f.provider.identities['a']['id'] = 1
        self.assertTrue(self.f.start().acquire_repair(['a'])['owner'])

    def test_subset_ownership_finishes_full_review_without_unowned_reconciliation(self):
        cycle = self.f.start()
        cycle.acquire_repair(['a'])
        self.f.select(cycle, [{'id': 'fix', 'repository': 'a', 'summary': 'Scoped finding',
            'acceptance_criteria': [{'id': 'source', 'scope': 'source', 'description': 'Resolve fixture defect'}]}])
        self.f.record(cycle, 'a', issues=[{'id': 'fix', 'status': 'not-actionable',
            'reason': 'Existing source protection disproves the candidate'}])
        self.f.record(cycle, 'b')
        packet = cycle.handle({'op': 'reconciliation-snapshot'})
        self.assertEqual(set(packet['repositories']), {'a'})
        self.assertEqual(packet['repositories']['a']['issue_numbers'], [])
        report = cycle.run_dir / 'scoped-reconciliation.md'
        report.write_text('Verified owned source; no open issues require reconciliation.')
        cycle.handle({'op': 'reconcile', 'repository': 'a', 'status': 'reviewed',
            'report': str(report), 'decisions': []})
        self.assertEqual(cycle.finish()['status'], 'completed')
        ledger = json.loads(cycle.ledger_path.read_text())
        self.assertEqual(set(ledger['repositories']), {'a', 'b'})

    def test_legacy_exclusive_and_new_shared_compatibility_in_both_directions(self):
        for name in ('cycle.lock', 'repair.lock'):
            cycle = self.f.start()
            legacy = CYCLE.acquire_lock(cycle.state / name)
            try:
                self.assertEqual(cycle.acquire_repair(['a'])['permission'], 'busy')
            finally:
                legacy.close()
        current = self.f.start()
        current.acquire_repair(['a'])
        for name in ('cycle.lock', 'repair.lock'):
            with self.assertRaises(BlockingIOError):
                CYCLE.acquire_lock(current.state / name)

    def test_review_and_filing_finish_while_repair_busy_same_and_other_job(self):
        owner = self.f.start()
        self.assertTrue(owner.acquire_repair(['a', 'b'])['owner'])
        self.f.resolved['values']['max_filed_issues'] = 1
        for job in ('weekly', 'other-job'):
            def action(cycle, output, control):
                decision = cycle.acquire_repair(['a', 'b'])
                self.f.provider.add_issue()
                cycle.refresh_prs({'repository': 'a'})
                self.f.select(cycle)
                self.f.record(cycle, 'a', status='deferred', reason='Repair busy; issue filed', filed_issues=[7],
                    issue_backlog=[{'number': 7, 'status': 'pending', 'reason': 'Verified defect awaits exclusive repair'}])
                self.f.record(cycle, 'b')
                result = cycle.finish()
                output.write(json.dumps({'repair': decision, 'status': result['status'], 'previous': result['previous_incomplete_cycle']}) + '\n')
                output.flush()
            receive, control, wait = self.child(action, job)
            result = receive()  # Must complete before owner releases its lease.
            self.assertEqual(result['repair'], {'permission': 'busy', 'owner': False})
            self.assertEqual(result['status'], 'completed-with-deferrals')
            self.assertIsNone(result['previous'])
            self.assertTrue(owner.receipt['repair']['owner'])
            wait()
        busy = self.f.start()
        self.assertEqual(busy.acquire_repair(['a', 'b'])['permission'], 'busy')
        owner.close('incomplete', 'fixture release')
        with self.assertRaisesRegex(CYCLE.CycleError, 'final'):
            busy.acquire_repair(['a', 'b'])
        with self.assertRaisesRegex(CYCLE.CycleError, 'ownership'):
            busy.select({'issues': [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'x', 'repository': 'a', 'summary': 'bug'}]})

    def test_same_job_finish_merges_new_pending_and_awaiting_prs(self):
        owner = self.f.start()
        self.f.select(owner, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'repair', 'repository': 'a', 'summary': 'Fixture repair'}])
        def action(cycle, output, control):
            output.write(json.dumps({'ready': True}) + '\n'); output.flush()
            control.readline()
            self.f.select(cycle)
            self.f.record(cycle, 'a', status='deferred', reason='New discovery', deferred_findings=[{'id': 'child', 'summary': 'Concurrent finding'}])
            self.f.record(cycle, 'b')
            output.write(json.dumps({'status': cycle.finish()['status']}) + '\n'); output.flush()
        receive, control, wait = self.child(action)
        self.assertTrue(receive()['ready'])
        self.f.provider.add_pr()
        self.f.record(owner, 'a', status='pr-open', issues=[{'id': 'repair', 'status': 'pr-open'}],
            prs=[{'number': 1, 'expected_head': 'b' * 40, 'issue_ids': ['repair']}], deferred_findings=[{'id': 'parent', 'summary': 'Other pending work'}])
        self.f.record(owner, 'b')
        self.f.reconcile_deferred(owner)
        owner.finish()
        control.write('finish\n'); control.flush()
        self.assertEqual(receive()['status'], 'completed-with-deferrals')
        wait()
        ledger = json.loads(owner.ledger_path.read_text())['repositories']['a']
        self.assertEqual({item['id'] for item in ledger['pending']}, {'parent', 'child'})
        self.assertEqual([item['number'] for item in ledger['awaiting_prs']], [1])
        self.assertTrue(ledger['retry_required'])

    def test_crashed_process_releases_repair_without_deleting_lock(self):
        def action(cycle, output, control):
            output.write(json.dumps(cycle.acquire_repair(['a', 'b'])) + '\n'); output.flush()
            # Abrupt exit leaves an incomplete receipt, kernel releases leases.
        receive, control, wait = self.child(action)
        self.assertTrue(receive()['owner'])
        wait()
        fresh = self.f.start()
        self.assertTrue(fresh.acquire_repair(['a', 'b'])['owner'])
        self.assertIsNotNone(fresh.summary()['previous_incomplete_cycle'])
        self.assertTrue((fresh.state / 'repair.lock').exists())

    def test_legacy_owner_blocks_only_repair_and_zero_allowance_denied(self):
        owner = self.f.start()
        legacy = CYCLE.acquire_lock(owner.state / 'cycle.lock')
        self.addCleanup(legacy.close)
        other = self.f.start()
        self.assertEqual(other.acquire_repair(['a', 'b'])['permission'], 'busy')
        self.f.resolved['values']['max_issues'] = 0
        zero = self.f.start()
        with self.assertRaisesRegex(CYCLE.CycleError, 'positive'):
            zero.acquire_repair(['a', 'b'])

    def test_changed_legacy_ledger_cannot_overwrite_new_pending(self):
        current = self.f.start()
        self.f.select(current)
        self.f.record(current, 'a', status='deferred', reason='New evidence', deferred_findings=[{'id': 'new', 'summary': 'New pending work'}])
        self.f.record(current, 'b')
        current.finish()
        baseline = copy.deepcopy(json.loads(current.ledger_path.read_text()))
        legacy = copy.deepcopy(baseline)
        legacy['repositories']['a']['pending'] = [{'id': 'old', 'summary': 'Late legacy finding'}]
        CYCLE.write_json(current.legacy_ledger_path, legacy)
        resumed = self.f.start()
        self.assertEqual({item['id'] for item in resumed.receipt['repositories']['a']['prior_pending']}, {'new', 'old'})
        self.assertTrue(resumed.receipt['repositories']['a']['selected'])
        self.assertEqual(json.loads(current.ledger_path.read_text()), baseline)

    def test_late_legacy_write_merged_at_finish_and_active_receipt_not_crashed(self):
        current = self.f.start()
        self.f.select(current)
        for rid in ('a', 'b'):
            self.f.record(current, rid)
        legacy_run = current.state / 'runs' / ('f' * 32)
        legacy_run.mkdir()
        receipt = copy.deepcopy(current.receipt)
        receipt['run_id'] = 'f' * 32
        CYCLE.write_json(legacy_run / 'receipt.json', receipt)
        CYCLE.write_json(current.last_cycle_path, {'run_id': 'f' * 32})
        legacy_lock = CYCLE.acquire_lock(current.state / 'cycle.lock')
        self.addCleanup(legacy_lock.close)
        another = self.f.start()
        self.assertIsNone(another.summary()['previous_incomplete_cycle'])
        legacy = {'schema_version': 1, 'repositories': {'a': {'fingerprint': None, 'pending': [{'id': 'legacy', 'summary': 'Late report'}],
            'awaiting_prs': [], 'retry_required': True, 'last_run': 'f' * 32}}}
        CYCLE.write_json(current.legacy_ledger_path, legacy)
        current.finish()
        self.assertEqual([item['id'] for item in json.loads(current.ledger_path.read_text())['repositories']['a']['pending']], ['legacy'])

    def test_repair_acquisition_refreshes_new_source_and_prs_before_selection(self):
        current = self.f.start()
        original_path = current.receipt['repositories']['a']['worktree']
        self.f.provider.add_pr()
        original = self.f.provider.prepare
        def changed(repo, run_id, worktree):
            return {**original(repo, run_id, worktree), 'head': 'c' * 40}
        with patch.object(self.f.provider, 'prepare', side_effect=changed):
            current.acquire_repair(['a', 'b'])
        repo = current.receipt['repositories']['a']
        self.assertEqual(repo['head'], 'c' * 40)
        self.assertNotEqual(repo['worktree'], original_path)
        self.assertTrue(Path(repo['worktree']).exists())
        self.assertEqual(repo['latest_open_prs'][0]['number'], 1)
        self.assertNotIn('Untrusted description', json.dumps(current.summary()))



class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.CycleTests(); self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.provider.add_issue(7)
        self.cycle = self.f.start()
        self.f.select(self.cycle, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'repair', 'repository': 'a', 'summary': 'Fixture repair'}])
        for rid in ('a', 'b'):
            self.f.record(self.cycle, rid, status='deferred', reason='Fixture repair complete to authorized boundary',
                issues=[{'id': 'repair', 'status': 'deferred'}] if rid == 'a' else [],
                issue_backlog=[{'number': 7, 'status': 'pending', 'reason': 'Partial work remains'}])
        self.f.provider.issues[0]['body'] = 'Changed during repair, partial work remains'
        self.f.provider.add_issue(8)
        self.packet = CYCLE.reconciliation.snapshot(self.cycle)
        self.report = self.cycle.run_dir / 'reconcile.md'
        self.report.write_text('Source and open PRs checked; concrete remaining implementation and duplicate evidence')
        self.readbacks = {issue['number']: {**copy.deepcopy(issue), 'state': 'open'} for issue in self.f.provider.issues}
        self.f.provider.issue = lambda remote, number: copy.deepcopy(self.readbacks[number])

    def submit(self, decisions, rid='a', status='reviewed'):
        return CYCLE.reconciliation.record(self.cycle, {'repository': rid, 'status': status,
            'report': str(self.report), 'decisions': decisions})

    def published(self, number, comment, **decision):
        """The files an agent passed to `gh issue edit --body-file` and `gh issue comment --body-file`."""
        for kind, content in (('body', self.readbacks[number]['body']), ('comment', comment)):
            (self.cycle.run_dir / f'issue-{number}-{kind}.md').write_text(content + '\n')
        return {'number': number, 'write_status': 'confirmed', 'body_file': f'issue-{number}-body.md',
                'comment_file': f'issue-{number}-comment.md', **decision}

    def deferred(self, number, write_status='not-attempted'):
        return {'number': number, 'status': 'deferred', 'reason': 'Future pass; provider publication not confirmed', 'write_status': write_status}

    def test_frozen_changed_snapshot_releases_owner_and_no_second_batch(self):
        self.assertEqual(self.packet['repositories']['a']['changed_issue_numbers'], [7, 8])
        fresh = self.f.start()
        self.assertTrue(fresh.acquire_repair(['a', 'b'])['owner'])
        self.f.provider.add_issue(9)
        with self.assertRaisesRegex(CYCLE.CycleError, 'owner|frozen'):
            CYCLE.reconciliation.snapshot(self.cycle)
        with self.assertRaisesRegex(CYCLE.CycleError, 'frozen'):
            self.cycle.select({'issues': []})
        for rid in ('a', 'b'):
            self.submit([self.deferred(7, 'unknown'), self.deferred(8, 'failed')], rid)
        self.assertEqual(self.cycle.finish()['status'], 'completed-with-deferrals')
        self.assertEqual(self.cycle.receipt['reconciliation']['repositories']['a']['changed_issues'][-1]['number'], 8)

    def test_partial_repair_retains_open_plan_duplicate_closes_with_link(self):
        self.readbacks[7].update(body='Already fixed X. Remaining Y: implement and test.', comments=[{'id': 1, 'body': 'Partial fix verified; remaining Y planned.', 'updated_at': 'now'}])
        self.readbacks[8].update(state='closed', comments=[{'id': 2, 'body': 'Duplicate of https://github.com/owner/a/issues/7; remaining work tracked there.', 'updated_at': 'now'}])
        decisions = [
            self.published(7, self.readbacks[7]['comments'][0]['body'], status='remaining',
                           reason='Current implementation fixes X; Y still fails', remaining_work='Implement Y and add regression'),
            self.published(8, self.readbacks[8]['comments'][0]['body'], status='redundant',
                           reason='Same underlying trigger as canonical 7', canonical={'kind': 'issue', 'number': 7})]
        self.assertEqual(self.submit(decisions)['status'], 'reconciled')
        stored = self.cycle.receipt['reconciliation']['records']['a']['decisions'][0]
        self.assertEqual(stored['body_file'], self.cycle.artifact('issue-7-body.md'))
        self.assertEqual(stored['comment_file'], self.cycle.artifact('issue-7-comment.md'))
        self.assertEqual(self.cycle.receipt['reconciliation']['records']['a']['decisions'][0]['readback']['state'], 'open')
        with self.assertRaisesRegex(CYCLE.CycleError, 'report'):
            self.cycle.finish()

    def test_stale_context_failed_writes_and_proposed_pr_never_close_canonical(self):
        self.readbacks[7].update(state='closed', comments=[{'id': 1, 'body': 'Covered by proposed PR', 'updated_at': 'now'}])
        decision = self.published(7, 'Covered by proposed PR', status='redundant', reason='Proposed fix', canonical={'kind': 'pr', 'number': 1})
        with self.assertRaisesRegex(CYCLE.CycleError, 'proposed PR'):
            self.submit([decision, self.deferred(8)])
        decision['status'] = 'remaining'; decision['remaining_work'] = 'Fix Y'; self.readbacks[7]['state'] = 'open'
        self.f.provider.add_pr()
        with self.assertRaisesRegex(CYCLE.CycleError, 'context changed'):
            self.submit([decision, self.deferred(8)])
        self.f.provider.issues_failed = True
        self.submit([self.deferred(7, 'unknown'), self.deferred(8, 'failed')], status='deferred')
        self.assertNotIn('readback', self.cycle.receipt['reconciliation']['records']['a']['decisions'][0])

    def test_implemented_closure_requires_current_source_and_closed_provider_readback(self):
        url = f'https://github.com/owner/a/commit/{fixture.SHA}'
        self.f.provider.commit_url = lambda remote, head: f'https://github.com/owner/a/commit/{head}'
        comment = f'Repair and required delivery verified at {url}; ordinary monitoring continues.'
        self.readbacks[7]['comments'] = [{'id': 1, 'body': comment, 'updated_at': 'now'}]
        decision = self.published(7, comment, status='redundant', reason='Bounded repair verified',
                                  canonical={'kind': 'implementation', 'head': fixture.SHA, 'url': url})
        with self.assertRaisesRegex(CYCLE.CycleError, 'closure not confirmed'):
            self.submit([decision, self.deferred(8)])
        self.readbacks[7]['state'] = 'closed'
        decision['canonical']['head'] = 'e' * 40
        with self.assertRaisesRegex(CYCLE.CycleError, 'current implementation'):
            self.submit([decision, self.deferred(8)])
        decision['canonical']['head'] = fixture.SHA
        self.assertEqual(self.submit([decision, self.deferred(8)])['status'], 'reconciled')
        result = self.cycle.receipt['reconciliation']['records']['a']['decisions'][0]
        self.assertEqual(result['readback']['state'], 'closed')
        self.assertEqual(result['readback']['comments'][0]['body'], comment)

    def test_readback_mismatch_and_report_tampering_fail_closed(self):
        decision = self.published(7, 'Unconfirmed comment', status='remaining', reason='Partial work', remaining_work='Implement Y')
        with self.assertRaisesRegex(CYCLE.CycleError, 'readback'):
            self.submit([decision, self.deferred(8)])
        self.readbacks[7]['comments'] = [{'id': 1, 'body': 'Unconfirmed comment', 'updated_at': 'now'}]
        (self.cycle.run_dir / 'issue-7-body.md').write_text('Unconfirmed body')
        with self.assertRaisesRegex(CYCLE.CycleError, 'readback'):
            self.submit([decision, self.deferred(8)])
        with self.assertRaisesRegex(CYCLE.CycleError, 'file path'):
            self.submit([{**decision, 'body_file': {'path': 'issue-7-body.md'}}, self.deferred(8)])
        for rid in ('a', 'b'):
            self.submit([self.deferred(7), self.deferred(8)], rid)
        self.report.write_text('Changed report')
        with self.assertRaisesRegex(CYCLE.CycleError, 'report changed'):
            self.cycle.finish()

    def test_unchanged_issue_is_assessed_and_unknown_refresh_is_explicit(self):
        # Recreate the snapshot fixture with no provider issue changes after repair.
        fresh = self.f.start()
        self.cycle.close('incomplete', 'fixture reset')
        self.f.select(fresh, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'second', 'repository': 'a', 'summary': 'Other repair'}])
        for rid in ('a', 'b'):
            self.f.record(fresh, rid, status='deferred', reason='Fixture boundary',
                issues=[{'id': 'second', 'status': 'deferred'}] if rid == 'a' else [],
                issue_backlog=[{'number': number, 'status': 'pending', 'reason': 'Future work'} for number in (7, 8)])
        packet = CYCLE.reconciliation.snapshot(fresh)
        self.assertEqual(packet['repositories']['a']['changed_issue_numbers'], [])
        self.assertEqual(packet['repositories']['a']['issue_numbers'], [7, 8])
        # A failed refresh freezes explicit unknown context and still releases repair.
        failed = self.f.start()
        self.f.select(failed, [{'acceptance_criteria': [{'id': 'source', 'description': 'Resolve the synthetic source defect', 'scope': 'source'}], 'id': 'third', 'repository': 'a', 'summary': 'Fixture repair'}])
        for rid in ('a', 'b'):
            self.f.record(failed, rid, status='deferred', reason='Fixture boundary',
                issues=[{'id': 'third', 'status': 'deferred'}] if rid == 'a' else [],
                issue_backlog=[{'number': number, 'status': 'pending', 'reason': 'Future work'} for number in (7, 8)])
        self.f.provider.issues_failed = True
        packet = CYCLE.reconciliation.snapshot(failed)
        self.assertIn('error', packet['repositories']['a'])
        self.assertFalse(failed.receipt['repair']['owner'])
        report = failed.run_dir / 'unknown.md'; report.write_text('Provider unavailable; issue reconciliation unknown')
        CYCLE.reconciliation.record(failed, {'repository': 'a', 'status': 'deferred', 'reason': 'Observed provider failure', 'report': str(report), 'decisions': []})
        CYCLE.reconciliation.record(failed, {'repository': 'b', 'status': 'deferred', 'reason': 'Observed provider failure', 'report': str(report), 'decisions': []})
        self.assertEqual(failed.finish()['status'], 'completed-with-deferrals')
        self.assertIn('finish_provider_error', failed.receipt['repositories']['a'])



if __name__ == '__main__':
    unittest.main()
