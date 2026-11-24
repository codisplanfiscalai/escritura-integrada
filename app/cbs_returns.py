"""Offline CBS v1.3 return evidence and document comparison. No fiscal calculation.

Schemas are canonical copies read from public documentation, not downloaded via
an application HTTP client. Only the pinned schemas' vocabulary is implemented.
"""
from collections import defaultdict
from copy import deepcopy
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re

SCHEMAS = {'debito': '42bf658516dda2133be334a13d07c158a10ce66ef9e3872e3053cf2b985f89a8',
           'credito': 'cb13b7e690f87602f035c7c29a0ecbf8401de216144ec0370d49ab715614c482'}
DIMENSIONS = ('environment', 'query', 'ni', 'niConsumidor', 'version', 'schema_sha256', 'pa', 'origem', 'documento', 'chave')
MAX_BYTES, MAX_ROWS = 8 * 1024 * 1024, 50000


def _time(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)', value):
        raise ValueError('ISO date-time with timezone required')
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def _money(value):
    if isinstance(value, bool) or not isinstance(value, (int, Decimal, str)):
        raise ValueError('exact monetary value required')
    number = Decimal(value)
    if not number.is_finite() or number % Decimal('.01'):
        raise ValueError('invalid monetary precision')
    return format(number, '.2f')


def _dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), default=str)


def _pairs(values):
    out = {}
    for key, value in values:
        if key in out:
            raise ValueError('duplicate JSON property: '+key)
        out[key] = value
    return out


def _validate(value, schema, root, path='$'):
    """Closed subset of Draft 2020-12 used by the two immutable schemas, offline."""
    allowed = {'$schema', '$id', 'title', '$defs', '$ref', 'type', 'required', 'properties',
               'additionalProperties', 'items', 'minItems', 'minLength', 'maxLength', 'pattern', 'format', 'enum', 'multipleOf'}
    if set(schema) - allowed:
        raise ValueError('unsupported schema keyword')
    if '$ref' in schema:
        if schema['$ref'] != '#/$defs/valorMonetario':
            raise ValueError('unsupported schema reference')
        return _validate(value, root['$defs']['valorMonetario'], root, path)
    kind = schema['type']
    ok = {'object': isinstance(value, dict), 'array': isinstance(value, list),
          'string': isinstance(value, str), 'integer': not isinstance(value, bool) and (type(value) is int or isinstance(value, Decimal) and value.is_finite() and value % 1 == 0),
          'number': not isinstance(value, bool) and isinstance(value, (int, Decimal))}[kind]
    if not ok:
        raise ValueError(path+': wrong type')
    if kind == 'object':
        if set(schema.get('required', [])) - set(value):
            raise ValueError(path+': required property missing')
        if schema.get('additionalProperties') is False and set(value) - set(schema['properties']):
            raise ValueError(path+': unknown property')
        for key, child in value.items():
            _validate(child, schema['properties'][key], root, path+'.'+key)
    elif kind == 'array':
        if len(value) < schema.get('minItems', 0):
            raise ValueError(path+': too few items')
        for i, child in enumerate(value):
            _validate(child, schema['items'], root, path+f'[{i}]')
    elif kind == 'string':
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', MAX_BYTES):
            raise ValueError(path+': string size')
        if 'pattern' in schema and not re.search(schema['pattern'], value, flags=re.ASCII):
            raise ValueError(path+': pattern')
        if schema.get('format') == 'date-time':
            _time(value)
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError(path+': enum')
    if 'multipleOf' in schema:
        _money(value)


def _monetary_fields(value, schema, prefix='cbs'):
    fields = {}
    for key, child_schema in schema['properties'].items():
        path = prefix+'.'+key
        if '$ref' in child_schema:
            present = key in value
            fields[path] = dict(value=_money(value[key]) if present else '0.00', present=present,
                                basis='declared' if present else 'omitted_zero_document_present_v1.3')
        else:
            fields.update(_monetary_fields(value[key], child_schema, path))
    return fields


