"""Exercise the signed NF-e manifestation protocol with fictitious receipts."""
from base64 import b64decode
from datetime import datetime, timedelta, timezone
import hashlib
import ssl
import unittest

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from app.nfe_manifestation import DS, ENDPOINTS, NFE, SCIENCE
from app.reception_credentials import ClientIdentity
from app.reception_transport import RemoteReply
import test_reception_remote as remote
from test_reception import response


def key(issuer=remote.THIRD, model='55'):
    base = '292611'+issuer+model+'001'+'000000042'+'1'+'00000042'
    value = sum(int(digit)*(i%8+2) for i,digit in enumerate(reversed(base)))%11
    return base+str(11-value if value>1 else 0)


def canon(element):
    return etree.tostring(element,method='c14n',with_comments=False)


class ManifestationTests(unittest.TestCase):
    setUpBase = remote.base.CoreApiTests.setUp
    tearDown = remote.CaptureApiTests.tearDown
    create_company = remote.CaptureApiTests.create_company
    activate = remote.CaptureApiTests.activate
    scope = remote.CaptureApiTests.scope
    query = remote.CaptureApiTests.query
    state = remote.CaptureApiTests.state

    def setUp(self):
        remote.CaptureApiTests.setUp(self)
        self.stamp = datetime(2026,11,26,12,tzinfo=timezone.utc)
        self.clock[0] = self.stamp.timestamp()
        self.signer, self.cert = remote.make_certificate()
        self.service.credentials.load = lambda *_: ClientIdentity(remote.MATRIX,ssl.create_default_context(),False,self.signer,self.cert)
        self.access_key = key()

    def capture(self, issuer=remote.THIRD, model='55', status='1', days=1, canceled=False):
        self.access_key = key(issuer,model)
        when = (self.stamp-timedelta(days=days)).isoformat()
        summary = (f'<resNFe xmlns="{NFE}"><chNFe>{self.access_key}</chNFe><CNPJ>{issuer}</CNPJ>'
                   f'<dhRecbto>{when}</dhRecbto><cSitNFe>{status}</cSitNFe></resNFe>').encode()
        packets = [('1','resNFe_v1.01.xsd',summary)]
        if canceled:
            cancel = (f'<resEvento xmlns="{NFE}"><chNFe>{self.access_key}</chNFe>'
                      '<tpEvento>110111</tpEvento></resEvento>').encode()
            packets.append(('2','resEvento_v1.01.xsd',cancel))
        self.transport.reply = RemoteReply(200,response(packets,last=str(len(packets)),maximum='3'))
        self.query()
        return self.scope('/reception/nfe_distribution/manifestation/synthetic-0001/000000000000001')

    def transmit(self, plan, credential, status='135', different=False):
        self.transport.plans.append(plan)
        self.assertEqual(ENDPOINTS['homologation'],plan['url'])
        envelope = etree.fromstring(plan['body'])
        batch = next(envelope.iter('{'+NFE+'}envEvento'))
        isolated = etree.fromstring(etree.tostring(batch))
        etree.cleanup_namespaces(isolated)
        info = isolated.find('.//{'+NFE+'}infEvento')
        signature = isolated.find('.//{'+DS+'}Signature')
        signed_info = signature.find('{'+DS+'}SignedInfo')
        reference = signed_info.find('{'+DS+'}Reference')
        self.assertEqual('#'+info.get('Id'),reference.get('URI'))
        signed_hash = b64decode(reference.findtext('{'+DS+'}DigestValue'))
        self.assertEqual(hashlib.sha1(canon(info)).digest(),signed_hash)
        credential.signing_certificate.public_key().verify(
            b64decode(signature.findtext('{'+DS+'}SignatureValue')),canon(signed_info),padding.PKCS1v15(),hashes.SHA1())
        fields = {node.tag.split('}')[1]:node.text for node in info}
        self.assertEqual(remote.MATRIX,fields['CNPJ'])
        self.assertEqual(self.access_key,fields['chNFe'])
        self.assertEqual('91',fields['cOrgao'])
        self.assertEqual('2',fields['tpAmb'])
        self.assertEqual('ID'+fields['tpEvento']+self.access_key+fields['nSeqEvento'].zfill(2),info.get('Id'))
        lot = isolated.findtext('{'+NFE+'}idLote')
        xml = (f'<retEnvEvento xmlns="{NFE}" versao="1.00"><idLote>{lot}</idLote><tpAmb>2</tpAmb><cStat>128</cStat>'
               f'<retEvento><infEvento><tpAmb>{1 if different else 2}</tpAmb><cStat>{status}</cStat>'
               f'<xMotivo>Retorno simulado</xMotivo><chNFe>{self.access_key}</chNFe>'
               f'<tpEvento>{fields["tpEvento"]}</tpEvento><nSeqEvento>{fields["nSeqEvento"]}</nSeqEvento>'
               f'<dhRegEvento>{self.stamp.isoformat()}</dhRegEvento><nProt>129260000000042</nProt>'
               '</infEvento></retEvento></retEnvEvento>')
        return RemoteReply(200,xml.encode())

    def detail(self, path):
        result = self.client.get(path)
        self.assertEqual(200,result.status_code,result.text)
        return result.json()

    def send(self, path, event=SCIENCE, **options):
        payload = {'event':event,'revision':self.detail(path)['revision'],'confirmed':True}|options
        return self.client.post(path,json=payload)

    def test_recipient_science_signs_once_and_does_not_change_distribution_cursor(self):
        path = self.capture()
        self.transport.send = self.transmit
        state = self.state()
        view = self.detail(path)
        self.assertFalse(view['complete_xml'])
        self.assertEqual(4,len(view['actions']))
        self.assertEqual(1,len(self.transport.plans))
        no_confirmation = self.send(path,confirmed=False)
        self.assertEqual(400,no_confirmation.status_code,no_confirmation.text)
        result = self.send(path)
        self.assertEqual(200,result.status_code,result.text)
        self.assertEqual('registered',result.json()['state'])
        self.assertEqual('129260000000042',result.json()['protocol'])
        self.assertEqual(state,self.state())
        self.assertEqual(2,len(self.transport.plans))
        repeat = self.send(path,revision=view['revision'])
        self.assertEqual(409,repeat.status_code,repeat.text)
        self.assertEqual(2,len(self.transport.plans))

    def test_failed_identity_outside_period_cancellation_and_wrong_model(self):
        path = self.capture(canceled=True)
        view = self.detail(path)
        self.assertEqual([],view['actions'])
        self.assertIn('cancelada',view['blocked_reason'])
        self.activate(self.b['id'])
        self.assertEqual(404,self.client.get(self.scope('/reception/nfe_distribution/manifestation/synthetic-0001/1',self.b['id'])).status_code)

    def test_timeout_requires_same_signed_message_on_retry(self):
        path = self.capture()
        self.transport.send = lambda plan,credential: self.transmit(plan,credential,different=True)
        self.assertEqual('uncertain',self.send(path).json()['state'])
        self.assertEqual([],self.detail(path)['actions'])
        self.clock[0] += 121
        self.transport.send = self.transmit
        reply = self.send(path,retry=True)
        self.assertEqual(200,reply.status_code,reply.text)
        self.assertEqual('registered',reply.json()['state'])
        self.assertEqual(self.transport.plans[-2]['body'],self.transport.plans[-1]['body'])
        self.assertEqual(2,self.detail(path)['history'][0]['attempts'])

    def test_conclusive_requires_intent_and_supports_second_occurrence(self):
        path = self.capture(days=20)
        self.transport.send = self.transmit
        self.assertNotIn(SCIENCE,[a['event'] for a in self.detail(path)['actions']])
        self.assertEqual(400,self.send(path,'210240',justification='Curta').status_code)
        for code in ('210200','210220','210200'):
            result = self.send(path,code)
            self.assertEqual(200,result.status_code,result.text)
            self.assertEqual('registered',result.json()['state'])
        self.assertEqual([1,1,2],[entry['sequence'] for entry in self.detail(path)['history']])
