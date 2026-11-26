"""Manifestação manual de NF-e modelo 55 no Ambiente Nacional."""
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha1
import json
import re
import secrets

from lxml import etree

from .core import DomainError, audit, digest, now, pack
from .db import request_context
from .file_store import read_file, store_file
from .importers import _xml_tree
from .reception_configuration import configuration, target_company
from .reception_metadata import NFE, classify_tree, text
from .reception_service import RUN_SCOPE
from .reception_workspace import ReceptionWorkspace

PROVIDER = 'nfe_distribution'
SCOPE = 'nfe-manifestation-v1'
ENDPOINTS = {
    'production': 'https://www.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx',
    'homologation': 'https://hom1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx',
}
SOAP = 'http://www.w3.org/2003/05/soap-envelope'
WSDL = NFE + '/wsdl/NFeRecepcaoEvento4'
DS = 'http://www.w3.org/2000/09/xmldsig#'
C14N = 'http://www.w3.org/TR/2001/REC-xml-c14n-20010315'
SCIENCE = '210210'
NOT_PERFORMED = '210240'
EVENTS = {
    SCIENCE: 'Ciencia da Operacao',
    '210200': 'Confirmacao da Operacao',
    '210220': 'Desconhecimento da Operacao',
    NOT_PERFORMED: 'Operacao nao Realizada',
}
UNRESOLVED = {'sending', 'uncertain'}
REGISTERED = {'registered', 'registered_unlinked'}
RETRY_INTERVAL = 120


def _element(parent, ns, name, value=None, **attributes):
    element = etree.SubElement(parent, '{'+ns+'}'+name, **attributes)
    element.text = value
    return element


def _base64(value):
    return b64encode(value).decode('ascii')


def _canonical(element):
    return etree.tostring(element, method='c14n', with_comments=False)


def signed_request(credential, key, target, environment, code, sequence, lot, justification, stamp):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    private_key = getattr(credential, 'signing_key', None)
    certificate = getattr(credential, 'signing_certificate', None)
    if not isinstance(private_key, rsa.RSAPrivateKey) or certificate is None:
        raise DomainError('O envio da manifestação requer um A1 RSA disponível no assinador desta instalação.',
                          409, 'manifestation_signing_unavailable')
    batch = etree.Element('{'+NFE+'}envEvento', nsmap={None:NFE}, versao='1.00')
    _element(batch,NFE,'idLote',lot)
    event = _element(batch,NFE,'evento',versao='1.00')
    event_id = 'ID'+code+key+f'{sequence:02d}'
    info = _element(event,NFE,'infEvento',Id=event_id)
    fields = (
        ('cOrgao','91'), ('tpAmb','1' if environment == 'production' else '2'), ('CNPJ',target),
        ('chNFe',key), ('dhEvento',stamp.isoformat(timespec='seconds')), ('tpEvento',code),
        ('nSeqEvento',str(sequence)), ('verEvento','1.00'),
    )
    for name,value in fields:
        _element(info,NFE,name,value)
    details = _element(info,NFE,'detEvento',versao='1.00')
    _element(details,NFE,'descEvento',EVENTS[code])
    if justification:
        _element(details,NFE,'xJust',justification)

    signature = etree.SubElement(event,'{'+DS+'}Signature',nsmap={None:DS})
    signed = _element(signature,DS,'SignedInfo')
    _element(signed,DS,'CanonicalizationMethod',Algorithm=C14N)
    _element(signed,DS,'SignatureMethod',Algorithm=DS+'rsa-sha1')
    reference = _element(signed,DS,'Reference',URI='#'+event_id)
    transforms = _element(reference,DS,'Transforms')
    _element(transforms,DS,'Transform',Algorithm=DS+'enveloped-signature')
    _element(transforms,DS,'Transform',Algorithm=C14N)
    _element(reference,DS,'DigestMethod',Algorithm=DS+'sha1')
    _element(reference,DS,'DigestValue',_base64(sha1(_canonical(info)).digest()))
    _element(signature,DS,'SignatureValue',_base64(private_key.sign(_canonical(signed),padding.PKCS1v15(),hashes.SHA1())))
    key_info = _element(signature,DS,'KeyInfo')
    x509 = _element(key_info,DS,'X509Data')
    _element(x509,DS,'X509Certificate',_base64(certificate.public_bytes(serialization.Encoding.DER)))
    soap = etree.Element('{'+SOAP+'}Envelope',nsmap={'soap12':SOAP})
    body = _element(soap,SOAP,'Body')
    message = etree.SubElement(body,'{'+WSDL+'}nfeDadosMsg',nsmap={None:WSDL})
    message.append(batch)
    return etree.tostring(soap,encoding='UTF-8',xml_declaration=True)


