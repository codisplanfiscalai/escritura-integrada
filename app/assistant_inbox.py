"""Operator over the existing reception inbox and canonical fiscal importer.

Previews parse local originals in memory. Only an approved execution creates a
native import and books eligible items. No network synchronization or fiscal send.
"""
import base64
from collections import Counter
from dataclasses import replace
from .core import DomainError, company_row, pack
from . import intake
from .importers import parse_file
from .import_scope import classify
from .service_register import establishments
from ._assistant_vendor.argws_assistant.contracts import fingerprint


def sources(conn, target, args, *, branches=None):
    allowed = branches if branches is not None else (target.branch,)
    marks = ','.join('?' for _ in allowed)
    conditions = ['b.company_id=?', f'b.establishment IN ({marks})', "(f.competence BETWEEN ? AND ? OR f.competence='')"]
    values = [target.company, *allowed, target.periods[0], target.periods[-1]]
    if args.get('origin', 'all') != 'all':
        conditions.append('b.origin=?'); values.append(args['origin'])
    if args.get('query'):
        conditions.append('(f.doc LIKE ? OR f.filename LIKE ?)')
        values.extend(['%'+args['query']+'%'] * 2)
    conditions.append("b.env IN (?, ?)")
    values.extend([intake.BETA, 'documental'] if target.environment == 'production' else [intake.PILOT, intake.PILOT])
    page, size = args.get('page', 1), args.get('page_size', 100)
    rows = [dict(row) for row in conn.execute('''SELECT b.protocol,b.origin,b.env,b.establishment,
        f.position,f.filename,f.sha,f.layout,f.state,f.detail,f.competence,f.doc
        FROM intake_batches b JOIN intake_files f ON f.protocol=b.protocol WHERE '''+
        ' AND '.join(conditions)+' ORDER BY f.competence,b.protocol,f.position LIMIT ? OFFSET ?',
        (*values, size+1, (page-1)*size))]
    excluded = set(args.get('exclude', []))
    items = []
    for row in rows[:size]:
        row['reference'] = row['protocol']+':'+str(row['position'])
        if row['reference'] not in excluded:
            items.append(row)
    return {'items': items, 'has_more': len(rows) > size, 'page': page, 'page_size': size,
            'target': target.public(), 'native': True,
            'note': 'Competência obtida dos documentos recebidos. Datas propostas serão mostradas para confirmação.'}


def parse_source(core, conn, target, row, uid):
    source = intake.preview_source(core, target.company, uid, row['protocol'], [row['position']], row['competence'])
    payload, options = source['payload'], source['intake_options']
    raw = base64.b64decode(payload['content_base64'])
    # Match the native import's parser configuration, including branch provenance.
    unit = establishments(conn, target.company)[target.branch]
    company = company_row(conn, target.company)
    parsed = parse_file(payload['filename'], raw, company | {'tax_id': target.branch,
        'import_options': options, 'service_targets': {target.branch: unit}})
    for key in ('documents', 'transactions', 'issues', 'sources'):
        parsed.setdefault(key, [])
    for doc in parsed['documents']:
        doc['establishment_id'] = unit
    classify(conn, target.company, parsed, row['competence'][:4])
    parsed['can_confirm'] = not any(i.get('severity') == 'error' for i in parsed['issues'])
    return source, parsed


