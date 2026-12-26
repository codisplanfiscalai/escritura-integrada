"""Preserve distinct dates and document situations in internal NFC-e aggregation."""
import base64
import unittest
import test_sped_native_export as native
import test_sped_bookkeeping as book


def mixed_source(tax_id=native.TAX_ID):
    raw = native.native_source(tax_id, numbers=(100, 101, 102, 103, 104))
    lines = raw.decode().splitlines()
    choices = [('00','06112026'), ('00','06112026'), ('00','07112026'), ('01','06112026'), ('00','')]
    index = 0
    for i, line in enumerate(lines):
        if line.startswith('|C100|1|0||65|'):
            fields=line[1:-1].split('|')
            fields[5], fields[10] = choices[index]
            lines[i]='|'+'|'.join(fields)+'|'
            index+=1
    assert index==len(choices)
    return ('\r\n'.join(lines)+'\r\n').encode()


def expected(payload):
    rows = [r for r in native.records(payload,'C100') if r[4]=='65']
    return {(r[5],r[9],r[10]): r[11] for r in rows}


class NativeDatesSituationTests(unittest.TestCase):
    def test_native_group_respects_real_movement_dates_missing_date_and_source_situation(self):
        source=mixed_source()
        for segments in (True,False):
            with self.subTest(segments=segments):
                result=native.export(source,enabled=True,segment_on_gap=segments)
                self.assertTrue(result['consolidated'])
                self.assertEqual({('00','05112026','06112026'):'30,00',
                                  ('00','05112026','07112026'):'30,00',
                                  ('01','05112026','06112026'):'40,00',
                                  ('00','05112026',''):'50,00'},expected(result['payload']))
                self.assertEqual(15000,sum(g['total_cents'] for g in result['trace']))
                self.assertEqual([100,101,102,103,104],sorted(int(m['number']) for g in result['trace'] for m in g['members']))
                self.assertEqual({('00','2026-11-06'),('00','2026-11-07'),('01','2026-11-06'),('00',None)},
                                 {(g['source_situation'],g['movement_date']) for g in result['trace']})
                self.assertFalse(result['official_pva_replacement'])
        self.assertEqual(source,native.export(source,enabled=False)['payload'])

    def test_generated_reuses_stored_date_and_situation_not_issue_or_posting_inference(self):
        rows=[book.document(i) for i in range(1,6)]
        for doc,(status,day) in zip(rows,[('00','06112026'),('00','06112026'),('00','07112026'),('01','06112026'),('00','')]):
            doc['raw_fields'].update(COD_SIT=status,DT_E_S=day)
        result=book.generate(rows,consolidate_nfce=True,segment_on_gap=False)
        self.assertTrue(result['consolidated'])
        self.assertEqual({('00','05112026','06112026'):'200,00',('00','05112026','07112026'):'100,00',
                          ('01','05112026','06112026'):'100,00',('00','05112026',''):'100,00'},expected(result['payload'].decode('latin-1').encode()))
        self.assertEqual(50000,result['summary']['total_cents'])
        self.assertEqual(5,len(result['trace']))

    def test_invalid_explicit_movement_date_returns_original_with_warning(self):
        source=mixed_source().replace(b'|05112026|07112026|',b'|05112026|31112026|')
        result=native.export(source,enabled=True)
        self.assertFalse(result['consolidated'])
        self.assertEqual(source,result['payload'])
        self.assertEqual([],result['trace'])
        self.assertIn('data',result['warnings'][0].lower())


class NativeDatesSituationApiTests(unittest.TestCase):
    for method in ('setUp','tearDown','scope','activate','create_company','database_hash','source_batch'):
        locals()[method]=getattr(native.NativeExportApiTests,method)

    def test_http_original_and_database_preserved_after_grouping(self):
        batch,raw=self.source_batch(mixed_source(self.a['tax_id']))
        before=self.database_hash()
        body={'period':'2026-11','import_id':batch['id']}
        path=self.scope('/sped-generator/consolidation-export')
        response=self.client.post(path,json=body|{'consolidate_nfce':True})
        self.assertEqual(200,response.status_code,response.text)
        data=response.json();self.assertTrue(data['consolidated'])
        self.assertEqual(4,len(expected(base64.b64decode(data['content_base64']))))
        self.assertEqual(15000,sum(g['total_cents'] for g in data['trace']))
        self.assertEqual(raw,base64.b64decode(self.client.post(path,json=body).json()['content_base64']))
        self.assertEqual(before,self.database_hash())


class GeneratedDatesApiTests(unittest.TestCase):
    for method in ('setUp','tearDown','scope','activate','create_company','own_xml','import_xmls','database_hash','export'):
        locals()[method]=getattr(book.BookkeepingBlockCApiTests,method)

    def test_http_generated_output_does_not_invent_movement_date(self):
        self.import_xmls(1,2,book=True)
        before=self.database_hash()
        individual=self.export()
        self.assertEqual(200,individual.status_code,individual.text)
        grouped=self.export(consolidate_nfce=True)
        self.assertEqual(200,grouped.status_code,grouped.text)
        raw=base64.b64decode(individual.json()['content_base64']).decode('latin-1').encode()
        original=native.records(raw,'C100')
        output=native.records(base64.b64decode(grouped.json()['content_base64']).decode('latin-1').encode(),'C100')
        self.assertEqual(2,len(original))
        self.assertEqual(1,len(output))
        self.assertEqual('',original[0][10])
        self.assertEqual({(r[5],r[9],r[10]) for r in original},
                         {(r[5],r[9],r[10]) for r in output})
        self.assertEqual(before,self.database_hash())
