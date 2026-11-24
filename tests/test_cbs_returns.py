"""Entirely synthetic offline CBS document comparison, no remote service."""
import copy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from app.cbs_returns import normalize_return, compare_returns, SCHEMAS

STAMP='2026-11-21T12:00:00Z'
KEY='35261112345678000195550010000000011000000011'


def context(query='debito',**changes):
    return dict(environment='synthetic',query=query,version='1.3',schema_version='1.0.0',ni='12345678',
        ticket='SYNTHETIC-TICKET',observed_at='2026-11-22T12:00:00Z',
        coverage=dict(status='complete',start='2026-11-15T00:00:00Z',end='2026-11-22T12:00:00Z',continuity_proven=True))|changes


def payload(query='debito',**changes):
    cbs={'apurado':30,'saldoDevedor':4} if query=='debito' else {'apurado':30,'apropriacao':{'aApropriar':10,'apropriado':20,
        'utilizacao':{'utilizado':12,'naoUtilizado':{'saldoCredor':8}}}}
    row=dict(origem=0,documento=55,chave=KEY,emissao='2026-11-01T12:00:00Z',registro='2026-11-02T12:00:00Z',atualizacao=STAMP,cbs=cbs)|changes
    return dict(tiqueteSolicitacao='SYNTHETIC-TICKET',ni='12345678',niConsumidor='98765432000190',geradoEm='2026-11-22T00:00:00Z',
                apuracao=[{'pa':'11/2026','debitos' if query=='debito' else 'creditos':[row]}])


def envelope(query='debito',data=None,ctx=None):
    return normalize_return(json.dumps(data if data is not None else payload(query)).encode(),ctx or context(query))


def local(env,amounts=('10.00','20.00')):
    row=env['positions'][0]
    return dict(scope=copy.deepcopy(row['scope']),field='cbs.apurado',basis='local_rule_results',snapshot_fingerprint='synthetic-fingerprint',
                document_version=3,emissao=row['emissao'],official_update=row['atualizacao'],expected_item_ids=['1','2'],
                items=[dict(id=str(i+1),apurado=value,source=f'synthetic/item/{i+1}',rule_version='synthetic-rule-v1') for i,value in enumerate(amounts)])


