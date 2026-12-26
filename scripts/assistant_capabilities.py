"""Generate a reviewable matrix from explicit tools; route existence is not coverage."""
import hashlib
import json
from pathlib import Path

from app.assistant_operator import OPS
from app.assistant_native import READS, COMMANDS

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = 'tests/test_assistant_workflows.py'
OPERATOR = 'tests/test_assistant_operator.py'


def generate():
    rows = []
    for op in OPS:
        if op.id in READS:
            evidence = WORKFLOW + '::WorkflowTests::test_every_registered_native_projection_executes_in_real_database'
            state = 'parcial'
            reason = 'Consulta real da projeção autorizada; a fixture pode não conter registros deste recurso. Não comprova todas as regras nem operações do módulo.'
        elif op.id in {'system.companies.create','system.companies.certificate'}:
            evidence = WORKFLOW + '::WorkflowTests::test_company_create_and_protected_certificate_form'
            state = 'comprovado'
            reason = 'Cadastro nativo e envio direto ao cofre de um A1 sintético na empresa recém-cadastrada.'
        elif op.id == 'fiscal.year.book':
            evidence = WORKFLOW + '::WorkflowTests::test_annual_bookkeeping_continues_past_first_hundred_and_keeps_pending'
            state = 'comprovado'
            reason = 'Escrituração por exercício com 101 XMLs, documentos existentes, revisão pendente e repetição.'
        elif op.id in COMMANDS:
            evidence = WORKFLOW + '::WorkflowTests::test_native_accounting_finance_and_period_operations_preserve_manual_services'
            state = 'comprovado'
            reason = 'Criação/correção, estorno, baixa ou fechamento/reabertura nativos, conforme o comando, em base descartável. Sem efeito externo.'
        elif op.id.startswith('fiscal.inbox.') or op.id == 'fiscal.books.generate':
            evidence = WORKFLOW + '::WorkflowTests::test_synchronized_xmls_prepare_book_correct_and_deliver_native_monthly_books'
            state = 'comprovado'
            reason = 'Dois XMLs NF-e fictícios de competências diferentes, escrituração nativa, duplicidade, correção e livros de entradas. Outras categorias exigem ensaio próprio.'
        elif op.id in {'fiscal.documents.list', 'fiscal.documents.book'}:
            evidence = WORKFLOW + '::WorkflowTests::test_suggested_month_free_year_and_explicit_range_do_not_use_session_month'
            state = 'parcial'
            reason = 'Contrato e serviços nativos preservados. A gravação foi ensaiada por importação aprovada; a chamada isolada deste comando requer cenário próprio.' if op.mode == 'write' else 'Filtros e intervalo executados; cenário específico com todos os estados documentais ainda pendente.'
        elif op.id.startswith('fiscal.'):
            evidence = OPERATOR + '::OperatorTests::test_new_chat_xml_native_post_correction_and_official_book'
            state = 'comprovado'
            reason = 'Recorte NF-e fictícia anexada, revisão e escrituração pelo importador oficial; não afirma cobertura de todas as categorias fiscais.'
        else:
            evidence = OPERATOR + '::OperatorTests::test_authorized_modules_are_available_without_switching_navigation'
            state = 'parcial'
            reason = 'Consulta autorizada e paginada; não comprova todas as regras de negócio do módulo.'
        row = {'application': 'escriture', 'operation': op.id, 'module': op.module, 'title': op.title,
               'native_source': op.source['path'], 'permissions': list(op.permissions), 'risk': op.risk,
               'query': op.mode == 'read', 'preview': True, 'execution': True,
               'confirmation': op.approval, 'reversal': op.reversal, 'state': state, 'reason': reason,
               'evidence': evidence, 'test_sha256': hashlib.sha256((ROOT/evidence.split('::')[0]).read_bytes()).hexdigest()}
        rows.append(row)
    target = ROOT/'docs/assistant/capabilities.json'
    target.write_text(json.dumps({'schema': 1, 'operations': rows}, ensure_ascii=False, indent=2)+'\n')
    md = ['# Capacidades do assistente nesta revisão', '',
          'Matriz gerada por `PYTHONPATH=. python scripts/assistant_capabilities.py`. Cada linha é uma ferramenta explícita; não um módulo inteiro concluído.', '',
          'O [inventário nativo](native-inventory.md) registra o restante do produto. As rotas sem ferramenta continuam faltantes. As evidências abaixo executam serviços reais com dados sintéticos. SQLite foi validado localmente; PostgreSQL, pacote OCI e artefatos da interface são exigidos pelo CI do commit entregue.', '',
          '| Aplicação | Módulo | Operação nativa | Permissão / risco | Consulta / prévia / execução | Confirmação / reversão | Teste / evidência | Estado / justificativa |',
          '|---|---|---|---|---|---|---|---|']
    for row in rows:
        md.append('| '+' | '.join([row['application'], row['module'], '`'+row['operation']+'` · '+row['title'],
            ', '.join(row['permissions'])+' / '+row['risk'], ('sim' if row['query'] else 'não')+' / sim / sim',
            row['confirmation']+' / '+row['reversal'], '`'+row['evidence']+'`', row['state']+' — '+row['reason']])+' |')
    target.with_suffix('.md').write_text('\n'.join(md)+'\n')
    print(f'{len(rows)} ferramentas explícitas documentadas; cobertura geral permanece parcial.')


if __name__ == '__main__':
    generate()
