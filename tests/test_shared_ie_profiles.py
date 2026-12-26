"""Common IE registration is explicit; local XML history remains independent."""
import os
import json
import unittest
from copy import deepcopy
import test_shared_registrations as base
from test_postgres_operational import PostgresFixture, DSN

class SharedIeTests(unittest.TestCase):
    setUp=base.SharedRegistrationTests.setUp
    tearDown=base.SharedRegistrationTests.tearDown
    create_company=base.SharedRegistrationTests.create_company
    activate=base.SharedRegistrationTests.activate
    scope=base.SharedRegistrationTests.scope
    document=base.SharedRegistrationTests.document
    limited=base.SharedRegistrationTests.limited
    request=base.SharedRegistrationTests.request
    party=base.SharedRegistrationTests.party

    def common(self):
        return self.request('POST','third-party', {'name':'Fornecedor IE sintético','tax_id':'11222333000181',
            'data':{'profile':{'ie_status':'registered','notes':'private-unaccepted','state_registrations':[
                {'state':'BA','number':'001234','active':None,'source':'Revisão cadastral'},
                {'state':'SP','number':'000456','status':'active','active':True},
                {'state':'SP','number':'000457','status':'suspended','active':False},
                {'state':'MG','status':'not_found','active':None}]}}},201)

    def test_global_explicit_ie_link_snapshot_and_local_preservation(self):
        row=self.common()
        profile=row['data']['profile']
        self.assertEqual({'ie_status','state_registrations'},set(profile))
        self.assertEqual(['001234','000456','000457',''],[r['number'] for r in profile['state_registrations']])
        self.assertEqual([None,True,False,None],[r['active'] for r in profile['state_registrations']])
        self.assertEqual([],row['links'])
        rid=row['id']
        a=self.request('POST',f'third-party/{rid}/use',{'version':row['version']})
        mid=a['links'][0]['master_id']
        local=self.core.third_party(self.a['id'],mid)
        self.assertEqual(profile,local['data']['profile'])
        self.core.create_document(self.a['id'],self.document()|{'participant_id':mid,'partner_tax_id':row['tax_id']},'synthetic')
        docs=self.core.documents(self.a['id'])
        payload=deepcopy(a)
        payload['data']['profile']['state_registrations'][0]['active']=True
        updated=self.request('PUT',f'third-party/{rid}',payload)
        self.assertEqual(local,self.core.third_party(self.a['id'],mid))
        self.assertEqual(docs,self.core.documents(self.a['id']))
        # Compatibility with older clients; omitted profile is not a removal.
        old_client=deepcopy(updated);old_client['data'].pop('profile')
        updated=self.request('PUT',f'third-party/{rid}',old_client)
        self.assertTrue(updated['data']['profile']['state_registrations'][0]['active'])
        b=self.request('POST',f'third-party/{rid}/links',{'version':updated['version'],'company_id':self.b['id']})
        bid=next(x['master_id'] for x in b['links'] if x['company_id']==self.b['id'])
        self.assertNotEqual(mid,bid)
        self.assertEqual(updated['data']['profile'],self.core.third_party(self.b['id'],bid)['data']['profile'])
        self.assertEqual(b,self.request('POST',f'third-party/{rid}/links',{'version':updated['version'],'company_id':self.b['id']}))
        self.assertEqual([],self.core.documents(self.b['id']))
        self.assertEqual(local,self.core.third_party(self.a['id'],mid))

    def test_invalid_entries_and_legacy_local_profile_never_promoted(self):
        legacy=self.party(tax_id='87654321000198',profile={'notes':'private-local-profile',
            'ie_status':'registered','state_registrations':[{'state':'BA','number':'LOCAL001','active':None}]})
        self.assertNotIn('LOCAL001',json.dumps(self.request('GET','third-party')))
        self.assertNotIn('private-local-profile',json.dumps(self.request('GET','third-party')))
        row=self.common();rid=row['id']
        for rows in ([{'state':'XX','number':'001'}],[{'state':'BA'}],[{'state':'BA','number':'001','active':'true'}],
                     [{'state':'BA','number':'001'},{'state':'BA','number':'001'}]):
            payload=deepcopy(row);payload['data']['profile']['state_registrations']=rows
            self.request('PUT',f'third-party/{rid}',payload,status=400)
        self.assertEqual(row,self.request('GET',f'third-party/{rid}'))
        self.assertEqual('LOCAL001',self.core.third_party(self.a['id'],legacy['id'])['data']['profile']['state_registrations'][0]['number'])

    def test_global_read_permission_does_not_grant_write_or_local_access(self):
        row=self.common();a=self.request('POST',f"third-party/{row['id']}/use",{'version':row['version']})
        cid=self.b['id']
        reader,_=self.limited('ie-reader-b',[cid],[(cid,'fiscal.shared_parties','read')],activate_cid=cid)
        visible=self.request('GET',f"third-party/{row['id']}",client=reader,cid=cid)
        self.assertEqual(row['data']['profile'],visible['data']['profile'])
        self.assertEqual([],visible['links'])
        self.request('PUT',f"third-party/{row['id']}",row,status=403,client=reader,cid=cid)
        self.request('POST',f"third-party/{row['id']}/use",{'version':row['version']},status=403,client=reader,cid=cid)
        self.assertEqual(403,reader.get(self.scope('/masters/participant',self.a['id'])).status_code)
        self.assertEqual(a,self.request('GET',f"third-party/{row['id']}"))

@unittest.skipUnless(DSN,'Requires disposable PostgreSQL 17')
class PostgresSharedIeTests(PostgresFixture,SharedIeTests):
    pass
