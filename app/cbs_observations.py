"""Bounded, offline evidence register. Acceptance is syntax, never fiscal authority.

No current-position selection, cursor, persistence, tax calculation or I/O apart
from the existing normalizer reading its pinned local schemas.
"""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
import re

from .cbs_returns import normalize_return, _dump, _time

MAX_ATTEMPTS = 256
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_TOTAL_ROWS = 50000
MAX_CONTROL_BYTES = 4096
CONTEXT = {'environment', 'query', 'version', 'schema_version', 'ni',
           'niConsumidor', 'ticket', 'observed_at', 'coverage'}
WINDOW = {'status', 'start', 'end', 'continuity_proven', 'evidence_ref',
          'mode', 'last_completed_at', 'request_at'}
OUTCOMES = {'received', 'error', 'missing', 'expired'}


def _id(value):
    return sha256(_dump(value).encode()).hexdigest()


def _controls(attempt):
    if not isinstance(attempt, dict) or set(attempt) != {'raw', 'context', 'outcome', 'source_ref'}:
        raise ValueError('explicit raw/context/outcome/source_ref required')
    ctx = attempt['context']
    if not isinstance(ctx, dict) or set(ctx) - CONTEXT or CONTEXT - {'niConsumidor', 'coverage'} - set(ctx):
        raise ValueError('unknown or missing context field')
    if not isinstance(attempt['outcome'], str) or attempt['outcome'] not in OUTCOMES:
        raise ValueError('unknown observation outcome')
    for key, value in ctx.items():
        if key != 'coverage' and not (value is None or isinstance(value, str)):
            raise ValueError('context fields must be textual or unknown')
    window = ctx.get('coverage')
    if window is not None and (not isinstance(window, dict) or set(window) - WINDOW or
            any(not (v is None or isinstance(v, (str, bool))) for v in window.values())):
        raise ValueError('unsupported declared coverage metadata')
    if ctx['environment'] not in {'synthetic', 'piloto-producao-restrita', 'beta-producao'} or ctx['query'] not in {'debito', 'credito'}:
        raise ValueError('explicit supported environment/flow required')
    if not isinstance(ctx['ni'], str) or not re.fullmatch(r'[0-9]{8}', ctx['ni']):
        raise ValueError('explicit taxpayer base required')
    _time(ctx['observed_at'])
    if attempt['source_ref'] is not None and not isinstance(attempt['source_ref'], str):
        raise ValueError('source reference must be textual or unknown')
    if attempt['raw'] is not None and not isinstance(attempt['raw'], bytes):
        raise ValueError('raw bytes or explicit absence required')
    if attempt['outcome'] == 'received' and attempt['raw'] is None:
        raise ValueError('received outcome requires bytes')
    control = {k: v for k, v in attempt.items() if k != 'raw'}
    if len(_dump(control).encode()) > MAX_CONTROL_BYTES:
        raise ValueError('observation metadata limit exceeded')
    return control


def _coverage(declared):
    result = dict(declared=deepcopy(declared), status='unknown', issues=[],
                  coverage_complete=False, authority_verified=False)
    if declared is None:
        result['issues'].append('WINDOW_NOT_PROVIDED')
        return result
    try:
        start, end = _time(declared.get('start')), _time(declared.get('end'))
        if start > end:
            raise ValueError('reversed interval')
        result['status'] = 'declared'
        previous = declared.get('last_completed_at')
        if previous is not None and _time(previous) < start:
            result['issues'].append('DECLARED_WINDOW_GAP')
        if declared.get('request_at') is not None:
            _time(declared['request_at'])
    except (TypeError, ValueError):
        result['status'] = 'incomplete_or_inconsistent'
        result['issues'].append('WINDOW_MISSING_OR_INVALID_DATES')
    if not declared.get('evidence_ref'):
        result['issues'].append('WINDOW_SOURCE_NOT_PROVIDED')
    if declared.get('mode') == 'current_month':
        result['issues'].append('DECLARED_CURRENT_MONTH_ONLY')
    elif declared.get('mode') == 'bounded_incremental':
        result['issues'].append('DECLARED_INCREMENTAL_WINDOW')
    result['issues'].append('DECLARATION_DOES_NOT_PROVE_CONTINUITY')
    return result