class CbsReturnTests(unittest.TestCase):
    def test_schema_digest_draft_and_independent_reference_validator(self):
        from jsonschema import Draft202012Validator,FormatChecker
        for query in SCHEMAS:
            raw=(Path('app/cbs_reference')/(query+'-retorno.schema.json')).read_bytes()
            self.assertEqual(SCHEMAS[query],hashlib.sha256(raw).hexdigest())
            schema=json.loads(raw,parse_float=Decimal)
            self.assertEqual('https://json-schema.org/draft/2020-12/schema',schema['$schema'])
            Draft202012Validator.check_schema(schema)
            validator=Draft202012Validator(schema,format_checker=FormatChecker())
            self.assertEqual([],list(validator.iter_errors(payload(query))))
            bad=payload(query);bad['ni']='invalid'
            self.assertTrue(list(validator.iter_errors(bad)))
            self.assertEqual('invalid',envelope(query,bad)['status'])

    def test_raw_identity_consumers_and_no_mutation(self):
        data=payload();before=copy.deepcopy(data);raw=json.dumps(data).encode();ctx=context();before_ctx=copy.deepcopy(ctx)
        e=normalize_return(raw,ctx)
        self.assertEqual('valid',e['status'],e['issues']);self.assertEqual(raw,e['raw_bytes'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),e['raw_sha256'])
        self.assertEqual('12345678',e['ni']);self.assertEqual('98765432000190',e['niConsumidor'])
        self.assertEqual(before,data);self.assertEqual(before_ctx,ctx)
        self.assertEqual('invalid',normalize_return(raw,context(ni='98765432'))['status'])
        self.assertEqual('invalid',normalize_return(raw,context(ticket='WRONG'))['status'])

    def test_document_model_and_nfse_long_key_preserved_without_guessing_item(self):
        e=envelope(data=payload(documento=91,chave='NFSE-SYNTHETIC-'+'A'*65))
        self.assertEqual('valid',e['status'],e['issues']);self.assertEqual(91,e['positions'][0]['scope']['documento'])
        r=compare_returns([e],[local(e)])['comparisons'][0]
        self.assertEqual('equal',r['status']);self.assertNotIn('item',e['positions'][0])
        self.assertEqual('invalid',envelope(data=payload(chave='X'*101))['status'])

    def test_compare_apurado_only_equal_and_different_never_saldo(self):
        e=envelope();candidate=local(e);before=copy.deepcopy(candidate)
        r=compare_returns([e],[candidate]);row=r['comparisons'][0]
        self.assertEqual('equal',row['status']);self.assertEqual('30.00',row['official_apurado'])
        self.assertEqual('4.00',row['selected']['monetary']['cbs.saldoDevedor']['value'])
        candidate['items'][0]['apurado']='11.00'
        row=compare_returns([e],[candidate])['comparisons'][0]
        self.assertEqual('different',row['status']);self.assertEqual('1.00',row['delta'])
        self.assertEqual('10.00',before['items'][0]['apurado'])
        self.assertFalse(r['fiscal_calculation_created']);self.assertFalse(r['accounting_created']);self.assertFalse(r['final_balance_calculated'])

    def test_decimal_exact_and_money_precision_failures(self):
        data=json.dumps(payload()).replace('"apurado": 30','"apurado": 0.30')
        e=normalize_return(data.encode(),context())
        self.assertEqual('equal',compare_returns([e],[local(e,('0.10','0.20'))])['comparisons'][0]['status'])
        self.assertEqual('invalid',normalize_return(data.replace('0.30','0.301').encode(),context())['status'])
        self.assertEqual('invalid',normalize_return(data.replace('0.30','NaN').encode(),context())['status'])
        self.assertEqual('invalid',normalize_return(data.replace('"ni":','"ni":"12345678", "ni":').encode(),context())['status'])

    def test_optional_money_zero_is_labeled_not_document_or_history_zero(self):
        e=envelope();v=e['positions'][0]['monetary']['cbs.suspenso']
        self.assertEqual({'value':'0.00','present':False,'basis':'omitted_zero_document_present_v1.3'},v)
        data=payload();data['apuracao'][0]['debitos'][0]['cbs']['suspenso']=0
        v=envelope(data=data)['positions'][0]['monetary']['cbs.suspenso']
        self.assertTrue(v['present']);self.assertEqual('declared',v['basis'])
        data['apuracao'][0]['debitos'][0]['cbs'].pop('apurado')
        self.assertEqual('invalid',envelope(data=data)['status'])

    def test_credit_stages_never_added_together_or_compared_as_apurado(self):
        e=envelope('credito');r=compare_returns([e],[local(e)])['comparisons'][0]
        self.assertEqual('equal',r['status'])
        values=e['positions'][0]['monetary']
        self.assertEqual('10.00',values['cbs.apropriacao.aApropriar']['value'])
        self.assertEqual('20.00',values['cbs.apropriacao.apropriado']['value'])
        self.assertEqual('12.00',values['cbs.apropriacao.utilizacao.utilizado']['value'])
        self.assertEqual('8.00',values['cbs.apropriacao.utilizacao.naoUtilizado.saldoCredor']['value'])
        c=local(e);c['field']='cbs.apropriacao.apropriado'
        self.assertEqual('inconclusive',compare_returns([e],[c])['comparisons'][0]['status'])

    def test_empty_window_expiration_and_interruption_do_not_establish_zero(self):
        data=payload();data['apuracao']=[];e=envelope(data=data)
        r=compare_returns([e],[local(envelope())]);self.assertEqual([],r['comparisons']);self.assertEqual(1,len(r['unmatched_local']))
        self.assertFalse(r['complete_official_base']);self.assertTrue(e['empty_window'])
        for status in ('expired','interrupted','unknown'):
            ctx=context();ctx['coverage']['status']=status;e=envelope(ctx=ctx)
            self.assertEqual('inconclusive',compare_returns([e],[local(e)])['comparisons'][0]['status'])
        ctx=context();ctx['coverage']['continuity_proven']=False;e=envelope(ctx=ctx)
        self.assertEqual('inconclusive',compare_returns([e],[local(e)])['comparisons'][0]['status'])

    def test_versions_schema_corruption_and_unreadable_observation_retained(self):
        e=envelope();new=envelope(ctx=context(version='1.4'))
        self.assertEqual('unsupported_version',new['status']);self.assertTrue(new['raw_bytes'])
        r=compare_returns([e,new],[local(e)])
        self.assertEqual(2,len(r['archives']));self.assertEqual('inconclusive',r['comparisons'][0]['status'])
        with patch('pathlib.Path.read_bytes',return_value=b'{}'):
            self.assertIn('schema digest mismatch',envelope()['issues'])

    def test_updates_history_idempotence_and_no_position_sum(self):
        old=envelope();new=envelope(data=payload(atualizacao='2026-11-22T01:00:00Z',cbs={'apurado':40,'saldoDevedor':3}))
        r=compare_returns([old,new,new],[local(new,('20.00','20.00'))])
        self.assertEqual(2,len(r['archives']));self.assertEqual(2,len(r['comparisons'][0]['history']))
        self.assertEqual('40.00',r['comparisons'][0]['official_apurado'])
        self.assertEqual(r,compare_returns([new,old,new],[local(new,('20.00','20.00'))]))
        self.assertEqual(compare_returns([new],[local(new)]),compare_returns([new,new],[local(new)]))
        later=envelope(data=payload(atualizacao='2026-11-22T01:00:00Z',cbs={'apurado':40,'saldoDevedor':3}),ctx=context(observed_at='2026-11-22T13:00:00Z'))
        r=compare_returns([new,later],[local(new,('20.00','20.00'))])
        self.assertEqual(1,len(r['archives']));self.assertEqual(2,len(r['archives'][0]['observations']))
        self.assertEqual(1,len(r['comparisons'][0]['history']))

    def test_conflict_same_key_and_tied_updates_never_choose_largest_upload(self):
        e=envelope();conflict=envelope(data=payload(cbs={'apurado':99,'saldoDevedor':99}))
        self.assertEqual('SAME_UPDATE_CONFLICT_OR_TIE',compare_returns([e,conflict],[local(e)])['comparisons'][0]['reason'])
        changed=envelope(data=payload(atualizacao='2026-11-22T01:00:00Z',emissao='2026-11-03T00:00:00Z'))
        self.assertEqual('SAME_KEY_INCOMPATIBLE_IDENTITY',compare_returns([e,changed],[local(e)])['comparisons'][0]['reason'])

    def test_environments_origins_periods_consumers_and_query_are_never_summed(self):
        items=[envelope(),envelope(data=payload(origem=20)),envelope('credito'),envelope(ctx=context(environment='piloto-producao-restrita'))]
        other=payload();other['apuracao'][0]['pa']='10/2026';items.append(envelope(data=other))
        consumer=payload();consumer['niConsumidor']='12345678909';items.append(envelope(data=consumer))
        r=compare_returns(items,[local(e) for e in items])
        self.assertEqual(6,len(r['comparisons']));self.assertTrue(all(x['status']=='equal' for x in r['comparisons']))
        self.assertEqual(r,compare_returns(list(reversed(items)),[local(e) for e in items]))

    def test_missing_ambiguous_or_declarative_local_values_are_inconclusive(self):
        e=envelope();c=local(e)
        for candidates in ([],[c,c],[c|{'basis':'xml_declared'}],[c|{'snapshot_fingerprint':None}],
                           [c|{'expected_item_ids':['1','2','3']}],[c|{'items':[]}],[c|{'official_update':None}]):
            r=compare_returns([e],candidates)
            self.assertEqual('inconclusive',r['comparisons'][0]['status'])
            self.assertIsNone(r['comparisons'][0]['delta'])

    def test_no_network_db_or_file_mutation_and_context_is_snapshotted(self):
        ctx=context();e=envelope(ctx=ctx);candidate=local(e);before=copy.deepcopy(candidate)
        ctx['coverage']['status']='expired'
        self.assertEqual('complete',e['context']['coverage']['status'])
        with patch('socket.socket',side_effect=AssertionError('network forbidden')), patch('sqlite3.connect',side_effect=AssertionError('database forbidden')), patch('pathlib.Path.write_bytes',side_effect=AssertionError('write forbidden')):
            result=compare_returns([e],[candidate])
            self.assertEqual('equal',result['comparisons'][0]['status'])
            self.assertEqual('valid',envelope()['status'])
        self.assertEqual(before,candidate)

    def test_reproducible_fixture_cli_and_all_original_hashes_unchanged(self):
        import os,subprocess,sys
        folder=Path('tests/fixtures/cbs_returns')
        before={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
        command=[sys.executable,'-m','scripts.probe_cbs_returns']
        one=subprocess.check_output(command,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
        two=subprocess.check_output(command,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(one,two)
        report=json.loads(one)
        self.assertEqual(['different','equal'],[r['status'] for r in report['comparisons']])
        self.assertEqual(before,{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()})

    def test_invalid_schema_types_formats_extra_keys_and_byte_limits(self):
        for changes in ({'origem':True},{'origem':99},{'documento':100},{'chave':''},{'atualizacao':'2026-11-21'}):
            self.assertEqual('invalid',envelope(data=payload(**changes))['status'])
        decimal_codes=json.dumps(payload()).replace('\"origem\": 0','\"origem\": 0.0').replace('\"documento\": 55','\"documento\": 55.0')
        self.assertEqual('valid',normalize_return(decimal_codes.encode(),context())['status'])
        data=payload();data['unexpected']=True
        self.assertEqual('invalid',envelope(data=data)['status'])
        with patch('app.cbs_returns.MAX_BYTES',1):self.assertEqual('invalid',envelope()['status'])
