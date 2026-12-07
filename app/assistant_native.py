"""Explicit native capabilities beyond the fiscal import workflow.

No route, table, method, SQL or URL is accepted from the model. The integration
projections and commands below are reviewed native application services.
"""
from .core import COMPANY_FIELDS, REGIMES, ensure_open, select_one, money
from .integration_resources import RESOURCES, page
from ._assistant_vendor.argws_assistant.contracts import Fault, fingerprint


def obj(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


TEXT = {'type': 'string', 'maxLength': 1000}
ID = {'type': 'integer', 'minimum': 1}
MONEY = {'type': 'string', 'pattern': r'^-?[0-9]+(\.[0-9]{1,2})?$'}
DATE = {'type': 'string', 'format': 'date'}
NAMES = {
    'cost-centers': 'centros de custo', 'company': 'cadastro da empresa', 'accounts': 'plano de contas',
    'journals': 'lançamentos contábeis', 'journal-lines': 'partidas contábeis', 'documents': 'documentos fiscais',
    'titles': 'títulos financeiros', 'settlements': 'baixas financeiras', 'bank-transactions': 'extratos bancários',
    'reconciliations': 'conciliações', 'bank-allocations': 'rateios bancários', 'renegotiations': 'renegociações',
    'catalogs': 'catálogos fiscais', 'rules': 'regras tributárias', 'fiscal-imports': 'importações fiscais',
    'assessments': 'apurações', 'tax-adjustments': 'ajustes de apuração', 'tax-ledgers': 'fechamentos de apuração',
    'auditor-jobs': 'trabalhos do Auditor', 'auditor-catalogs': 'catálogos do Auditor', 'audit': 'trilha de auditoria',
    'participants': 'terceiros clientes e fornecedores', 'products': 'produtos', 'services': 'serviços',
    'establishments': 'estabelecimentos', 'histories': 'históricos contábeis', 'accounting-models': 'modelos contábeis',
    'accounting-imports': 'importações contábeis', 'financial-imports': 'importações financeiras',
}
for module, label in (('fiscal','fiscal'),('accounting','contábil'),('financial','financeiro'),('social','social')):
    NAMES[module+'-periods'] = 'competências do módulo '+label
    NAMES[module+'-exercises'] = 'exercícios do módulo '+label

# Documents use the richer, branch-filtered operator binding already present.
READS = {f'native.{name}.read': name for name in RESOURCES if name != 'documents'}
PERIODS = {f'{module}.periods.{verb}': (module, verb == 'close')
           for module in ('fiscal','accounting','financial','social') for verb in ('close','reopen')}
CREATE_COMPANY = 'system.companies.create'
CERTIFICATE = 'system.companies.certificate'
COMMANDS = {CREATE_COMPANY, CERTIFICATE, 'accounting.cost_centers.create', 'accounting.cost_centers.correct',
            'accounting.journals.create', 'accounting.journals.reverse',
            'financial.titles.create', 'financial.titles.settle', *PERIODS}


def operations(factory):
    result = []
    company_fields = {key: {'type': 'string', 'maxLength': 500} for key in COMPANY_FIELDS if key != 'profile_json'}
    company_fields['regime'] = {'type': 'string', 'enum': sorted(REGIMES)}
    company_fields['create_default_accounts'] = {'type': 'boolean'}
    result.append(factory(CREATE_COMPANY, 'Cadastrar nova empresa com código, razão social, CNPJ e regime. Após o cadastro, o cartão permite incluir o certificado digital A1',
        ('system.companies:create',), obj(company_fields, ('code','name','tax_id','regime')),
        write=True, effects=('native_company_create',), risk='high', module='system'))
    result.append(factory(CERTIFICATE, 'Abrir o formulário protegido para incluir ou substituir certificado digital A1 PFX/P12 e senha da empresa',
        ('system.companies:read','system.companies:edit'), obj({}), module='system', source='app/reception_vault.py'))
    for ident, name in READS.items():
        spec = RESOURCES[name]
        inputs = obj({'after': {'type': ['integer', 'string']}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                      'id': {'type': ['integer', 'string']}})
        result.append(factory(ident, 'Consultar '+NAMES[name]+' pelo serviço nativo', (spec.routine+':read',), inputs,
            source='app/integration_resources.py', module=spec.routine.split('.')[0]))
    center = {'code': TEXT, 'name': TEXT, 'active': {'type': 'boolean'}}
    result.extend([
        factory('accounting.cost_centers.create', 'Criar centro de custo', ('accounting.cost_centers:create',), obj(center, ('code','name')),
            write=True, effects=('native_cost_center_create',), risk='medium', module='accounting'),
        factory('accounting.cost_centers.correct', 'Corrigir centro de custo existente', ('accounting.cost_centers:edit',),
            obj({'id': ID, 'version': ID, 'changes': obj(center)}, ('id','version','changes')),
            write=True, effects=('native_cost_center_update',), risk='medium', module='accounting'),
        factory('financial.titles.create', 'Criar título a pagar ou receber, sem baixa nem comunicação externa', ('financial.titles:create',),
            obj({'kind': {'type': 'string', 'enum': ['payable','receivable']}, 'description': TEXT, 'partner_name': TEXT,
                'document': TEXT, 'issue_date': DATE, 'due_date': DATE, 'amount': MONEY, 'participant_id': ID, 'document_id': ID},
                ('kind','description','issue_date','due_date','amount')), write=True, effects=('native_title_create',), risk='high', module='financial'),
        factory('financial.titles.settle', 'Registrar baixa nativa de título, sem pagamento bancário nem comunicação externa',
            ('financial.titles:read','financial.settlements:settle'),
            obj({'id': ID, 'version': ID, 'date': DATE, 'amount': MONEY, 'interest': MONEY, 'fine': MONEY, 'discount': MONEY},
                ('id','version','date','amount')), write=True, effects=('native_title_settlement',), risk='high', module='financial', source='app/finance.py'),
        factory('accounting.journals.create', 'Criar lançamento contábil com partidas conferidas', ('accounting.journals:create',),
            obj({'date': DATE, 'document': TEXT, 'history': TEXT, 'lines': {'type':'array','minItems':2,'maxItems':500,
                 'items': obj({'account_id': ID, 'debit': MONEY, 'credit': MONEY, 'cost_center_id': {'type':['integer','null']},
                               'participant_id': {'type':['integer','null']}}, ('account_id','debit','credit'))}},
                ('date','document','history','lines')), write=True, effects=('native_journal_post',), risk='high', module='accounting'),
        factory('accounting.journals.reverse', 'Estornar lançamento contábil pelo rito nativo', ('accounting.journals:reverse',),
            obj({'id': ID, 'date': DATE}, ('id','date')), write=True, effects=('native_journal_reversal',), risk='high', module='accounting'),
    ])
    for ident, (module, closed) in PERIODS.items():
        verb = 'close' if closed else 'reopen'
        result.append(factory(ident, ('Fechar' if closed else 'Reabrir')+' competências do módulo '+module,
            (module+'.periods:'+verb,), obj({}), write=True, effects=('native_period_'+verb,), risk='high', module=module,
            source='app/periods.py'))
    return tuple(result)


def select_periods(operation, target, args, context):
    if operation.id in READS and not RESOURCES[READS[operation.id]].period:
        return target.periods[:1]
    if operation.id in PERIODS:
        if context.business['period'].endswith('-free') and not any(k in args.get('scope', {}) for k in ('period','start','year')):
            raise Fault('period_required', 'Informe a competência ou intervalo que deseja fechar/reabrir.', 422)
        return target.periods
    if operation.id in COMMANDS:
        day = args.get('date') or args.get('issue_date')
        if day:
            month = day[:7]
            if args.get('scope') and any(k in args['scope'] for k in ('period','start','year')) and month not in target.periods:
                raise Fault('date_outside_scope', 'A data da operação diverge do período solicitado.', 422)
            return (month,)
        return target.periods[:1]
    return None


def preview(core, conn, context, operation, args):
    cid, month = int(context.business['company']), context.business['period']
    if operation.id == CERTIFICATE:
        return {'state': fingerprint([cid, operation.id]), 'summary': {'note': 'Selecione o certificado e informe a senha no formulário protegido.'}}
    if operation.id == CREATE_COMPANY:
        values = core._company_values(args)
        if conn.execute('SELECT 1 FROM companies WHERE lower(code)=lower(?) OR tax_id=?', (values['code'], values['tax_id'])).fetchone():
            raise Fault('company_exists', 'Já existe empresa com este código ou CNPJ.', 409)
        public = {k: v for k, v in values.items() if v and k != 'profile_json'}
        public['create_default_accounts'] = args.get('create_default_accounts', False)
        return {'state': fingerprint(public), 'summary': {'after': public}}
    before = None
    if operation.id == 'accounting.cost_centers.correct':
        before = select_one(conn, 'cost_centers', cid, args['id'])
    elif operation.id == 'financial.titles.settle':
        before = core._title(conn, cid, args['id'])
    elif operation.id == 'accounting.journals.reverse':
        before = core._journal(conn, cid, args['id'])
    elif operation.id in PERIODS:
        before = core.periods(cid, month)[operation.module]
    if before and 'version' in args and before['version'] != args['version']:
        raise Fault('native_conflict', 'O registro foi alterado. Consulte a versão atual antes de propor a correção.')
    if operation.mode == 'write' and operation.id not in PERIODS and not operation.id.startswith('accounting.cost_centers.'):
        ensure_open(conn, cid, month, operation.module)
    if operation.id == 'accounting.journals.create':
        core._normalize_lines(conn, cid, args['lines'])
    if operation.id in {'financial.titles.create', 'financial.titles.settle'}:
        amount = money(args['amount'], positive=True)
        if before and (amount > before['balance_cents'] or before['cancelled']):
            raise Fault('native_conflict', 'Confira o saldo disponível e a situação do título.', 422)
        if before and args['date'] < before['issue_date']:
            raise Fault('invalid_date', 'A baixa não pode anteceder a emissão.', 422)
        if operation.id.endswith('.create') and args['due_date'] < args['issue_date']:
            raise Fault('invalid_date', 'O vencimento não pode anteceder a emissão.', 422)
    inventory = None
    if operation.id in PERIODS:
        if operation.module == 'fiscal':
            inventory = [(d['id'], d['version'], d['status']) for d in core.documents(cid, month)]
        elif operation.module == 'accounting':
            inventory = core.journals(cid, month)
        elif operation.module == 'financial':
            inventory = [(d['id'], d['version']) for d in core.titles(cid) if d['issue_date'][:7] == month]
    data = {k: v for k, v in args.items() if k != 'scope'}
    after = (before | data['changes']) if 'changes' in data and before else data
    return {'state': fingerprint([before, data, context.business, inventory]), 'summary': {
        'context': context.business, 'before': before, 'after': after, 'effects': operation.effects,
        'external_effects': False}}


def execute(core, conn, context, operation, args, actor, approval, execution_id):
    cid, month = int(context.business['company']), context.business['period']
    ident = operation.id
    if ident == CREATE_COMPANY:
        company = core.create_company(args, actor)
        return {'company_id': company['id'], 'company_name': company['name'], 'tax_id': company['tax_id'],
                'message': 'Empresa cadastrada.'}
    if ident == CERTIFICATE:
        from .reception_vault import CompanyA1Vault
        from .core import company_row
        company = company_row(conn, cid)
        credential = CompanyA1Vault(core.db).status(cid, int(context.principal))
        return {'company_id': cid, 'company_name': company['name'], 'tax_id': company['tax_id'],
                'message': 'Já existe A1 cadastrado.' if credential['configured'] else 'Empresa sem A1 cadastrado.',
                'note': 'Use o botão para enviar o arquivo e a senha diretamente ao cofre.'}
    if ident in READS:
        name = READS[ident]; spec = RESOURCES[name]
        result = page(conn, cid, name, args.get('after'), args.get('limit', 100), month if spec.period else None, args.get('id'))
        result['scope_note'] = 'Projeção nativa da empresa, com as mesmas permissões do módulo.'
        return result
    payload = {k: v for k, v in args.items() if k not in {'scope','id'}}
    payload.update(reason=approval['reason'], idempotency_key=execution_id+':'+month)
    if ident == 'accounting.cost_centers.create':
        return {'record': core.save_cost_center(cid, payload, actor)}
    if ident == 'accounting.cost_centers.correct':
        return {'record': core.save_cost_center(cid, args['changes'] | {'version': args['version']}, actor, args['id'])}
    if ident == 'financial.titles.create':
        return {'title': core.create_title(cid, payload, actor)}
    if ident == 'financial.titles.settle':
        return core.settle_title(cid, args['id'], payload, actor)
    if ident == 'accounting.journals.create':
        return {'journal': core.create_journal(cid, payload, actor)}
    if ident == 'accounting.journals.reverse':
        return {'journal': core.reverse_journal(cid, args['id'], payload, actor)}
    if ident in PERIODS:
        module, closed = PERIODS[ident]
        return core.set_period(cid, payload | {'period': month, 'module': module}, actor, closed)
    raise Fault('operation_unavailable', 'Operação nativa não implementada.', 404)
