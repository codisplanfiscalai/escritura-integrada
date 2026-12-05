"""Operator over the existing reception inbox and canonical fiscal importer.

Previews parse local originals in memory. Only an approved execution creates a
native import and books eligible items. No network synchronization or fiscal send.
"""
import base64
from .core import DomainError, company_row, pack
from . import intake
from .importers import parse_file
from .import_scope import classify
from .service_register import establishments
from ._assistant_vendor.argws_assistant.contracts import fingerprint


def sources(conn, target, args):
    conditions = ['b.company_id=?', 'b.establishment=?', "(f.competence BETWEEN ? AND ? OR f.competence='')"]
    values = [target.company, target.branch, target.periods[0], target.periods[-1]]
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


def prepare(core, conn, target, args, uid):
    selected = sources(conn, target, args)
    items, executable, states = [], [], []
    for row in selected['items']:
        item = {k: row[k] for k in ('reference', 'origin', 'filename', 'layout', 'competence', 'doc')}
        try:
            if row['state'] != 'disponivel':
                raise DomainError(row['detail'] or 'Arquivo ainda indisponível na recepção.', 409)
            if row['layout'] not in intake.VERSIONS:
                raise DomainError('Este fluxo exige XML completo suportado pelo importador nativo.', 409)
            source, parsed = parse_source(core, conn, target, row, uid)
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
                       'reason': 'Já consta na escrituração.' if duplicate else info.get('reason') or ('' if eligible else 'Confira competência e ambiente.'),
                       'posting_date_proposed': bool(doc.get('posting_date_proposed'))})
                if eligible:
                    accepted.append(doc['_selection'])
            item.update(documents=documents, status='eligible' if accepted else 'duplicate' if all(d['status']=='duplicate' for d in documents) else 'pending')
            states.append([row, fingerprint(prepared), documents])
            if accepted:
                executable.append({'source': row, 'options': options | {'selected': accepted}})
        except DomainError as exc:
            item.update(status='pending', reason=exc.detail)
            states.append([row, exc.code, exc.detail])
        items.append(item)
    summary = {'target': target.public(), 'items': items, 'eligible': len(executable),
        'can_execute': bool(executable),
        'pending': sum(item['status'] == 'pending' for item in items),
        'duplicates': sum(item['status'] == 'duplicate' for item in items),
        'has_more': selected['has_more'], 'page': selected['page'],
        'date_confirmation': 'Ao aprovar, confirme as datas de escrituração propostas a partir dos XMLs. Revise recebimentos divergentes antes de aprovar.',
        'financial_effects': False, 'external_effects': False,
        'note': 'Somente os itens aptos desta seleção serão escriturados. Pendências e duplicados permanecem identificados.'}
    return {'state': fingerprint([target.public(), states, selected['has_more']]), 'summary': summary}, executable


def execute(core, conn, target, args, uid, actor, approval):
    plan, executable = prepare(core, conn, target, args, uid)
    results = []
    for item in executable:
        row, options = item['source'], item['options']
        batch = intake.preview(core, target.company, uid, actor, row['protocol'], [row['position']], row['competence'])
        native = core.fiscal_posting_preview(target.company, batch['id'], options)
        result = core.confirm_import(target.company, batch['id'], options | {
            'preview_hash': batch['preview_hash'], 'posting_hash': native['posting_hash'],
            'posting_mode': 'book', 'posting_reason': approval['reason']}, actor)
        results.append({'reference': row['reference'], 'period': row['competence'], 'result': result})
    return {'items': results, 'summary': plan['summary'], 'native': True,
            'financial_effects': False, 'external_effects': False}
