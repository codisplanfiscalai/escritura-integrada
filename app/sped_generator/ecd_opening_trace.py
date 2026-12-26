"""Read-only opening evidence for I155/I157 review, not certified ECD balances.

An opening is identified only by a native audit event or confirmed openings
import. The dates and all postings remain as stored, even on a later reversal.
The report separates prior recorded balance, opening, its compensations and
ordinary same-day postings. It never decides which historical balance to use.
"""
from collections import defaultdict
from itertools import groupby
import json

from .ecd_snapshot import amount

OPENING_LAYOUTS = ('openings-v1', 'openings-v2')


def _key(line):
    return line['account_id'], line['cost_center_id']


def _order(key):
    return key[0], key[1] is not None, key[1] or 0


def _net(line):
    return int(line['debit']['cents']) - int(line['credit']['cents'])


def opening_continuity(conn, cid, snapshot):
    journals = sorted(snapshot['opening_history']['journals'] + snapshot['journals'],
                      key=lambda j: (j['date'], j['id']))
    by_id = {j['id']: j for j in journals}
    sources = defaultdict(list)
    for journal in journals:
        for event in journal['audit_events']:
            if event['action'] == 'opening':
                sources[journal['id']].append({'kind': 'native_opening', 'audit_id': event['id']})
    issues = []
    for row in conn.execute("""SELECT id, layout, file_id, fingerprint, result_json FROM module_imports
        WHERE company_id=? AND module='accounting' AND layout IN (?,?)
        AND result_json IS NOT NULL ORDER BY id""", (cid, *OPENING_LAYOUTS)):
        try:
            result = json.loads(row['result_json'])
            if not isinstance(result, dict) or not isinstance(result.get('written'), list):
                raise ValueError
        except (ValueError, TypeError):
            issues.append({'code': 'OPENING_IMPORT_RESULT_UNREADABLE', 'import_id': row['id']})
            continue
        if result.get('movement_deleted'):
            # Do not revive a physically deleted batch or infer replacement IDs.
            issues.append({'code': 'OPENING_IMPORT_MOVEMENTS_DELETED', 'import_id': row['id']})
            continue
        for item in result['written']:
            if not isinstance(item, dict) or type(item.get('id')) is not int or not isinstance(item.get('selection'), str):
                issues.append({'code': 'OPENING_IMPORT_ROW_UNREADABLE', 'import_id': row['id']})
                continue
            if item['id'] not in by_id:
                continue
            sources[item['id']].append({'kind': 'confirmed_opening_import', 'import_id': row['id'],
                'layout': row['layout'], 'file_id': row['file_id'], 'fingerprint': row['fingerprint'],
                'selection': item['selection'], 'duplicate': item.get('duplicate') is True})

    opening_ids = set(sources)
    # Direct reversals are supported by the domain. Only count a posting as its
    # compensation if the persisted relationship is reciprocal and in scope.
    compensations = {}
    evidence = []
    for jid in sorted(opening_ids):
        j = by_id[jid]
        rid = j['reversed_by']
        reversal = by_id.get(rid)
        if rid is None:
            reversal_status = 'not_linked'
        elif reversal is None:
            reversal_status = 'linked_target_not_in_snapshot'
        elif reversal['reversal_of'] != jid or reversal['date'] < j['date'] or rid in opening_ids:
            reversal_status = 'inconsistent_link'
            issues.append({'code': 'OPENING_REVERSAL_LINK_INCONSISTENT', 'journal_id': jid})
        else:
            reversal_status = 'recorded_in_snapshot'
            compensations[rid] = jid
            original_totals, reversal_totals = defaultdict(int), defaultdict(int)
            for line in j['lines']:
                original_totals[_key(line)] += _net(line)
            for line in reversal['lines']:
                reversal_totals[_key(line)] += _net(line)
            if (set(original_totals) != set(reversal_totals) or
                    any(original_totals[k] != -reversal_totals[k] for k in original_totals)):
                issues.append({'code': 'OPENING_REVERSAL_AMOUNT_DIFFERS_BY_ACCOUNT_CENTER',
                               'journal_id': jid, 'reversal_journal_id': rid})
        evidence.append({'journal_id': jid, 'date': j['date'],
            'source_record_sha256': j['source_record_sha256'], 'sources': sources[jid],
            'reversal_journal_id': rid, 'reversal_status': reversal_status,
            'reversal_date_in_snapshot': reversal['date'] if reversal_status == 'recorded_in_snapshot' else None,
            'source_lines_balanced': j['reconciliation']['matches_stored_total']})

    # The snapshot includes all recorded history to end, including prior years.
    # Day buckets avoid inventing an intraday ordering from identifiers.
    rolling = {}
    anchors = []
    start, end = snapshot['scope']['start'], snapshot['scope']['end']
    before_scope = None
    for day, group in groupby(journals, key=lambda j: j['date']):
        if day >= start and before_scope is None:
            before_scope = dict(rolling)
        rows = list(group)
        daily = defaultdict(lambda: [0, 0, 0, [], [], []])
        for j in rows:
            kind = 0 if j['id'] in opening_ids else 1 if j['id'] in compensations else 2
            for line in j['lines']:
                key = _key(line)
                entry = daily[key]
                entry[kind] += _net(line)
                entry[kind+3].append(line['id'])
        anchor = any(j['id'] in opening_ids or j['id'] in compensations for j in rows)
        if anchor:
            detail = []
            for key in sorted(daily, key=_order):
                op, comp, ordinary, op_ids, comp_ids, ordinary_ids = daily[key]
                prior = rolling.get(key)
                detail.append({'account_id': key[0], 'cost_center_id': key[1],
                    'recorded_before_day': amount(prior) if prior is not None else None,
                    'opening_signed_movement': amount(op) if op_ids else None,
                    'opening_reversal_signed_movement': amount(comp) if comp_ids else None,
                    'other_signed_movement': amount(ordinary) if ordinary_ids else None,
                    'recorded_after_day': amount((prior or 0)+op+comp+ordinary),
                    'opening_line_ids': op_ids, 'opening_reversal_line_ids': comp_ids,
                    'other_line_ids': ordinary_ids,
                    'prior_nonzero_and_opening_same_account_center': prior not in (None, 0) and bool(op_ids),
                    'ecd_i155_opening': None, 'ecd_i157_previous_account': None})
            anchors.append({'date': day, 'in_requested_range': start <= day <= end,
                'opening_journal_ids': [j['id'] for j in rows if j['id'] in opening_ids],
                'opening_reversal_journal_ids': [j['id'] for j in rows if j['id'] in compensations],
                'rows': detail})
        for key, (op, comp, ordinary, *_ids) in daily.items():
            rolling[key] = rolling.get(key, 0)+op+comp+ordinary
    if before_scope is None:
        before_scope = dict(rolling)
    def balances(values):
        return [{'account_id': key[0], 'cost_center_id': key[1], 'recorded_balance': amount(values[key])}
                for key in sorted(values, key=_order)]
    return {'version': 1, 'basis': 'recorded_journals_and_confirmed_opening_sources_only',
            'start': start, 'end': end, 'opening_sources': evidence, 'opening_days': anchors,
            'recorded_before_scope': balances(before_scope), 'recorded_at_end': balances(rolling),
            'issues': issues, 'no_rows_does_not_attest_zero': True, 'attested_opening_balances': None,
            'previous_book_account_mapping': None, 'complete_ecd': False, 'writes_data': False,
            'note': 'Sobreposição indica revisão, não duplicidade comprovada. Ausência de partidas é desconhecida; não converte abertura em I155 nem inventa transferência I157.'}
