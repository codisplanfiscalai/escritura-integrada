"""Reuse successful pull request checks only when their tested tree was merged."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess

from .github_api import GitHub
from .release import outputs, sha, write_json
from .versioning import MANIFESTS, OPTIONAL_MANIFESTS, SemVer


def receipt(source, version):
    source = sha(source)
    tree = subprocess.check_output(['git', 'rev-parse', source + '^{tree}'], text=True).strip()
    return {'source_sha': source, 'tree_sha': sha(tree), 'version': version}


def find(gh, trigger, branch):
    trigger = sha(trigger)
    commit = gh.request('GET', gh.base + '/git/commits/' + trigger)
    tree = sha(commit['tree']['sha'])
    if not commit['parents']:
        return None
    base = sha(commit['parents'][0]['sha'])
    pull_requests = gh.request('GET', gh.base + '/commits/' + trigger + '/pulls')
    for pr in pull_requests:
        if pr.get('merge_commit_sha') != trigger or not pr.get('merged_at') or pr['base']['ref'] != branch:
            continue
        head = sha(pr['head']['sha'])
        head_repo = (pr['head'].get('repo') or {}).get('id')
        if not head_repo:
            continue
        runs = gh.request('GET', gh.base + '/actions/workflows/ci.yml/runs?event=pull_request&status=success&head_sha=' + head)
        for run in runs['workflow_runs']:
            if (run.get('event') != 'pull_request' or run.get('path') != '.github/workflows/ci.yml'
                    or run.get('conclusion') != 'success' or run.get('head_sha') != head
                    or (run.get('head_repository') or {}).get('id') != head_repo
                    or run.get('head_branch') != pr['head']['ref']):
                continue
            associations = run.get('pull_requests', [])
            # GitHub may return an empty association list after the merge. A
            # conflicting association must still be rejected. In both cases
            # verify() checks the PR/run version, both parents and the tree.
            if associations and not any(link.get('number') == pr['number']
                       and link.get('base', {}).get('ref') == branch
                       and link.get('base', {}).get('sha') == base
                       and link.get('head', {}).get('sha') == head
                       and (link.get('head', {}).get('repo') or {}).get('id') == head_repo
                       for link in associations):
                continue
            sources = gh.request('GET', gh.base + f"/actions/runs/{run['id']}/artifacts")
            present = {item['name'] for item in sources['artifacts'] if not item['expired']}
            if {'pr-validation', 'linux-report', 'browser-evidence'} <= present:
                return {'run_id': int(run['id']), 'tree_sha': tree, 'base_sha': base, 'head_sha': head,
                        'prerelease': f"pr.{pr['number']}.{run['run_number']}"}
    return None


def verify(gh, data, *, expected_tree, expected_source, trigger, base, head, prerelease):
    if SemVer.parse(data['version']).prerelease != tuple(prerelease.split('.')):
        raise ValueError('O relatório pertence a outra PR ou execução.')
    if sha(data['tree_sha']) != sha(expected_tree):
        raise ValueError('A árvore testada na PR difere do merge.')
    source = sha(data['source_sha'])
    tested = gh.request('GET', gh.base + '/git/commits/' + source, missing=True)
    if (not tested or sha(tested['tree']['sha']) != expected_tree
            or [p['sha'] for p in tested['parents']] != [sha(base), sha(head)]):
        raise ValueError('A evidência não corresponde ao commit de validação da PR.')
    changes = subprocess.check_output(['git', 'diff', '--name-only', '-z', sha(trigger), sha(expected_source)],
                                      text=True).split('\0')
    if set(filter(None, changes)) - set((*MANIFESTS, *OPTIONAL_MANIFESTS)):
        raise ValueError('O commit de preparação alterou arquivos além dos manifests de versão.')


def main():
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('receipt', 'find', 'verify'))
    args = parser.parse_args()
    path = Path('build/pr-validation.json')
    if args.action == 'receipt':
        write_json(path, receipt(os.environ['SOURCE_SHA'], os.environ['RELEASE_VERSION']))
    elif args.action == 'find':
        hit = find(GitHub(), os.environ['TRIGGER_SHA'], os.environ['RELEASE_BRANCH'])
        if hit:
            outputs(hit)
    else:
        verify(GitHub(), json.loads(path.read_text()), expected_tree=os.environ['TESTED_TREE'],
               expected_source=os.environ['SOURCE_SHA'], trigger=os.environ['TRIGGER_SHA'],
               base=os.environ['TESTED_BASE'], head=os.environ['TESTED_HEAD'], prerelease=os.environ['TESTED_PRERELEASE'])


if __name__ == '__main__':
    main()
