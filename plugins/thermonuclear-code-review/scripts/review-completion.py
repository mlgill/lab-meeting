# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Issue acceptance evidence, separate from delivery. No provider mutations."""
import hashlib
import json


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError('completion: ' + message)


def text(value):
    return type(value) is str and bool(value.strip())


def criteria(issue):
    items = issue.get('acceptance_criteria')
    require(type(items) is list and items, 'selection requires acceptance_criteria')
    require(all(type(item) is dict and set(item) == {'id', 'description', 'scope'}
                and text(item['id']) and text(item['description'])
                and item['scope'] in {'source', 'outside-authority'} for item in items),
            'criteria need id, description and source/outside-authority scope')
    require(len({item['id'] for item in items}) == len(items)
            and any(item['scope'] == 'source' for item in items), 'criteria require unique IDs and source work')
    return items


def context(issue, record):
    return {'selection': fingerprint(issue), 'source_head': record['reviewed_head'],
            'reports': record['reports'],
            'prs': [{'number': pr['number'], 'head': pr['head']} for pr in record['prs']
                    if issue['id'] in pr.get('issue_ids', [])]}


def validate(issue, record, assessment, read_artifact, independent_required):
    """Validate the stored contract; callers also recheck current provider heads.

    read_artifact accepts and verifies a hash-bound reference. Schema and linkage
    are enforceable; the reviewer remains responsible for the truth of evidence.
    """
    expected = criteria(issue)
    require(type(assessment) is dict and type(assessment.get('version')) is int and assessment['version'] == 1, 'unsupported assessment version')
    require(assessment.get('finding') == issue['id'] and assessment.get('context') == context(issue, record),
            'finding, selection, source head, PR heads or reports mismatch')
    require(text(assessment.get('authority')), 'explain the invoking authority and source scope')
    read_artifact(assessment['report'])
    entries = assessment['criteria']
    require(type(entries) is list and len(entries) == len(expected)
            and {item['id'] for item in entries} == {item['id'] for item in expected}, 'assess every selected criterion exactly once')
    scopes = {item['id']: item['scope'] for item in expected}
    blocked = False
    for entry in entries:
        require(entry['status'] in {'satisfied', 'unresolved'}, 'invalid criterion status')
        require(type(entry['evidence']) is list and entry['evidence'], 'criterion needs concrete evidence artifacts')
        for atom in entry['evidence']:
            read_artifact(atom)
        if entry['status'] == 'unresolved':
            blocked |= scopes[entry['id']] == 'source'
            require(entry.get('blocker_kind') in {'authority', 'security', 'ownership', 'external', 'unrecoverable', 'disproportionate'},
                    'blocker_kind must identify an evidenced stopping boundary')
            require(all(text(entry.get(key)) for key in ('blocker', 'why_stop', 'next_condition')),
                    'unresolved criterion needs blocker, why_stop and next_condition')
            alternatives = entry.get('alternatives')
            require(type(alternatives) is list and alternatives
                    and all(type(item) is dict and set(item) == {'approach', 'result'}
                            and all(text(value) for value in item.values()) for item in alternatives),
                    'unresolved criterion needs bounded alternatives and results (including established authority boundaries)')
        else:
            require(scopes[entry['id']] == 'source', 'outside-authority acceptance must remain unresolved in this source run')
            require(not any(key in entry for key in ('blocker_kind', 'blocker', 'why_stop', 'next_condition', 'alternatives')),
                    'satisfied criterion contradicts blocker fields')
    require(assessment['source_status'] == ('blocked' if blocked else 'source_complete'), 'source status contradicts criteria')
    require(not blocked or not any(item['id'] == issue['id'] and item['status'] == 'not-actionable' for item in record['issues']),
            'not-actionable outcome contradicts unresolved source criteria')
    require(assessment['operational_status'] == ('outside-authority' if 'outside-authority' in scopes.values() else 'not-applicable'),
            'operational acceptance is separate from source completion')
    review = assessment.get('review')
    if independent_required:
        require(type(review) is dict and text(review.get('reviewer')) and review.get('independent') is True
                and review.get('approved') is True, 'independent reviewer must approve full criteria and blockers')
        read_artifact(review['report'])
        for pr in record['prs']:
            if issue['id'] in pr.get('issue_ids', []) and 'final_review' in pr:
                require(review['report'] == pr['final_review']['report'], 'use the same independent patch review for issue acceptance')
    return assessment


def prepare(cycle, issues, record, supplied):
    require(type(supplied) is list and len(supplied) == len(issues)
            and {item['finding'] for item in supplied} == {item['id'] for item in issues}, 'every selected finding needs one assessment')
    def freeze(atom):
        require(type(atom) is dict and set(atom) == {'path', 'sha256'}, 'evidence must include expected artifact hash')
        require(cycle.artifact(atom['path']) == atom, 'review report changed after recording; evidence changed or artifact hash mismatch')
    for issue in issues:
        item = next(item for item in supplied if item['finding'] == issue['id'])
        validate(issue, record, item, freeze, cycle.values.get('final_review') is True)
    return supplied


def verify(cycle, provider=True):
    for rid, record in cycle.receipt['records'].items():
        issues = [issue for issue in cycle.receipt['selected_issues'] if issue['repository'] == rid]
        if issues:
            require(type(cycle.receipt.get('completion_contract_version')) is int
                    and cycle.receipt['completion_contract_version'] == 1, 'legacy completion is unknown; cannot certify repair')
            prepare(cycle, issues, record, record.get('completion_assessments'))
        for atom in record['reports'].values():
            require(cycle.artifact(atom['path']) == atom, 'discovery report changed after recording')
        if not provider:
            continue  # finish already validates deliveries from one fresh snapshot.
        repo = cycle.repository(rid)
        live = None
        for pr in record['prs']:
            require('delivery_state' in pr and 'draft' in pr, 'legacy PR readiness is unverified; refresh and record again')
            if pr['delivery_state'] in {'merged', 'merged-primary', 'merged-existing'}:
                actual = cycle.verify_merged_primary(repo, pr)[0] if pr['delivery_state'] == 'merged-primary' else cycle.verify_merged_delivery(repo, pr)
                require(actual['merge_commit'] == pr['merge_commit'], 'merged PR changed after recording')
            else:
                if live is None:
                    live = cycle.provider.open_prs(repo['configuration']['values']['remote'])
                for item in live:
                    if item['number'] == pr['number']:
                        cycle.verify_delivery_identity(repo, item)
                require(any(item['number'] == pr['number'] and item['head'] == pr['head']
                            and item['draft'] == pr['draft'] and item['base_ref'] == repo['base_ref'] for item in live), 'PR head/base/readiness changed')
            for field in ('final_review', 'merge_gate'):
                if field in pr:
                    atom = pr[field]['report']
                    require(cycle.artifact(atom['path']) == atom, 'independent review or merge evidence changed')
