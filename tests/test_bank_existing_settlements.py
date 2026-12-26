"""Real API fixture: principal and bank cash must never be counted twice."""
import base64
import unittest
from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor
import test_import_payables as billing
import test_business as business
import test_postgres_operational as pg
from app.core import DomainError

class ExistingSettlementTests(unittest.TestCase):
    setUp=billing.ImportPayablesTests.setUp
    tearDown=billing.ImportPayablesTests.tearDown
    scope=billing.ImportPayablesTests.scope
    activate=billing.ImportPayablesTests.activate
    create_company=billing.ImportPayablesTests.create_company
    document=billing.ImportPayablesTests.document
    xml=billing.ImportPayablesTests.xml
    preview=billing.ImportPayablesTests.preview
    mapping=billing.ImportPayablesTests.mapping
    prepared=billing.ImportPayablesTests.prepared
    confirm=billing.ImportPayablesTests.confirm
    post=billing.ImportPayablesTests.post
    title=business.BusinessTests.title
    settlement=business.BusinessTests.settlement
    journal=business.BusinessTests.journal

    def bank_rows(self, rows):
        raw=('data;valor;historico;documento\n'+''.join(f'07/11/2026;{value};Banco sintetico;{ref}\n' for value,ref in rows)).encode()
        p=self.post('/imports/preview',{'filename':'movimento.csv','content_base64':base64.b64encode(raw).decode(),
            'period':'2026-11','options':{'date_format':'DMY','delimiter':';','decimal_separator':','}})
        self.post(f"/imports/{p['id']}/confirm",{'preview_hash':p['preview_hash'],'bank_account':'Banco ficticio'})
        return {b['reference']:b for b in self.core.banks(self.a['id'])}

    def link(self, bank, title, settlement, amount, key='link', status=200, **extra):
        return self.post(f"/banks/{bank['id']}/allocate",{'reason':'Conferência sintética','idempotency_key':key,
            'allocations':[{'title_id':title['id'],'settlement_id':settlement['id'],'amount':amount}],**extra},status)

    def partial(self, t, key='partial'):
        pay=t['kind']=='payable'
        def line(code,n,debit):return {'account_id':self.aid[code],'debit':n if debit else '0.00','credit':'0.00' if debit else n}
        return self.post(f"/titles/{t['id']}/settle",self.settlement(t,key,'15.00',interest='2.00',discount='1.00',
            lines=[line('3','15.00',pay),line('5','2.00',pay),line('1','16.00',not pay),line('4','1.00',not pay)]))

    def test_imported_fat_dup_partial_cash_link_split_replay_and_reversal(self):
        self.mapping()
        raw=self.xml().replace(b'<vDup>100.00</vDup>',b'<vDup>40.00</vDup>').replace(
            b'</cobr>',b'<dup><nDup>002</nDup><dVenc>2027-01-05</dVenc><vDup>60.00</vDup></dup></cobr>')
        batch=self.preview(raw)
        r=self.confirm(batch,self.prepared(batch,create_payables=True))
        self.assertEqual(2,r['titles_created'])
        titles=sorted(self.core.titles(self.a['id']),key=lambda t:t['installment'])
        t=titles[0]; paid=self.partial(t);s=paid['settlement']
        self.assertEqual((1500,1600,2500),(s['amount_cents'],s['cash_cents'],paid['title']['balance_cents']))
        banks=self.bank_rows([('-10,00','A'),('-6,00','B'),('-1,00','C')])
        suggest=self.client.get(self.scope(f"/banks/{banks['A']['id']}/suggestions")).json()
        match=next(x for x in suggest if x.get('settlement_id')==s['id'])
        self.assertEqual(('settlement',1600,1500),(match['link_mode'],match['amount_cents'],match['principal_cents']))
        before=self.core.journals(self.a['id'])
        a=self.link(banks['A'],t,s,'10.00','first')
        self.assertEqual(0,a['settlements_created'])
        self.assertTrue(self.link(banks['A'],t,s,'10.00','first')['duplicate'])
        match=next(x for x in self.client.get(self.scope(f"/banks/{banks['B']['id']}/suggestions")).json() if x.get('settlement_id')==s['id'])
        self.assertEqual(600,match['amount_cents'])
        b=self.link(banks['B'],t,s,'6.00','second')
        self.link(banks['C'],t,s,'1.00','excess',409)
        self.assertEqual([],next(x['allocations'] for x in self.core.banks(self.a['id']) if x['reference']=='C'))
        tnow=next(x for x in self.core.titles(self.a['id']) if x['id']==t['id'])
        self.assertEqual((2500,1500,1),(tnow['balance_cents'],tnow['paid_cents'],len(tnow['settlements'])))
        self.assertEqual(before,self.core.journals(self.a['id']))
        self.assertEqual(-1600,self.core.business_report(self.a['id'],'cash-flow','2026-11-01','2026-11-30')['totals']['cash_cents'])
        self.post(f"/settlements/{s['id']}/reverse",{'date':'2026-11-08','reason':'Revisão','idempotency_key':'rev'},409)
        for aid in a['allocation_ids']+b['allocation_ids']:
            self.assertEqual(s['id'],self.post(f'/allocations/{aid}/reverse',{'reason':'Desvincular'})['settlement_preserved'])
        self.post(f"/settlements/{s['id']}/reverse",{'date':'2026-11-08','reason':'Revisão','idempotency_key':'rev'})
        final=sorted(self.core.titles(self.a['id']),key=lambda t:t['installment'])
        self.assertEqual([4000,6000],[t['balance_cents'] for t in final])
        self.assertEqual(0,self.core.business_report(self.a['id'],'cash-flow','2026-11-01','2026-11-30')['totals']['cash_cents'])
        self.assertEqual(raw,self.client.get(self.scope(f"/imports/{batch['id']}/original")).content)

    def test_receivable_existing_cash_and_wrong_title_cross_company_no_effect(self):
        t=self.title('40.00','receivable');paid=self.partial(t);s=paid['settlement']
        wrong=self.title('40.00','receivable')
        banks=self.bank_rows([('16,00','CREDIT'),('-16,00','DEBIT'),('16,00','EXTRA'),('40,00','FACE')])
        self.post(f"/banks/{banks['FACE']['id']}/reconcile",{'title_id':t['id'],'reason':'Valor nominal incorreto'},409)
        self.post(f"/banks/{banks['CREDIT']['id']}/allocate",{'reason':'Sem baixa identificada','idempotency_key':'generic','allocations':[{'title_id':t['id'],'amount':'16.00'}]},409)
        self.link(banks['CREDIT'],wrong,s,'16.00','wrong',409)
        self.link(banks['CREDIT'],t,s,'16.00','not-new',400,settle=True)
        self.link(banks['DEBIT'],t,s,'16.00','direction',400)
        foreign=self.core.create_title(self.b['id'],{'kind':'receivable','description':'Outro tenant','issue_date':'2026-11-06','due_date':'2026-11-10','amount':'40.00'},'teste')
        other=self.core.settle_title(self.b['id'],foreign['id'],self.settlement(foreign,'other','15.00'),'teste')['settlement']
        self.link(banks['CREDIT'],t,other,'16.00','foreign',404)
        self.link(banks['CREDIT'],t,s,'16.00','good')
        self.link(banks['EXTRA'],t,s,'16.00','excess',409)
        self.assertEqual(1600,self.core.business_report(self.a['id'],'cash-flow','2026-11-01','2026-11-30')['totals']['cash_cents'])
        self.assertEqual(1,len(self.core.journals(self.a['id'])))
        self.assertEqual(2500,next(x for x in self.core.titles(self.a['id']) if x['id']==t['id'])['balance_cents'])

    def test_link_existing_requires_read_permission_even_on_replay(self):
        t=self.title('40.00');s=self.partial(t)['settlement']
        b=self.bank_rows([('-16,00','ACL')])['ACL']
        grants=[{'company_id':self.a['id'],'routine':routine,'action':action,'effect':'allow'}
                for routine,action in [('financial.reconciliation','read'),('financial.reconciliation','edit'),('financial.titles','read')]]
        user=self.client.post('/api/users',json={'username':'link-reader','password':'Link-Sintetico-123!',
             'role':'custom','company_ids':[self.a['id']],'permissions':grants})
        self.assertEqual(201,user.status_code,user.text)
        uid=user.json()['id']
        with TestClient(self.app) as reader:
            login=reader.post('/api/login',json={'username':'link-reader','password':'Link-Sintetico-123!'})
            reader.headers['X-CSRF-Token']=login.json()['csrf_token']
            ctx=reader.post('/api/context',json={'company_id':self.a['id'],'period':'2026-11','module':'financial'})
            self.assertEqual(200,ctx.status_code,ctx.text)
            path=self.scope(f"/banks/{b['id']}")
            p={'reason':'Confere','idempotency_key':'acl','allocations':[{'title_id':t['id'],'settlement_id':s['id'],'amount':'16.00'}]}
            def request():return reader.post(path+'/allocate',json=p)
            self.assertFalse(any(x.get('settlement_id') for x in reader.get(path+'/suggestions').json()))
            self.assertEqual(403,request().status_code)
            with self.core.db.transaction() as conn:
                conn.execute("INSERT INTO user_permissions(user_id,company_id,routine,action,effect) VALUES(?,?,'financial.settlements','read','allow')",(uid,self.a['id']))
            self.assertEqual(200,request().status_code)
            with self.core.db.transaction() as conn:
                conn.execute("UPDATE user_permissions SET effect='deny' WHERE user_id=? AND routine='financial.settlements'",(uid,))
            self.assertEqual(403,request().status_code)
        self.assertEqual(2500,self.core.titles(self.a['id'])[0]['balance_cents'])

    def test_concurrent_full_cash_link_only_one_wins(self):
        t=self.title('40.00');s=self.partial(t)['settlement']
        banks=self.bank_rows([('-16,00','R1'),('-16,00','R2')])
        def try_link(ref):
            try:
                return self.core.allocate_bank(self.a['id'],banks[ref]['id'],{'reason':'Race','idempotency_key':ref,
                    'allocations':[{'title_id':t['id'],'settlement_id':s['id'],'amount':'16.00'}]},'teste')
            except DomainError as e:return e.code
        with ThreadPoolExecutor(max_workers=2) as pool:r=list(pool.map(try_link,('R1','R2')))
        self.assertEqual(1,sum(isinstance(x,dict) for x in r))
        self.assertIn('settlement_cash_exceeded',r)
        self.assertEqual(1600,sum(b['allocated_cents'] for b in self.core.banks(self.a['id'])))
        self.assertEqual(2500,self.core.titles(self.a['id'])[0]['balance_cents'])

@unittest.skipUnless(pg.DSN,'Requires disposable PostgreSQL 17')
class PostgresExistingSettlementTests(pg.PostgresFixture,ExistingSettlementTests):pass
