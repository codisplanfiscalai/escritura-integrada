"""Local reception -> one canonical import batch. No fiscal network is used."""
import base64
import io
import zipfile
from .core import DomainError, company_row, digest, iso_date, period
from .permissions import require
from .importers import MAX_ARCHIVE_MEMBERS, MAX_EXPANDED_BYTES
from .operational_settings import get_settings
from .reception_workspace import ReceptionWorkspace
from .reception_archive import select


def prepare(core,reception,cid,uid,actor,provider,payload):
    allowed={'period','environment','posting_date','documents','filters','target'}
    if not isinstance(payload,dict) or set(payload)-allowed or ('documents' in payload)==('filters' in payload):
        raise DomainError('Informe seleção ou filtros, ambiente, competência e data de escrituração.')
    competence=period(payload.get('period')); day=iso_date(payload.get('posting_date'),'Escrituração')
    if day[:7]!=competence: raise DomainError('Data de escrituração fora da competência selecionada.')
    environment=payload.get('environment');reception._spec(provider,environment)
    with core.db.read(snapshot=True) as conn:
        require(conn,uid,cid,'fiscal.imports','import')
        require(conn,uid,cid,'fiscal.documents','book')
        from .reception_configuration import target_company
        company=target_company(conn,cid,payload.get('target'))
        company_row_tax=company_row(conn,cid)['tax_id']
        config=get_settings(conn,cid)
        max_bytes=min(MAX_EXPANDED_BYTES,config['import_size_mb']*1024*1024) if config['limit_import_size'] else MAX_EXPANDED_BYTES
        ambiguous=set()
        if 'filters' in payload:
            f=payload['filters']
            if not isinstance(f,dict) or set(f)-{'query','direction','competence'}: raise DomainError('Filtros do acervo inválidos.')
            w=ReceptionWorkspace(core,reception)
            w.validate_filters(provider,environment,int(competence[:4]),f.get('query',''),0,f.get('direction',''),f.get('competence',''))
            # Acquisition year is not the XML's fiscal competence. Search all
            # local receipt years and apply the user's explicit XML filter.
            groups=w.archive(conn,cid,provider,environment,company['tax_id'])
            documents=[item for group in groups if (item:=select(group,None,f.get('query',''),f.get('direction',''),f.get('competence',''))) is not None]
            ambiguous={(d['receipt_key'],d['nsu']) for d in documents if d.get('versions_pending_review')}
            documents=[{'receipt_key':d['receipt_key'],'nsu':d['nsu']} for d in documents]
        else: documents=payload['documents']
    if not isinstance(documents,list) or not documents:
        raise DomainError('Selecione documentos ou ajuste os filtros do acervo.')
    files={}; seen=set(); sources=[]; pending=[]; batches=[]; size=22

    def flush():
        if not files: return
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as archive:
            for name,raw in sorted(files.items()):
                archive.writestr(zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0)),raw)
        raw=stream.getvalue()
        batch=core.preview_import(cid,{'filename':'recepcao-'+provider+'-'+digest(raw)[:20]+'.zip',
            'period':competence,'options':{'posting_date':day,'reception_provider':provider,
            'reception_environment':environment,'service_establishment':company['tax_id']},
            'content_base64':base64.b64encode(raw).decode()},actor,service_origin=None)
        batches.append({'import_id':batch['id'],'documents':len(files),'batch':batch if not batches else None})
        files.clear()

    for row in documents:
        if not isinstance(row,dict) or set(row)-{'receipt_key','nsu'}: raise DomainError('Seleção de documento inválida.')
        key=row.get('receipt_key');metadata,raw=reception.document(cid,key,row.get('nsu'),uid)
        receipt=reception.receipt(cid,key,uid)
        if receipt.get('provider')!=provider or receipt.get('environment')!=environment or (receipt.get('target_tax_id') or company_row_tax)!=company['tax_id']:
            raise DomainError('Documento de outro serviço, ambiente ou inscrição.',409,'reception_source_mismatch')
        reason=''
        if (key,metadata['nsu']) in ambiguous: reason='Confira as diferentes versões e selecione o original.'
        elif metadata.get('document_type')!='NFSE' and metadata.get('kind')!='full_xml':
            reason='Resumo ou evento. Aguarda XML completo por meio autorizado.'
        sha=digest(raw);name='documento-'+sha+'.xml'
        entry_size=len(raw)+76+2*len(name)
        if entry_size+22>max_bytes: reason='O XML excede o limite configurado para o pacote desta empresa.'
        if reason:
            pending.append(dict(row,reason=reason));continue
        if sha in seen: continue
        if files and (len(files)>=MAX_ARCHIVE_MEMBERS or size+entry_size>max_bytes): flush();size=22
        seen.add(sha);files[name]=raw;size+=entry_size
        sources.append({'receipt_key':key,'nsu':metadata['nsu'],'sha256':sha})
    flush()
    if not batches:
        raise DomainError(pending[0]['reason'] if pending else 'Nenhum XML completo na seleção.',409,'reception_not_full_xml')
    first=batches[0]
    services=[]
    if provider=='nfse_adn':
        from .service_register import collect
        refs={s['receipt_key']+':'+s['nsu'] for s in sources}
        with core.db.read(snapshot=True) as conn:
            services=[r for r in collect(core,conn,cid) if any(s.get('channel')=='adn' and s.get('reference') in refs for s in r['sources'])]
    return {'services':services,'import_id':first['import_id'],'period':competence,'documents':len(seen),'sources':sources,
            'batch':first['batch'],'imports':[{k:v for k,v in b.items() if k!='batch'} for b in batches],'pending':pending}