def normalize_return(raw, context):
    """Preserve original bytes, consumer and taxpayer separately; never fetch data."""
    if not isinstance(raw, bytes):
        raise TypeError('raw must be bytes')
    result = dict(raw_bytes=raw, raw_sha256=sha256(raw).hexdigest(), context=deepcopy(context),
                  status='invalid', issues=[], positions=[], coverage_complete=False,
                  is_official_complete_base=False, writes_data=False)
    try:
        if len(raw) > MAX_BYTES:
            raise ValueError('return exceeds byte limit')
        payload = json.loads(raw.decode('utf-8'), parse_float=Decimal, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)), object_pairs_hook=_pairs)
        query = context.get('query')
        if query not in SCHEMAS:
            raise ValueError('query must be debito or credito')
        if context.get('version') != '1.3' or context.get('schema_version') != '1.0.0':
            result.update(status='unsupported_version');raise ValueError('unsupported contract/schema version')
        if context.get('environment') not in ('synthetic', 'piloto-producao-restrita', 'beta-producao'):
            raise ValueError('explicit environment required; no endpoint inferred')
        _time(context.get('observed_at'))
        schema_raw = (Path(__file__).parent/'cbs_reference'/f'{query}-retorno.schema.json').read_bytes()
        if sha256(schema_raw).hexdigest() != SCHEMAS[query]:
            raise ValueError('schema digest mismatch')
        schema = json.loads(schema_raw, parse_float=Decimal)
        _validate(payload, schema, schema)
        if payload['ni'] != context.get('ni') or payload['tiqueteSolicitacao'] != context.get('ticket'):
            raise ValueError('taxpayer base or ticket does not match declared scope')
        if context.get('niConsumidor') is not None and payload['niConsumidor'] != context['niConsumidor']:
            raise ValueError('consumer does not match declared scope')
        result['ni'], result['niConsumidor'] = payload['ni'], payload['niConsumidor']
        result['geradoEm'], result['ticket'] = payload['geradoEm'], payload['tiqueteSolicitacao']
        kind = 'debitos' if query == 'debito' else 'creditos'
        row_schema = schema['properties']['apuracao']['items']['properties'][kind]['items']
        positions = []
        for group in payload['apuracao']:
            for row in group[kind]:
                if len(positions) >= MAX_ROWS:
                    raise ValueError('return exceeds position limit')
                scope = {k: context[k] for k in ('environment', 'query', 'version')}
                scope.update(ni=payload['ni'], niConsumidor=payload['niConsumidor'], schema_sha256=SCHEMAS[query],
                             pa=group['pa'], origem=int(row['origem']), documento=int(row['documento']), chave=row['chave'])
                positions.append(dict(scope=scope, monetary=_monetary_fields(row['cbs'], row_schema['properties']['cbs']),
                    emissao=row['emissao'], registro=row['registro'], atualizacao=row['atualizacao'],
                    ticket=payload['tiqueteSolicitacao'], geradoEm=payload['geradoEm'], observed_at=context['observed_at'],
                    raw_sha256=result['raw_sha256'], position_sha256=sha256(_dump(row).encode()).hexdigest()))
        result.update(status='valid', positions=positions, empty_window=not positions)
        result['issues'].append('INCREMENTAL_WINDOW_IS_NOT_COMPLETE_HISTORY')
    except (ValueError, TypeError, KeyError, InvalidOperation, RecursionError) as exc:
        result['issues'].append(str(exc))
    return result


def _scope_key(scope):
    return tuple(scope.get(k) for k in DIMENSIONS)


def _local_total(candidate, scope):
    if candidate.get('scope') != scope or candidate.get('field') != 'cbs.apurado' or candidate.get('basis') != 'local_rule_results':
        raise ValueError('local scope or comparable semantics unproven')
    if not candidate.get('snapshot_fingerprint') or not candidate.get('document_version'):
        raise ValueError('local version/fingerprint missing')
    expected = candidate.get('expected_item_ids')
    rows = candidate.get('items', [])
    if not isinstance(expected, list) or not expected or len(set(expected)) != len(expected):
        raise ValueError('local item coverage missing')
    if len(rows) != len(expected) or {x.get('id') for x in rows} != set(expected):
        raise ValueError('local item coverage incomplete/duplicated')
    if any(not x.get('source') or not x.get('rule_version') for x in rows):
        raise ValueError('local calculation evidence missing')
    return _money(sum((Decimal(_money(x['apurado'])) for x in rows), Decimal(0)))