def transport_plan(environment, body):
    return {'provider':'nfe_manifestation','method':'POST','url':ENDPOINTS[environment],
            'content_type':f'application/soap+xml; charset=utf-8; action="{WSDL}/nfeRecepcaoEvento"',
            'body':body}


def _timestamp(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError, ValueError):
        return None


def read_reply(reply, pending):
    if reply.status != 200:
        return {'state':'uncertain','status_code':str(reply.status)}
    if not isinstance(reply.body, bytes) or len(reply.body)>20*1024*1024:
        return {'state':'uncertain'}
    root = _xml_tree(reply.body)
    replies = list(root.iter('{'+NFE+'}retEnvEvento'))
    if len(replies) != 1:
        return {'state':'uncertain'}
    batch = replies[0]
    environment = '1' if pending['environment'] == 'production' else '2'
    if text(batch,'tpAmb',NFE) != environment or text(batch,'idLote',NFE) != pending['lot']:
        return {'state':'uncertain'}
    batch_code = text(batch,'cStat',NFE)
    if not re.fullmatch(r'[0-9]{3}',batch_code):
        return {'state':'uncertain'}
    if batch_code != '128':
        return {'state':'uncertain' if batch_code in {'108','109','999'} else 'rejected',
                'status_code':batch_code,'reason':text(batch,'xMotivo',NFE)}
    rows = batch.findall('{'+NFE+'}retEvento/{'+NFE+'}infEvento')
    if len(rows) != 1:
        return {'state':'uncertain'}
    row = rows[0]
    status = text(row,'cStat',NFE)
    if not re.fullmatch(r'[0-9]{3}',status):
        return {'state':'uncertain'}
    response = {'status_code':status,'reason':text(row,'xMotivo',NFE)}
    fields = {'tpAmb':environment,'chNFe':pending['access_key'],'tpEvento':pending['event'],
              'nSeqEvento':str(pending['sequence'])}
    for name,expected in fields.items():
        received = text(row,name,NFE)
        if (received or status in ('135','136')) and received != expected:
            return response | {'state':'uncertain'}
    if status in ('135','136'):
        protocol = text(row,'nProt',NFE)
        registered = text(row,'dhRegEvento',NFE)
        if not re.fullmatch(r'[0-9]{15,17}',protocol) or not _timestamp(registered):
            return response | {'state':'uncertain'}
        return response | {'state':'registered' if status == '135' else 'registered_unlinked',
                           'protocol':protocol,'registered_at':registered}
    if status in ('573','108','109','999'):
        return response | {'state':'uncertain'}
    return response | {'state':'rejected'}


