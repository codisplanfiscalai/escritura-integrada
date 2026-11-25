"""Gate Linux: manifests, suite de testes, sintaxe e interface compilada."""
from __future__ import annotations

import argparse
import compileall
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from .release import sha, write_json
from .versioning import verify_local
from scripts.build_windows import frontend_assets


def test_ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        else:
            yield test.id()


def partition(suite, count):
    """Keep every discovered module together, including class/module fixtures."""
    groups = [unittest.TestSuite() for _ in range(count)]
    weights = [0] * count
    modules = list(suite)
    assignments = {}
    for position in sorted(range(len(modules)), key=lambda i: -modules[i].countTestCases()):
        group = min(range(count), key=weights.__getitem__)
        assignments[position] = group
        weights[group] += modules[position].countTestCases()
    for position, module in enumerate(modules):
        groups[assignments[position]].addTest(module)
    return groups


def inventory(groups):
    result = []
    for group in groups:
        ids = list(test_ids(group))
        result.append({'count': len(ids), 'sha256': hashlib.sha256('\n'.join(ids).encode()).hexdigest()})
    return result


def collect(directory, output, *, version, source_sha, count):
    reports, logs = [], []
    for index in range(count):
        path = directory / f'shard-{index}.json'
        report = json.loads(path.read_text(encoding='utf-8'))
        wanted = {'schema_version': 1, 'source_sha': source_sha, 'version': version,
                  'platform': 'linux', 'shard': index, 'ok': True, 'errors': 0, 'failures': 0}
        if any(report.get(key) != value for key, value in wanted.items()):
            raise ValueError(f'Relatório Linux inválido ou reprovado no grupo {index}.')
        assignment = report['shards']
        if len(assignment) != count or report['tests_run'] < 1 or report['tests_run'] != assignment[index]['count']:
            raise ValueError(f'Inventário incompleto no grupo Linux {index}.')
        if reports and (assignment != reports[0]['shards'] or report['frontend_assets'] != reports[0]['frontend_assets']):
            raise ValueError('Os grupos Linux não correspondem à mesma descoberta e interface.')
        reports.append(report)
        logs.append(f'Grupo {index + 1}/{count}\n' + path.with_suffix('.log').read_text(encoding='utf-8'))
    first = reports[0]
    if first.get('frontend_tests', {}).get('ok') is not True:
        raise ValueError('Verificação JavaScript ausente ou reprovada.')
    combined = {key: value for key, value in first.items() if key != 'shard'}
    for key in ('tests_run', 'failures', 'errors', 'skipped'):
        combined[key] = sum(report[key] for report in reports)
    combined['started_at'] = min(report['started_at'] for report in reports)
    combined['duration_seconds'] = max(report['duration_seconds'] for report in reports)
    combined['shard_duration_seconds'] = [report['duration_seconds'] for report in reports]
    write_json(output, combined)
    output.with_suffix('.log').write_text('\n'.join(logs), encoding='utf-8')
    print(json.dumps(combined, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--source-sha', required=True)
    parser.add_argument('--output', type=Path, default=Path('artifacts/linux-checks.json'))
    parser.add_argument('--shard', type=int, default=0)
    parser.add_argument('--shard-count', type=int, default=1)
    parser.add_argument('--collect', type=Path)
    args = parser.parse_args()
    if not 0 <= args.shard < args.shard_count:
        parser.error('Índice ou quantidade de grupos inválidos.')
    if args.collect is not None:
        try:
            collect(args.collect, args.output, version=args.version, source_sha=sha(args.source_sha), count=args.shard_count)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.exit(1, f'{exc}\n')
        return 0
    started = time.monotonic()
    report = {'schema_version': 1, 'ok': False, 'version': args.version, 'source_sha': sha(args.source_sha), 'platform': 'linux', 'started_at': datetime.now(timezone.utc).isoformat()}
    log = io.StringIO()
    try:
        verify_local(Path.cwd(), args.version)
        actual = subprocess.run(['git', 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        if actual != args.source_sha:
            raise ValueError('O checkout não corresponde ao commit planejado.')
        report['frontend_assets'] = frontend_assets(Path('frontend/dist'))
        if args.shard == 0:
            if not all(compileall.compile_dir(path, quiet=1) for path in ('app', 'scripts', 'tests')):
                raise ValueError('Falha de compilação sintática Python.')
            frontend_command = ['node', '--test', *[p.as_posix() for p in sorted(Path('frontend/tests').glob('*.test.js'))]]
            frontend = subprocess.run(frontend_command, capture_output=True, text=True, timeout=60)
            log.write(frontend.stdout + frontend.stderr + '\n')
            report['frontend_tests'] = {'command': ' '.join(frontend_command), 'ok': frontend.returncode == 0}
            if frontend.returncode:
                raise ValueError('Os testes da interface falharam.')
        with tempfile.TemporaryDirectory(prefix='escritura-ci-tests-') as data:
            os.environ['ESCRITURA_DATA_DIR'] = data
            os.environ['ESCRITURA_DEMO'] = '0'
            suite = unittest.defaultTestLoader.discover('tests')
            groups = partition(suite, args.shard_count)
            report.update(shard=args.shard, shards=inventory(groups))
            print(f'Grupo Linux {args.shard + 1}/{args.shard_count} com {groups[args.shard].countTestCases()} testes.', flush=True)
            result = unittest.TextTestRunner(stream=log, verbosity=2, durations=10).run(groups[args.shard])
        report.update(tests_run=result.testsRun, failures=len(result.failures), errors=len(result.errors), skipped=len(result.skipped), ok=result.wasSuccessful())
        if not result.testsRun:
            raise ValueError('Nenhum teste encontrado; publicação bloqueada.')
    except Exception as exc:
        report.update(ok=False, error=type(exc).__name__ + ': ' + str(exc))
    finally:
        report['duration_seconds'] = round(time.monotonic() - started, 3)
        write_json(args.output, report)
        args.output.with_suffix('.log').write_text(log.getvalue(), encoding='utf-8')
        print(log.getvalue())
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
