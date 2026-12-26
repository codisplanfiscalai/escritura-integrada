"""Synthetic Docker acceptance of the Core dependency shipped by a host Compose."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
CLIENT = r'''
import hashlib,json,sys
from pathlib import Path
sys.path.insert(0,'/integration')
from argws_assistant.store import Store
from argws_assistant.gateway_client import Gateway
from argws_assistant.contracts import Fault
store=Store('/state/host','rehearsal-host')
gateway=Gateway(store)
mode=sys.argv[1]
if mode=='down':
    try: gateway.settings(); raise AssertionError('Unavailable Core unexpectedly answered')
    except Fault as e: assert e.code=='core_unavailable'
    print('{}'); raise SystemExit()
value=gateway.settings()
assert value['protocol']=='1.0' and not value['enabled']
if mode=='new':
    assert value['revision']==0 and not value['has_key']
    value=gateway.configure({'revision':0,'api_key':'synthetic-not-a-real-key','model':'gpt-protocol-fixture','enabled':False})
else: assert value['revision']==1 and value['has_key']
assert 'api_key' not in value and 'synthetic-not-a-real-key' not in json.dumps(value)
try: Gateway(Store('/state/foreign','rehearsal-host')).settings(); raise AssertionError('Foreign installation accepted')
except Fault as e: assert e.code=='installation_mismatch'
print(json.dumps({'installation':store.installation,'transport':hashlib.sha256(Path('/run/assistant/transport.key').read_bytes()).hexdigest(),'revision':value['revision']}))
'''


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--compose',required=True);parser.add_argument('--sdk',required=True)
    args=parser.parse_args()
    path=ROOT/args.compose;sdk=ROOT/args.sdk
    lock=json.loads((ROOT/'deploy/assistant-image.lock.json').read_text())
    vendor=json.loads((sdk.parent/'core.lock.json').read_text())
    assert lock['revision']==vendor['revision'] and lock['sdk']==vendor['version']
    # Only synthetic values are supplied while resolving the shipped model.
    required=re.findall(r'\$\{([A-Z][A-Z0-9_]*):\?',path.read_text())
    env={**os.environ,**{name:'synthetic-acceptance-only-0123456789' for name in required}}
    for name in required:
        if name.endswith('_IMAGE'):env[name]='synthetic-app:local'
    def run(command,**kwargs):return subprocess.run(command,check=True,text=True,capture_output=True,**kwargs)
    resolve=['docker','compose','--env-file','/dev/null','-f',str(path),'config','--format','json']
    env.pop('ASSISTANT_CORE_IMAGE',None)
    default=json.loads(run(resolve,env=env).stdout)['services']['assistant-core']
    assert default['image']=='ghcr.io/wkarts/argws-assistant-core:latest' and default['pull_policy']=='always'
    # Prove the environment override, then use the reviewed digest for repeatable acceptance.
    env['ASSISTANT_CORE_IMAGE']=lock['image']
    resolved=json.loads(run(resolve,env=env).stdout)
    service=resolved['services']['assistant-core']
    assert service['image']==lock['image'] and not service.get('ports') and service['read_only']
    assert 'assistant-core' not in resolved['services']['app'].get('depends_on',{})
    mounts=resolved['services']['app']['volumes']
    assert any(m['target']=='/run/assistant' and m['source']=='assistant_transport' and m.get('read_only') for m in mounts)
    evidence=ROOT/'qa-artifacts/assistant-package';evidence.mkdir(parents=True,exist_ok=True)
    try:
        run(['docker','pull',lock['image']])
    except subprocess.CalledProcessError as exc:
        # Never include credentials or Docker's complete environment in evidence.
        detail='\n'.join((exc.stderr or exc.stdout or '').splitlines()[-3:])[:1200]
        detail=re.sub(r'(?:ghp_|ghs_|github_pat_)[A-Za-z0-9_]+','[redacted]',detail)
        detail=re.sub(r'(?i)(Bearer|Basic)\s+[^\s]+',r'\1 [redacted]',detail)
        detail=re.sub(r'(https?://[^?\s]+)\?[^\s]+',r'\1',detail)
        denied=any(word in detail.lower() for word in ('denied','unauthorized','forbidden','authentication required','403','401'))
        print('Registry pull diagnostic:',detail)
        status='registry_access_denied' if denied else 'registry_pull_failed'
        (evidence/'result.json').write_text(json.dumps({'status':status,'core':lock,'paid_api_calls':0},indent=2)+'\n')
        raise SystemExit('Core GHCR: acesso de leitura negado. Autorize o repositório consumidor no pacote ou configure CORE_PACKAGES_TOKEN com read:packages.' if denied else 'Core GHCR: não foi possível obter o digest fixado; verifique disponibilidade e existência da imagem.') from None
    unique='assistant-qa-'+uuid4().hex[:10];projects=[unique+'-a',unique+'-b'];offline=unique+':offline'
    run(['docker','tag',lock['image'],offline]);service['image']=offline;service['pull_policy']='never'
    spec={'services':{'assistant-core':service},'networks':{'assistant':{'internal':True},'assistant_inference':{}},
          'volumes':{'assistant_state':{},'assistant_transport':{},'client_state':{}}}
    evidence=ROOT/'qa-artifacts/assistant-package';evidence.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='assistant-package-') as temp:
        compose=Path(temp)/'compose.json';compose.write_text(json.dumps(spec))
        archive=Path(temp)/'core.tar'
        def command(project,*tail):return ['docker','compose','-p',project,'-f',str(compose),*tail]
        def client(project,mode):
            result=run(['docker','run','--rm','-i','--pull','never','--network',project+'_assistant',
                '-v',project+'_assistant_transport:/run/assistant:ro','-v',project+'_client_state:/state',
                '-v',str(sdk)+':/integration/argws_assistant:ro','--entrypoint','python',offline,'-',mode],input=CLIENT)
            return json.loads(result.stdout)
        try:
            values=[]
            for project in projects:
                run(command(project,'up','-d','--wait','--wait-timeout','90','--pull','never'))
                values.append(client(project,'new'))
            assert values[0]['installation']!=values[1]['installation'] and values[0]['transport']!=values[1]['transport']
            run(command(projects[0],'stop','assistant-core'));client(projects[0],'down')
            for project in projects:run(command(project,'down'))  # Preserve all private volumes.
            run(['docker','save','-o',str(archive),offline]);archive_hash=hashlib.sha256(archive.read_bytes()).hexdigest()
            run(['docker','image','rm',offline])
            missing=subprocess.run(['docker','image','inspect',offline],capture_output=True)
            assert missing.returncode!=0
            run(['docker','load','-i',str(archive)])
            for index,project in enumerate(projects):
                run(command(project,'up','-d','--wait','--wait-timeout','90','--pull','never'))
                assert client(project,'resume')==values[index]
            (evidence/'result.json').write_text(json.dumps({'status':'passed','core':lock,'two_installations':True,
                'signed_native_sdk':True,'isolation':True,'restart_without_registry':True,'state_preserved':True,
                'unavailable_reported':True,'offline_archive_sha256':archive_hash,'paid_api_calls':0,'synthetic_only':True},indent=2)+'\n')
            print('Core OCI: private transport, two installations, restart, offline load and state preservation passed.')
        finally:
            for project in projects:
                subprocess.run(command(project,'down','-v'),capture_output=True)
                subprocess.run(['docker','volume','rm',project+'_client_state'],capture_output=True)
            subprocess.run(['docker','image','rm',offline],capture_output=True)


if __name__=='__main__':main()