class Manifestation:
    def __init__(self, core, reception):
        self.core, self.reception, self.db = core, reception, core.db

    def _invoice(self, conn, cid, uid, receipt, nsu):
        company = self.reception._access(conn,uid,cid,'manifest')
        row = self.reception._operation(conn,cid,RUN_SCOPE,self.reception._key(receipt))
        received = json.loads(row['result_json']) if row else {}
        target = received.get('target_tax_id') or company['tax_id']
        environment = received.get('environment')
        if received.get('provider') != PROVIDER or environment not in ENDPOINTS:
            raise DomainError('Selecione um original recebido pela distribuição NF-e.',404,'manifestation_invoice')
        target_row = target_company(conn,cid,target)
        if configuration(conn,cid,PROVIDER,self.reception.credentials,target)['environment'] != environment:
            raise DomainError('O ambiente da nota difere do ambiente configurado no cadastro.',409,'manifestation_environment')
        source, raw = self.reception.document(cid,receipt,nsu,uid,conn=conn,action='manifest')
        invoice = _xml_tree(raw)
        metadata = classify_tree(invoice,PROVIDER,target)
        key = metadata.get('xml_access_key','')
        if not re.fullmatch(r'[0-9]{6}[0-9A-Z]{12}[0-9]{26}',key) or key[20:22] != '55':
            raise DomainError('A manifestação está disponível para NF-e modelo 55.',422,'manifestation_model')
        remainder = sum((ord(c)-48)*(i%8+2) for i,c in enumerate(reversed(key[:-1])))%11
        if int(key[-1]) != (11-remainder if remainder > 1 else 0):
            raise DomainError('Dígito verificador da chave da NF-e inválido.',422,'manifestation_invoice')
        if source.get('kind') == 'summary' and invoice.tag == '{'+NFE+'}resNFe':
            # The national distribution returns resNFe to the recipient only.
            issuer = metadata.get('issuer_tax_id','')
            if (not issuer or issuer.zfill(14) != key[6:20] or issuer == target
                    or received.get('state') != 'received' or not received.get('target_tax_id')):
                raise DomainError('O recibo não comprova a posição de destinatário.',409,'manifestation_recipient')
            authorized = text(invoice,'cSitNFe',NFE) == '1'
            authorization = _timestamp(text(invoice,'dhRecbto',NFE))
        elif source.get('kind') == 'full_xml' and metadata.get('direction') == 'received':
            expected = '1' if environment == 'production' else '2'
            prefix = 'protNFe/infProt/'
            authorized = (text(invoice,prefix+'cStat',NFE) in {'100','150'} and
                          text(invoice,prefix+'tpAmb',NFE) == expected and text(invoice,prefix+'chNFe',NFE) == key)
            authorization = _timestamp(text(invoice,prefix+'dhRecbto',NFE))
        else:
            raise DomainError('Somente o destinatário identificado pode manifestar a NF-e.',409,'manifestation_recipient')
        operation = digest([target,environment,key])
        record = self.reception._operation(conn,cid,SCOPE,operation)
        history = json.loads(record['result_json']) if record else []
        return target_row, environment, key, operation, history, authorized, authorization

    def _describe(self, conn, cid, uid, receipt, nsu):
        target, environment, key, operation, history, authorized, authorization = self._invoice(conn,cid,uid,receipt,nsu)
        catalog = ReceptionWorkspace(self.core,self.reception)
        related = [item for item in catalog.occurrences(conn,cid,PROVIDER,environment,target['tax_id'],stored_metadata=True)
                   if item.get('event_document_key') == key or item.get('xml_access_key') == key]
        complete = any(row['kind'] == 'full_xml' and row['available'] and row.get('direction')=='received' for row in related)
        canceled = any(row.get('event_code') == '110111' and row.get('content_verified') for row in related)
        accepted = [row for row in history if row['state'] in REGISTERED]
        finals = [row for row in accepted if row['event'] != SCIENCE]
        first_final = min((_timestamp(row['registered_at']) for row in finals), default=None)
        remote_final = any(row.get('event_code') in EVENTS and row.get('event_code') != SCIENCE
                           and row.get('content_verified') for row in related)
        previous = history[-1] if history else {}
        elapsed = datetime.fromtimestamp(self.reception.clock(),timezone.utc)
        blocked = None
        actions = []
        if previous.get('state') in UNRESOLVED:
            if self.reception.clock()-previous['sent_at'] >= RETRY_INTERVAL:
                actions.append({'event':previous['event'],'retry':True,'sequence':previous['sequence']})
            else:
                blocked = 'Aguarde o retorno da transmissão antes de reenviar.'
        elif not authorized or canceled or not authorization:
            blocked = 'A nota está cancelada, denegada ou sem protocolo e data de autorização verificáveis.'
        else:
            for code in EVENTS:
                sequences = [row['sequence'] for row in accepted if row['event']==code]
                if code==SCIENCE and (sequences or finals or remote_final):
                    continue
                days = 10 if code==SCIENCE else 90
                if elapsed > authorization+timedelta(days=days):
                    continue
                if code != SCIENCE and first_final and elapsed > first_final+timedelta(days=30):
                    continue
                if code != SCIENCE and finals and finals[-1]['event']==code:
                    continue
                sequence = max(sequences,default=0)+1
                if sequence <= (1 if code==SCIENCE else 2):
                    actions.append({'event':code,'retry':False,'sequence':sequence})
            if not actions:
                blocked = 'O prazo de envio ou o limite de ocorrências foi atingido.'
        cfg = configuration(conn,cid,PROVIDER,self.reception.credentials,target['tax_id'])
        snapshot = digest([operation,history,cfg,complete,canceled,actions])
        visible = [{k:v for k,v in row.items() if k not in {'request_file_id','response_file_id','sent_at'}} for row in history]
        return {'establishment':target['tax_id'],'environment':environment,'access_key':key,'history':visible,
                'actions':actions,'complete_xml':complete,'blocked_reason':blocked,'revision':snapshot}, target, operation, history

    def status(self,cid,uid,receipt,nsu):
        with self.db.read(snapshot=True) as conn:
            return self._describe(conn,cid,uid,receipt,nsu)[0]

    def send(self,cid,uid,actor,receipt,nsu,payload):
        if set(payload) - {'event','revision','confirmed','justification','retry'} or payload.get('confirmed') is not True:
            raise DomainError('Confirme expressamente o evento e o estabelecimento.')
        code, retry = payload.get('event'), payload.get('retry',False)
        justification = payload.get('justification','')
        if not isinstance(code,str) or code not in EVENTS or type(retry) is not bool or not isinstance(justification,str):
            raise DomainError('Informe um evento de manifestação válido.')
        justification = justification.strip()
        if justification and (retry or code != NOT_PERFORMED):
            raise DomainError('A justificativa é aceita somente no envio original de Operação não Realizada.')
        if not retry and code==NOT_PERFORMED and (not 15<=len(justification)<=255 or any(ord(c)<32 for c in justification)):
            raise DomainError('Informe uma justificativa de 15 a 255 caracteres.')

        with self.db.read(snapshot=True) as conn:
            view,target,operation,_ = self._describe(conn,cid,uid,receipt,nsu)
            self._check_action(view,payload,code,retry)
        credential,_ = self.reception.local_identity(cid,target,PROVIDER,view['environment'])
        with self.db.transaction() as conn:
            view,target,operation,history = self._describe(conn,cid,uid,receipt,nsu)
            action = self._check_action(view,payload,code,retry)
            stamp = datetime.fromtimestamp(self.reception.clock(),timezone.utc)
            if retry:
                pending = history.pop()
                body = read_file(conn,cid,pending['request_file_id'])['content']
            else:
                lot = str(secrets.randbelow(10**15-1)+1)
                body = signed_request(credential,view['access_key'],view['establishment'],view['environment'],
                                      code,action['sequence'],lot,justification,stamp)
                file_id = store_file(self.db,conn,cid,stamp.year,'audit','manifestacao-enviada.xml',body,actor)
                pending = {'event':code,'access_key':view['access_key'],'environment':view['environment'],
                           'sequence':action['sequence'],'lot':lot,'request_file_id':file_id,
                           'justification':justification,'attempts':0}
            pending.update(state='sending',sent_at=self.reception.clock(),attempts=pending['attempts']+1)
            history.append(pending)
            self._save(conn,cid,operation,history)
            audit(conn,cid,actor,'send','nfe-manifestation',operation,{'event':code,'lot':pending['lot'],'retry':retry})
        reply = None
        try:
            reply = self.reception.transport.send(transport_plan(view['environment'],body),credential)
            result = read_reply(reply,pending)
        except (DomainError,ValueError,TypeError,AttributeError):
            result = {'state':'uncertain'}

        # Once an external request is sent, save its outcome even if the browser
        # changes fiscal context while waiting. The earlier transaction authorized it.
        request = request_context.set(None)
        try:
            with self.db.transaction() as conn:
                stored = self.reception._operation(conn,cid,SCOPE,operation)
                current = json.loads(stored['result_json'])
                if current[-1] != pending:
                    raise DomainError('O estado da manifestação mudou enquanto a SEFAZ respondia.',409,'manifestation_changed')
                raw = getattr(reply,'body',None)
                if isinstance(raw,bytes) and 0<len(raw)<=20*1024*1024:
                    result['response_file_id'] = store_file(self.db,conn,cid,stamp.year,'audit','manifestacao-retorno.xml',raw,actor)
                current[-1] = pending | result
                self._save(conn,cid,operation,current)
                audit(conn,cid,actor,'return','nfe-manifestation',operation,
                      {k:result[k] for k in ('state','status_code','protocol') if k in result}|{'lot':pending['lot']})
        finally:
            request_context.reset(request)
        return {k:v for k,v in result.items() if k!='response_file_id'}

    @staticmethod
    def _check_action(view,payload,code,retry):
        if payload.get('revision') == view['revision']:
            for action in view['actions']:
                if action['event'] == code and action['retry'] == retry:
                    return action
        raise DomainError('As condições do evento mudaram. Consulte o histórico e confirme novamente.',
                          409,'manifestation_changed')

    @staticmethod
    def _save(conn,cid,operation,history):
        conn.execute('''INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
                        VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,scope,key)
                        DO UPDATE SET result_json=excluded.result_json''',
                     (cid,SCOPE,operation,digest(operation),pack(history),now()))
