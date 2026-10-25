# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Export/validate delivery evidence from resident receipts. No provider writes."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

COMPLETED = {'completed', 'completed-with-deferrals'}

def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(value):
    require(type(value) is dict and set(value) == {'host', 'id', 'name'}
            and type(value['id']) is int and value['id'] > 0
            and type(value['host']) is str and re.fullmatch(r'[a-z0-9.-]+', value['host'])
            and type(value['name']) is str and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', value['name']),
            'invalid stable repository identity')
    return f"{value['host']}:{value['id']}"


def revision(value):
    return type(value) is str and re.fullmatch(r'[0-9a-f]{40,64}', value) is not None


def artifact(root, atom):
    require(type(atom) is dict and set(atom) == {'path', 'sha256'}, 'invalid evidence reference')
    path = (root / atom['path']).resolve(strict=True)
    require(path.is_relative_to(root) and path.is_file() and sha(path) == atom['sha256'], 'evidence hash/path mismatch')
    return atom


def export(paths):
    """Union required deliveries across chronological receipts; latest evidence wins.

    An interrupted update supersedes old success conservatively. Omission never
    removes a requirement. Repeating identical inputs is idempotent.
    """
    sources, receipts, runs = [], [], set()
    for raw in paths:
        path = Path(raw).resolve(strict=True)
        value = json.loads(path.read_text())
        require(value['schema_version'] == 1, 'unsupported resident receipt version')
        require(value['status'] in COMPLETED | {'incomplete'}, 'unsupported resident completion state')
        version = value['delivery_contract_version'] if 'delivery_contract_version' in value else None
        require(version in (None, 1), 'unsupported delivery contract version')
        require(value['run_id'] not in runs, 'duplicate run receipt')
        runs.add(value['run_id'])
        sources.append({'path': str(path), 'sha256': sha(path), 'run_id': value['run_id']})
        receipts.append((value, path.parent, version))
    require(receipts, 'at least one resident receipt is required')
    require([r['started_at'] for r, _, _ in receipts] == sorted(r['started_at'] for r, _, _ in receipts),
            'receipts must be chronological')
    requirements, observations, findings, legacy, existing = {}, {}, {}, [], {}
    for receipt, root, version in receipts:
        if version is None:
            legacy.append({'run_id': receipt['run_id'], 'reason': 'legacy delivery contract/evidence is unverified'})
        repositories = receipt['repositories']
        for rid, repo in repositories.items():
            if 'repository_identity' in repo:
                identity(repo['repository_identity'])
        selected = {item['id']: item for item in receipt['selected_issues']}
        for item in selected.values():
            repo = repositories[item['repository']]
            if 'repository_identity' not in repo:
                legacy.append({'run_id': receipt['run_id'], 'finding': item['id'], 'reason': 'legacy repository identity is unverified'})
                continue
            origin = repo['repository_identity']
            key = identity(origin) + ':' + item['id']
            findings[key] = {'id': key, 'finding': item['id'], 'repository_identity': origin, 'summary': item['summary']}
        for item in receipt['delivery_requirements'] if version == 1 else []:
            require(set(item) == {'id', 'finding', 'repository', 'role', 'number', 'owner', 'reason', 'origin_identity', 'repository_identity'},
                    'malformed required delivery')
            origin, target = identity(item['origin_identity']), identity(item['repository_identity'])
            require(item['role'] in {'primary', 'companion'} and all(type(item[k]) is str and item[k].strip() for k in ('id', 'finding', 'owner', 'reason'))
                    and (item['number'] is None or type(item['number']) is int and item['number'] > 0), 'invalid required delivery')
            finding = origin + ':' + item['finding']
            require(finding in findings, 'required delivery lacks canonical finding provenance')
            key = finding + ':' + item['id']
            if key in requirements:
                prior = requirements[key]
                require(all(prior[k] == item[k] for k in ('role', 'origin_identity', 'repository_identity'))
                        and (prior['number'] is None or prior['number'] == item['number']), 'required delivery identity changed')
            requirements[key] = item
        for rid, record in receipt['records'].items():
            repo = repositories[rid]
            if 'repository_identity' not in repo:
                legacy.append({'run_id': receipt['run_id'], 'repository': rid, 'reason': 'legacy repository identity is unverified'})
                continue
            target = identity(repo['repository_identity'])
            for pr in record['prs']:
                require(type(pr['number']) is int and pr['number'] > 0 and revision(pr['head']), 'invalid PR identity/head')
                key = (target, pr['number'])
                require(pr['url'].casefold() == f"https://{repo['repository_identity']['host']}/{repo['repository_identity']['name']}/pull/{pr['number']}".casefold(),
                        'PR URL/repository identity mismatch')
                if pr.get('delivery_state') in {'merged-existing', 'deferred-existing'}:
                    existing[key] = repo['repository_identity']
                if pr.get('delivery_state') == 'merged-primary' and key in observations and receipt['status'] in COMPLETED:
                    prior = observations[key][0]
                    if prior.get('delivery_state') == 'merged' and all(pr[k] == prior[k] for k in ('head', 'merge_commit')):
                        continue  # Keep the original hash-bound merge gate; never fabricate it on resume.
                observations[key] = (pr, receipt, root, rid)
    # Existing startup PRs have delivery provenance without inventing a finding.
    for (target, number), repository in existing.items():
        key = f'{target}:pull:{number}'
        requirements[key] = {'id': key, 'finding': None, 'role': 'existing', 'number': number,
                             'repository_identity': repository, 'origin_identity': repository,
                             'owner': 'review-and-repair', 'reason': 'existing startup PR delivery'}
    deliveries = []
    for key, item in requirements.items():
        finding = identity(item['origin_identity']) + ':' + item['finding'] if item['finding'] is not None else None
        entry = {'id': key, 'finding': finding, 'role': item['role'], 'repository_identity': item['repository_identity'],
                 'number': item['number'], 'owner': item['owner'], 'state': 'pending', 'reason': item['reason'], 'evidence': None}
        observation = observations.get((identity(item['repository_identity']), item['number']))
        if observation is None:
            entry['reason'] = 'required delivery has no recorded PR evidence: ' + item['reason']
        else:
            pr, receipt, root, rid = observation
            relation = 'issue_ids' if item['role'] == 'primary' else 'companion_issue_ids'
            require(item['role'] == 'existing' or item['finding'] in pr.get(relation, []), 'required delivery PR has wrong canonical relationship')
            entry['reason'] = 'review-and-repair must finish delivery and exact-head evidence'
            if 'reason' in pr:
                entry['reason'] = pr['reason']
            if receipt['status'] not in COMPLETED:
                entry['reason'] = 'interrupted resident run; reconcile uncertain effects before retry'
            elif receipt.get('delivery_contract_version') == 1 and pr.get('delivery_state') in {'merged', 'merged-existing'} and 'merge_gate' in pr and 'final_review' in pr:
                gate, review = pr['merge_gate'], pr['final_review']
                require(gate['head'] == review['head'] == pr['head'] and review['approved'] is True
                        and revision(gate['base_head']) and revision(pr['merge_commit'])
                        and all(gate[k] is True for k in ('tests_passed', 'dependencies_ready', 'base_reassessed', 'expected_head_guard')),
                        'stale or incomplete exact-head merge evidence')
                evidence = {'run_id': receipt['run_id'], 'reviewed_head': review['head'], 'tested_head': gate['head'],
                            'base_head': gate['base_head'], 'merge_commit': pr['merge_commit'], 'url': pr['url'],
                            'review_report': artifact(root, review['report']), 'gate_report': artifact(root, gate['report'])}
                entry.update(state='source-verified', reason='Release must validate scope/current provider state and record target verification', evidence=evidence)
            else:
                entry['reason'] = 'merge/readiness evidence is unverified; ' + entry['reason']
        deliveries.append(entry)
    for finding in findings.values():
        required = [item for item in deliveries if item['finding'] == finding['id']]
        primary = [item for item in required if item['role'] == 'primary']
        finding['state'] = 'source-verified' if primary and all(item['state'] == 'source-verified' for item in required) else 'pending'
        finding['reason'] = 'Release verification remains separate' if finding['state'] == 'source-verified' else 'required deliveries or their evidence remain pending'
        if not primary:
            finding['reason'] = 'complete required delivery set was not declared; review-and-repair must declare primary/companions'
    return {'schema_version': 1, 'kind': 'review-delivery', 'sources': sources,
            'findings': sorted(findings.values(), key=lambda x: x['id']),
            'deliveries': sorted(deliveries, key=lambda x: x['id']), 'unverified_legacy': legacy}


def validate(value):
    require(value['schema_version'] == 1 and value['kind'] == 'review-delivery', 'unsupported delivery export version/kind')
    for source in value['sources']:
        require(sha(Path(source['path'])) == source['sha256'], 'source receipt hash mismatch')
    require(export([source['path'] for source in value['sources']]) == value, 'delivery export differs from source receipts')
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('export').add_argument('receipts', nargs='+')
    sub.add_parser('validate').add_argument('export')
    args = parser.parse_args()
    try:
        value = export(args.receipts) if args.command == 'export' else validate(json.loads(Path(args.export).read_text()))
        print(json.dumps(value, indent=2, sort_keys=True))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps({'status': 'error', 'error': str(error)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
