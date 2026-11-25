"""Real Compose acceptance: a root-owned bind is prepared before API import."""
import copy
import json
import os
from pathlib import Path
import tempfile
import uuid

from image_tools import ROOT, run


def smoke(image):
    project = 'app-data-probe-' + uuid.uuid4().hex[:12]
    template = json.loads((ROOT/'deploy/develop/compose.yaml').read_text())
    with tempfile.TemporaryDirectory(prefix=project+'-') as temporary:
        root = Path(temporary)
        compose = ['docker','compose','-p',project,'-f',root/'compose.json']
        helper = ['docker','run','--rm','--pull','never','--network','none','--read-only',
                  '--user','0:0','--cap-drop','ALL','--cap-add','CHOWN','--cap-add','FOWNER',
                  '--cap-add','DAC_OVERRIDE','--security-opt','no-new-privileges:true',
                  '--mount','type=bind,src='+str(root)+',dst=/fixture',
                  '--entrypoint','python',image,'-c']
        seed = """
import os
from pathlib import Path
data=Path('/fixture/data'); data.mkdir(mode=0o700)
queue=data/'backup-control'; queue.mkdir(mode=0o700)
(queue/'work').mkdir(mode=0o700)
(queue/'history.bin').write_bytes(b'previous-backup\\x00\\xff')
(queue/'history.bin').chmod(0o600)
assert data.stat().st_uid == queue.stat().st_uid == 0
outside=Path('/fixture/postgres-do-not-touch'); outside.write_bytes(b'preserved')
outside.chmod(0o640)
"""
        probe = """
import os,stat
from pathlib import Path
assert os.getuid() == os.getgid() == 10001
from app.api import app
data=Path('/data'); queue=data/'backup-control'
assert (queue/'history.bin').read_bytes() == b'previous-backup\\x00\\xff'
for p in (data,queue,queue/'work',queue/'restores'):
 assert p.stat().st_uid == p.stat().st_gid == 10001
 assert stat.S_IMODE(p.stat().st_mode) == 0o700
assert (queue/'state.sqlite3').stat().st_uid == 10001
assert app.state.core.db.backend == 'sqlite'
print('API e fila de backups acessíveis como 10001:10001')
"""
        mount = {'type':'bind','source':str(root/'data'),'target':'/data','bind':{'create_host_path':False}}
        initializer = copy.deepcopy(template['services']['app-data-init'])
        initializer.update(image=image, pull_policy='never', volumes=[mount])
        application = {'image':image,'pull_policy':'never','user':'10001:10001',
                       'entrypoint':['python','-c',probe], 'environment':{
                           'ESCRITURA_DATA_DIR':'/data','ESCRITURA_DATABASE_BACKEND':'sqlite','ESCRITURA_DEMO':'0'},
                       'volumes':[mount], 'network_mode':'none','read_only':True,
                       'cap_drop':['ALL'],'security_opt':['no-new-privileges:true'],
                       'tmpfs':['/tmp:rw,noexec,nosuid,size=64m'], 'restart':'no','healthcheck':{'disable':True},
                       'depends_on':{'app-data-init':copy.deepcopy(template['services']['app']['depends_on']['app-data-init'])}}
        (root/'compose.json').write_text(json.dumps({'services':{'app-data-init':initializer,'app':application}}))
        try:
            run([*helper,seed])
            for _ in range(2):
                run([*compose,'up','-d','--pull','never','--force-recreate','app'])
                container = run([*compose,'ps','-a','-q','app'],capture=True).stdout.strip()
                if run(['docker','wait',container],capture=True).stdout.strip() != '0':
                    run(['docker','logs',container])
                    raise RuntimeError('A API não iniciou sobre o bind preparado automaticamente.')
                ready = run([*compose,'ps','-q','app-data-init'],capture=True).stdout.strip()
                state = run(['docker','inspect','--format','{{.State.Status}}/{{.State.Health.Status}}',ready],capture=True)
                assert state.stdout.strip() == 'running/healthy'
                status = run(['docker','exec',ready,'cat','/proc/1/status'],capture=True).stdout.splitlines()
                assert next(line for line in status if line.startswith('Uid:')).split()[1:] == ['10001'] * 4
                assert int(next(line for line in status if line.startswith('CapEff:')).split()[1], 16) == 0
            run([*helper,"from pathlib import Path; import stat; p=Path('/fixture/postgres-do-not-touch'); assert p.read_bytes()==b'preserved'; assert p.stat().st_uid==0; assert stat.S_IMODE(p.stat().st_mode)==0o640"])
        finally:
            try:
                run([*compose,'down','--volumes','--remove-orphans'],check=False)
            finally:
                # Return only this UUID fixture to the runner for TemporaryDirectory cleanup.
                cleanup = "import os; uid,gid="+str((os.getuid(),os.getgid()))+"\nfor parent,dirs,files in os.walk('/fixture'):\n for name in dirs+files: os.chown(os.path.join(parent,name),uid,gid,follow_symlinks=False)"
                run([*helper,cleanup])
    return ['Compose: bind root:root 0700 e fila existente preparados automaticamente; API 10001:10001, recriação e bytes preservados']
