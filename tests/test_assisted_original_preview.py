"""Prévias fiscais por empresa e ambiente."""
import io
import re
from pathlib import Path
import unittest
from pypdf import PdfReader

from app.assisted_store import BETA, PILOT, record
from tests import test_document_preview as previews
from tests.test_postgres_operational import DSN, PostgresFixture

class AssistedPreviewTests(unittest.TestCase):
    setUp = previews.base.CoreApiTests.setUp
    tearDown = previews.base.CoreApiTests.tearDown
    create_company = previews.base.CoreApiTests.create_company
    activate = previews.base.CoreApiTests.activate
    scope = previews.base.CoreApiTests.scope
    def source(self, doc, raw, env=BETA, role='recebido'):
        with self.core.db.transaction() as conn:
            record(conn,self.a['id'],env,'xml',raw,'Fixture','teste','',
                   [('2026-11',doc,role,doc,'',{})])

    def auxiliary(self, doc, env=BETA, cid=None):
        path=f"/api/companies/{cid or self.a['id']}/assisted/document-auxiliary"
        return self.client.get(path,params={'env':env,'doc':doc})

    def test_four_renderers_use_original_without_bookkeeping(self):
        for fixture, tag in [('auditor_demo','infNFe'),('auditor_nfce','infNFe'),('auditor_cte','infCte')]:
            with self.subTest(fixture=fixture):
                raw=previews.synthetic_xml(fixture,self.a['tax_id']).replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>')
                doc=re.search(rb'<'+tag.encode()+rb'[^>]+Id="(?:NFe|CTe)([^"]+)"',raw)[1].decode()
                self.source(doc,raw)
                result=self.auxiliary(doc)
                self.assertEqual(result.status_code,200,result.text[:200] if result.status_code!=200 else '')
                self.assertEqual(result.headers['cache-control'],'no-store')
                self.assertGreaterEqual(len(PdfReader(io.BytesIO(result.content)).pages),1)
        raw=(Path(__file__).parent/'fixtures/danfse_synthetic.xml').read_bytes().replace(b'<NFSe xmlns=',b'<NFSe versao="1.00" xmlns=')
        doc=re.search(rb'Id="NFS([^"]+)"',raw)[1].decode()
        self.source(doc,raw,PILOT)
        result=self.auxiliary(doc,PILOT)
        self.assertEqual(200,result.status_code,result.text[:200] if result.status_code!=200 else '')
        self.assertIn('DANFSe',result.headers['x-document-renderer'])
        self.assertGreaterEqual(len(PdfReader(io.BytesIO(result.content)).pages),1)
        self.assertEqual(422,self.auxiliary(doc).status_code)
        self.assertEqual(422,self.auxiliary(doc,PILOT,cid=self.b['id']).status_code)
        self.assertEqual([],self.core.documents(self.a['id']))

    def test_xml_with_divergent_environment_or_integrity_is_rejected(self):
        raw=previews.synthetic_xml('auditor_demo',self.a['tax_id'])
        doc=re.search(rb'Id="NFe([^"]+)"',raw)[1].decode()
        self.source(doc,raw,BETA)
        result=self.auxiliary(doc)
        self.assertEqual(422,result.status_code)
        self.assertIn('ambiente',result.json()['detail'])
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE rtc_files SET raw=? WHERE company_id=? AND env=?",
                         (raw.replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>'),self.a['id'],BETA))
        result=self.auxiliary(doc)
        self.assertEqual(422,result.status_code)
        self.assertIn('íntegro',result.json()['detail'])

    def test_conflict_and_event_never_render(self):
        doc='1'*44
        self.source(doc,b'<evento/>',role='cancelamento')
        self.assertEqual(422,self.auxiliary(doc).status_code)
        self.source(doc,b'<nfe1/>')
        self.source(doc,b'<nfe2/>')
        self.assertEqual(409,self.auxiliary(doc).status_code)

@unittest.skipUnless(DSN,'Requires disposable PostgreSQL 17')
class PostgresAssistedPreviewTests(PostgresFixture,AssistedPreviewTests):
    pass