def prepare(core, conn, target, args, uid, *, branches=None):
    # Explicit single-page selections remain available. A complete period request
    # is scanned inside the same native read snapshot, irrespective of page size.
    paged = 'page' in args and 'year' not in args.get('scope', {})
    page = args.get('page', 1) if paged else 1
    def selected_rows():
        nonlocal has_more
        current = page
        while True:
            selection = sources(conn, target, args | {'page': current}, branches=branches)
            yield from selection['items']
            has_more = selection['has_more']
            if paged or not has_more:
                break
            current += 1

    has_more = False
    items, executable, states = [], [], []
    counts, reasons = Counter(), Counter()
    monthly = {period: Counter() for period in target.periods}
    detail_size = 0
    for row in selected_rows():
        item = {k: row[k] for k in ('reference', 'origin', 'filename', 'layout', 'competence', 'doc')}
        if branches is not None:
            item['branch'] = row['establishment']
        try:
            if row['state'] != 'disponivel':
                raise DomainError(row['detail'] or 'Arquivo ainda indisponível na recepção.', 409)
            if row['layout'] not in intake.VERSIONS:
                raise DomainError('Este fluxo exige XML completo suportado pelo importador nativo.', 409)
            _, parsed = parse_source(core, conn, replace(target, branch=row['establishment']), row, uid)
            if not parsed['can_confirm'] or not parsed['documents']:
                raise DomainError('O parser nativo identificou pendências: '+ '; '.join(
                    issue.get('message', '') for issue in parsed['issues'])[:800], 409)
            # Proposed dates are explicit in the preview. This value reaches the
            # native write only after the user approves this exact preview.
            overrides = {d['_selection']: {'posting_date_confirmed': True} for d in parsed['documents']}
            options = {k: args[k] for k in ('cfop_mappings', 'purchase_destination', 'total_review') if k in args}
            options['document_overrides'] = overrides
            prepared = core._prepare_fiscal_import(conn, target.company,
                {'parsed_json': pack(parsed), 'period': row['competence'], 'preview_hash': fingerprint(parsed)}, options)
            index = core._fiscal_import_index(conn, target.company, prepared['documents'])
            documents, accepted = [], []
            for doc in prepared['documents']:
                duplicate = core._existing_fiscal_import(conn, target.company, doc, index)
                info = doc.get('import_posting', {})
                service = doc.get('model') == 'NFSE'
                env = target.nfse_environment if service else target.environment
                eligible = bool(info.get('eligible') and doc['posting_date'][:7] in target.periods
                                and doc.get('environment') == '1' and env == 'production' and not duplicate)
                state = 'duplicate' if duplicate else 'eligible' if eligible else 'pending'
                documents.append({k: doc.get(k) for k in ('model', 'number', 'issue_date', 'posting_date', 'direction', 'cfop', 'total')}
                    | {'status': state, 'native_id': duplicate['id'] if duplicate else None,
                       'reason': ('Já escriturado.' if duplicate.get('status') == 'booked' else 'Já importado. Confira a situação do documento no livro fiscal.') if duplicate else info.get('reason') or ('' if eligible else 'Confira competência e ambiente.'),
                       'posting_date_proposed': bool(doc.get('posting_date_proposed'))})
                if eligible:
                    accepted.append(doc['_selection'])
            item.update(documents=documents, status='eligible' if accepted else 'duplicate' if all(d['status']=='duplicate' for d in documents) else 'pending')
            states.append(fingerprint([row, fingerprint(prepared), documents]))
            if accepted:
                executable.append({'source': row, 'options': options | {'selected': accepted}})
        except DomainError as exc:
            item.update(status='pending', reason=exc.detail)
            states.append(fingerprint([row, exc.code, exc.detail]))
        counts[item['status']] += 1
        bucket = monthly.setdefault(row['competence'] or 'Sem competência', Counter())
        bucket['sources_count'] += 1
        for doc in item.get('documents') or [item]:
            bucket[doc['status']] += 1
            if doc['status'] == 'pending' and doc.get('reason'):
                reasons[(row['competence'] or 'Sem competência', doc['reason'])] += 1
        # The SDK persists approval and receipt together with a 1 MB limit.
        # Bind all originals to the approval hash even when detail is abbreviated.
        item_size = len(pack(item).encode())
        if detail_size + item_size <= 65000:
            items.append(item)
            detail_size += item_size
    monthly_summary = [{'period': month, 'sources_count': stats['sources_count'],
                        'eligible_documents': stats['eligible'], 'pending_documents': stats['pending'],
                        'duplicate_documents': stats['duplicate']} for month, stats in monthly.items()]
    summary = {'target': target.public(), 'items': items, 'eligible': len(executable),
        'can_execute': bool(executable),
        'pending': counts['pending'], 'duplicates': counts['duplicate'],
        'monthly_summary': monthly_summary, 'sources_count': sum(counts.values()),
        'has_more': has_more, 'page': page,
        'date_confirmation': 'Ao aprovar, confirme as datas de escrituração propostas a partir dos XMLs. Revise recebimentos divergentes antes de aprovar.',
        'financial_effects': False, 'external_effects': False,
        'note': 'Somente os itens aptos desta seleção serão escriturados. Pendências e duplicados permanecem identificados.'}
    summary['warnings'] = [{'period': m, 'reason': r, 'count': n} for (m,r),n in reasons.items()]
    if branches is not None and len(branches) > 1:
        summary['target'].pop('branch')
        summary['target']['estabelecimentos'] = list(branches)
    if len(items) < sum(counts.values()):
        summary['note'] += f" Detalhes exibidos para {len(items)} de {sum(counts.values())} arquivos. Os totais e a seleção para aprovação abrangem todos os arquivos encontrados."
    return {'state': fingerprint([target.public(), states, has_more]), 'summary': summary}, executable


def execute(core, conn, target, args, uid, actor, approval, prepared=None):
    plan, executable = prepared or prepare(core, conn, target, args, uid)
    results = []
    failures = Counter()
    detail_size = 0
    monthly = {row['period']: dict(row, documents_booked=0, documents_duplicate=0)
               for row in plan['summary']['monthly_summary']}
    for item in executable:
        row, options = item['source'], item['options']
        if prepared is not None:
            conn.execute('SAVEPOINT assistant_year_source')
        try:
            batch = intake.preview(core, target.company, uid, actor, row['protocol'], [row['position']], row['competence'])
            native = core.fiscal_posting_preview(target.company, batch['id'], options)
            result = core.confirm_import(target.company, batch['id'], options | {
                'preview_hash': batch['preview_hash'], 'posting_hash': native['posting_hash'],
                'posting_mode': 'book', 'posting_reason': approval['reason']}, actor)
        except DomainError as exc:
            if prepared is None or exc.status in (401, 403):
                raise
            conn.execute('ROLLBACK TO SAVEPOINT assistant_year_source')
            monthly[row['competence']]['pending_documents'] += len(options['selected'])
            failures[(row['competence'], exc.detail)] += 1
            continue
        finally:
            if prepared is not None:
                conn.execute('RELEASE SAVEPOINT assistant_year_source')
        stats = monthly[row['competence']]
        for key in ('documents_booked','documents_duplicate'):
            stats[key] += result[key]
        item = {'reference': row['reference'], 'period': row['competence'], 'result': result}
        size = len(pack(item).encode())
        if detail_size + size <= 65000:
            results.append(item)
            detail_size += size
    return {'items': results, 'monthly_summary': list(monthly.values()),
            'warnings': [{'period': m, 'reason': r, 'count': n} for (m,r),n in failures.items()],
            'documents_booked': sum(row['documents_booked'] for row in monthly.values()), 'summary': plan['summary'], 'native': True,
            'financial_effects': False, 'external_effects': False}