def register_observations(attempts):
    """Return immutable-by-copy observations from caller-supplied attempts.

Rebuild from old+new attempts; exact replay is idempotent. No declared coverage,
timestamp or valid schema authenticates the source or chooses a fiscal position.
Invalid control envelopes and resource exhaustion fail without partial output.
"""
    if not isinstance(attempts, (list, tuple)) or len(attempts) > MAX_ATTEMPTS:
        raise ValueError('bounded attempt list required')
    controls = [_controls(a) for a in attempts]
    if sum(len(a['raw']) for a in attempts if a['raw'] is not None) > MAX_TOTAL_BYTES:
        raise ValueError('total raw byte limit exceeded')
    artifacts, receipts, groups = {}, {}, defaultdict(list)
    total_rows = 0
    for attempt, control in zip(attempts, controls):
        raw = attempt['raw']
        raw_hash = sha256(raw).hexdigest() if raw is not None else None
        receipt_id = _id(dict(control=control, raw_sha256=raw_hash))
        if receipt_id in receipts:
            continue
        ctx = control['context']
        scope = {k: v for k, v in ctx.items() if k != 'observed_at'}
        artifact_id = _id(dict(scope=scope, raw_sha256=raw_hash,
                               source_ref=control['source_ref'], outcome=control['outcome'])) if raw is not None else None
        receipts[receipt_id] = dict(receipt_id=receipt_id, artifact_id=artifact_id,
                                    **deepcopy(control), coverage=_coverage(ctx.get('coverage')),
                                    issues=[] if control['outcome'] == 'received' else ['RETURN_'+control['outcome'].upper()])
        if artifact_id is None or artifact_id in artifacts:
            continue
        normalized = normalize_return(raw, ctx) if control['outcome'] == 'received' else None
        rows = deepcopy(normalized['positions']) if normalized and normalized['status'] == 'valid' else []
        total_rows += len(rows)
        if total_rows > MAX_TOTAL_ROWS:
            raise ValueError('total position limit exceeded')
        # Reception time belongs to receipts; do not let input order choose it.
        for row in rows:
            row.pop('observed_at', None)
        artifact = dict(artifact_id=artifact_id, raw_bytes=raw, raw_sha256=raw_hash,
                        declared_scope=deepcopy(scope), source_ref=control['source_ref'],
                        status='accepted_offline' if normalized and normalized['status'] == 'valid' else 'not_accepted',
                        normalizer_status=normalized['status'] if normalized else None,
                        issues=list(normalized['issues']) if normalized else ['RETURN_NOT_RECEIVED_SUCCESSFULLY'],
                        metadata={k: normalized.get(k) for k in ('ni', 'niConsumidor', 'geradoEm', 'ticket')} if normalized else {},
                        coverage=_coverage(ctx.get('coverage')), positions=rows,
                        source_authenticity_verified=False)
        if not control['source_ref']:
            artifact['issues'].append('SOURCE_REFERENCE_NOT_PROVIDED')
        artifacts[artifact_id] = artifact
        for index, row in enumerate(rows):
            key = _dump(dict(scope=row['scope'], declared_window=ctx.get('coverage')))
            groups[key].append((artifact_id, index, row))
    positions = []
    for key in sorted(groups):
        evidence = groups[key]
        updates, identity, issues = defaultdict(set), set(), []
        for aid, index, row in evidence:
            updates[_time(row['atualizacao'])].add(row['position_sha256'])
            identity.add((row['emissao'], row['registro']))
        if len(identity) > 1:
            issues.append('SAME_KEY_INCOMPATIBLE_IDENTITY')
        if any(len(hashes) > 1 for hashes in updates.values()):
            issues.append('SAME_UPDATE_CONFLICT_OR_TIE')
        conflict = bool(issues)
        if len(updates) > 1:
            issues.append('MULTIPLE_UPDATES_NO_PRECEDENCE_ASSERTED')
        if len({(aid, row['position_sha256']) for aid, _, row in evidence}) < len(evidence):
            issues.append('DUPLICATE_LOGICAL_POSITION_IN_RETURN')
        positions.append(dict(**json.loads(key), status='conflict' if conflict else 'observed',
                              evidence=sorted([dict(artifact_id=aid, position_index=index) for aid, index, _ in evidence], key=_dump),
                              issues=issues, selected=None, effective_position_verified=False))
    hashes = defaultdict(set)
    for artifact in artifacts.values():
        hashes[artifact['raw_sha256']].add(_dump(artifact['declared_scope']))
    issues = ['NO_FULL_HISTORY_OR_ZERO_BALANCE_INFERENCE', 'NO_OFFICIAL_PRECEDENCE_ASSERTED']
    if any(len(scopes) > 1 for scopes in hashes.values()):
        issues.append('SAME_BYTES_DIFFERENT_DECLARED_SCOPE')
    return dict(kind='CBS_OFFLINE_OBSERVATION_REGISTER', receipts=sorted(receipts.values(), key=lambda r: r['receipt_id']),
                artifacts=sorted(artifacts.values(), key=lambda a: a['artifact_id']), positions=positions,
                issues=issues, coverage_complete=False, complete_official_base=False,
                source_authenticity_verified=False, fiscal_calculation_created=False,
                accounting_created=False, final_balance_calculated=False, transmitted=False)
