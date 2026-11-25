"""Reuse successful pull request checks only when their tested tree was merged."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess

from .github_api import GitHub
from .release import outputs, sha, write_json
from .versioning import MANIFESTS, OPTIONAL_MANIFESTS


def receipt(source, version):
    source = sha(source)
    tree = subprocess.check_output(['git', 'rev-parse', source + '^{tree}'], text=True).strip()
    return {'source_sha': source, 'tree_sha': sha(tree), 'version': version}


def find(gh, trigger, branch):
    trigger = sha(trigger)
    commit = gh.request('GET', gh.base + '/git/commits/' + trigger)
    tree = sha(commit['tree']['sha'])
    pull_requests = gh.request('GET', gh.base + '/commits/' + trigger + '/pulls')
    for pr in pull_requests:
        if pr.get('merge_commit_sha') != trigger or not pr.get('merged_at') or pr['base']['ref'] != branch:
            continue
        head = sha(pr['head']['sha'])
        runs = gh.request('GET', gh.base + '/actions/workflows/ci.yml/runs?event=pull_request&status=success&head_sha=' + head)
        for run in runs['workflow_runs']:
            if run.get('head_sha') != head or run.get('conclusion') != 'success':
                continue
            associations = run.get('pull_requests', [])
            if not any(link.get('number') == pr['number']
                       and link.get('base', {}).get('ref') == branch
                       and link.get('head', {}).get('sha') == head
                       and link.get('head', {}).get('repo', {}).get('id') == pr['head']['repo']['id']
                       for link in associations):
                continue
            # The workflow's checkout is GitHub's synthetic merge commit. For a
            # merge or squash commit with the same tree, CI tested the delivered code.
            base = next(link['base']['sha'] for link in associations if link.get('number') == pr['number'])
            sources = gh.request('GET', gh.base + f"/actions/runs/{run['id']}/artifacts")
            present = {item['name'] for item in sources['artifacts'] if not item['expired']}
            if {'pr-validation', 'linux-report', 'browser-evidence'} <= present:
                return {'run_id': int(run['id']), 'tree_sha': tree, 'base_sha': sha(base)}
    return None


def verify(gh, data, *, expected_tree, expected_source, trigger, base):
    if sha(data['tree_sha']) != sha(expected_tree):
        raise ValueError('A árvore testada na PR difere do merge.')
    source = sha(data['source_sha'])
    tested = gh.request('GET', gh.base + '/git/commits/' + source, missing=True)
    if (not tested or sha(tested['tree']['sha']) != expected_tree
            or not tested['parents'] or tested['parents'][0]['sha'] != sha(base)):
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
               base=os.environ['TESTED_BASE'])


if __name__ == '__main__':
    main()