def compare_returns(envelopes, local_candidates):
    """Pure rehearsal: updates form history, unique latest positions are not sums."""
    archives, seen, buckets, archive_issues = [], {}, defaultdict(list), []
    for envelope in envelopes:
        identity = (tuple(envelope['context'].get(k) for k in ('environment','query','version','schema_version','ni','ticket')), envelope['raw_sha256'])
        if identity in seen:
            if envelope['context'] in seen[identity]['observations']:
                continue
            seen[identity]['observations'].append(envelope['context'])
        else:
            archive = {k: deepcopy(envelope[k]) for k in ('raw_sha256', 'context', 'status', 'issues')}
            archive['metadata'] = {k: envelope.get(k) for k in ('ni','niConsumidor','geradoEm','ticket')}
            archive['observations'] = [envelope['context']]
            seen[identity] = archive
            archives.append(archive)
        if envelope['status'] != 'valid':
            archive_issues.append('UNREADABLE_OR_UNSUPPORTED_RETURN')
        for row in envelope['positions']:
            buckets[_scope_key(row['scope'])].append((row, envelope['context']))
    comparisons = []
    for key in sorted(buckets, key=str):
        history = buckets[key]
        history.sort(key=lambda x: (_time(x[0]['atualizacao']), x[0]['position_sha256'], x[0]['raw_sha256'], _dump(x[1])))
        latest = max(_time(row['atualizacao']) for row, _ in history)
        at_latest = [(row, ctx) for row, ctx in history if _time(row['atualizacao']) == latest]
        chosen, ctx = at_latest[0]
        out = dict(scope=dict(chosen['scope']), status='inconclusive', reason=None,
                   history=list({(row['raw_sha256'],row['position_sha256']): row for row, _ in reversed(history)}.values()), selected=None, local_apurado=None, official_apurado=None, delta=None)
        if len({row['emissao'] for row, _ in history}) != 1 or len({row['registro'] for row, _ in history}) != 1:
            out['reason'] = 'SAME_KEY_INCOMPATIBLE_IDENTITY'
        elif any(len({row['position_sha256'] for row, _ in history if _time(row['atualizacao']) == stamp}) > 1
                 for stamp in {_time(row['atualizacao']) for row, _ in history}):
            out['reason'] = 'SAME_UPDATE_CONFLICT_OR_TIE'
        else:
            out['selected'] = chosen
            coverage = ctx.get('coverage', {})
            try:
                if chosen['scope']['documento'] not in (55, 91):
                    raise ValueError('document model outside comparison slice')
                if coverage.get('status') != 'complete' or coverage.get('continuity_proven') is not True:
                    raise ValueError('window coverage interrupted, expired or unproven')
                if not _time(coverage.get('start')) <= _time(chosen['atualizacao']) <= _time(coverage.get('end')):
                    raise ValueError('invalid window')
                if len({_dump(c.get('coverage', {})) for _, c in at_latest}) != 1:
                    raise ValueError('coverage observations disagree')
                matches = [c for c in local_candidates if _scope_key(c.get('scope', {})) == key]
                if len(matches) != 1:
                    raise ValueError('local snapshot missing or ambiguous')
                if any(e['status'] != 'valid' and all(e['context'].get(k) == chosen['scope'].get(k) for k in ('environment','query','ni')) for e in archives):
                    raise ValueError('unsupported/incomplete return exists in this scope')
                if matches[0].get('emissao') != chosen['emissao'] or matches[0].get('official_update') != chosen['atualizacao']:
                    raise ValueError('local document/update alignment unproven')
                local = _local_total(matches[0], chosen['scope'])
                official = chosen['monetary']['cbs.apurado']['value']
                out.update(status='equal' if local == official else 'different', local_apurado=local,
                           official_apurado=official, delta=_money(Decimal(local)-Decimal(official)))
            except (ValueError, TypeError, KeyError, InvalidOperation) as exc:
                out['reason'] = str(exc)
        comparisons.append(out)
    for archive in archives:
        archive['observations'].sort(key=_dump)
        archive['context'] = archive['observations'][0]
    return dict(kind='CBS_OFFLINE_COMPARISON_ONLY', archives=sorted(archives, key=_dump), comparisons=comparisons,
                issues=sorted(set(archive_issues+['NO_FULL_HISTORY_OR_ZERO_BALANCE_INFERENCE'])),
                unmatched_local=sorted([deepcopy(c) for c in local_candidates if _scope_key(c.get('scope', {})) not in buckets], key=_dump),
                complete_official_base=False, fiscal_calculation_created=False, accounting_created=False,
                final_balance_calculated=False, transmitted=False)
