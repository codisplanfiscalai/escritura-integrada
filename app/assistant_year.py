"""Annual native bookkeeping for one authorized establishment and fiscal year."""
import json
from collections import Counter

from . import assistant_inbox
from .core import DomainError, ensure_open
from .operational_settings import get_settings
from .permissions import decision
from .service_register import establishments
from .tax_ledger import ensure_unfinalized
from ._assistant_vendor.argws_assistant.contracts import fingerprint


def collect(core, conn, target, args, uid):
    inbox, sources = assistant_inbox.prepare(core, conn, target, args, uid)
    preview = inbox['summary']
    settings = get_settings(conn, target.company)
    can_review = (not settings['require_separate_document_review'] and
                  decision(conn, uid, target.company, 'fiscal.documents', 'edit')['allowed'])
    unit = establishments(conn, target.company)[target.branch]
    selected, revisions = [], []
    monthly = {row['period']: dict(row, already_booked=0, existing_eligible=0, existing_pending=0)
               for row in preview['monthly_summary']}
    reasons = Counter()
    for month in target.periods:
        block = ''
        try:
            ensure_open(conn, target.company, month, 'fiscal')
            ensure_unfinalized(conn, target.company, month)
        except DomainError as exc:
            block = exc.detail
        stats = monthly[month]
        for row in conn.execute('SELECT id,version,status,extra_json FROM documents '
                                'WHERE company_id=? AND period=? ORDER BY id', (target.company, month)):
            extra = json.loads(row['extra_json'])
            if extra.get('establishment_id') != unit:
                continue
            if row['status'] == 'booked':
                stats['already_booked'] += 1
                continue
            reason = block
            environment = extra.get('environment')
            if environment == '2':
                reason = 'Documento de ambiente de teste.'
            elif not reason and row['status'] != 'reviewed' and not (row['status'] == 'pending' and can_review):
                reason = 'Documento exige revisão pelo fluxo nativo.'
            revisions.append((row['id'], row['version'], reason))
            if reason:
                stats['existing_pending'] += 1
                reasons[(month, reason)] += 1
            else:
                stats['existing_eligible'] += 1
                selected.append((month, row['id'], row['version']))
    summary = dict(preview, monthly_summary=list(monthly.values()),
                   can_execute=bool(selected or sources),
                   warnings=[{'period': m, 'reason': r, 'count': n} for (m,r),n in reasons.items()])
    return ({'state': fingerprint([inbox['state'], revisions]), 'summary': summary},
            (inbox, sources), selected)


def execute(core, conn, target, args, uid, actor, approval):
    annual, inbox, existing = collect(core, conn, target, args, uid)
    result = assistant_inbox.execute(core, conn, target, args, uid, actor, approval, prepared=inbox)
    months = {row['period']: dict(row) for row in annual['summary']['monthly_summary']}
    for row in result['monthly_summary']:
        months[row['period']].update(documents_booked=row['documents_booked'],
                                    documents_duplicate=row['documents_duplicate'], pending_documents=row['pending_documents'])
    reasons = Counter()
    for month, ident, version in existing:
        # Native booking may discover service events or tax restrictions. Undo
        # everything for that document, including any combined review.
        conn.execute('SAVEPOINT assistant_year_document')
        try:
            current = core._document(conn, target.company, ident)
            if current['status'] != 'booked':
                core.book_document(target.company, ident, {'version': version, 'reason': approval['reason']}, actor)
                months[month]['documents_booked'] += 1
        except DomainError as exc:
            if exc.status in (401,403):
                raise
            conn.execute('ROLLBACK TO SAVEPOINT assistant_year_document')
            reasons[(month, exc.detail)] += 1
            months[month]['existing_pending'] += 1
        finally:
            conn.execute('RELEASE SAVEPOINT assistant_year_document')
    pending = sum(row['existing_pending'] + row['pending_documents'] for row in months.values())
    return {'monthly_summary': list(months.values()), 'documents_booked': sum(m['documents_booked'] for m in months.values()),
            'pending': pending, 'message': 'Exercício processado com pendências.' if pending else 'Exercício processado.',
            'warnings': result['warnings'] + annual['summary']['warnings'] + [{'period': m, 'reason': r, 'count': n} for (m,r),n in reasons.items()]}
