"""Janela nativa e processos do pacote instalado. Usa apenas o perfil temporário do teste."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def until(fn, label, seconds=50):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        value = fn()
        if value:
            return value
        time.sleep(.25)
    raise RuntimeError(label)


def capture(path):
    from PIL import ImageGrab
    path.parent.mkdir(parents=True, exist_ok=True)
    time.sleep(1)
    if sys.platform == 'darwin':
        subprocess.run(['/usr/sbin/screencapture', '-x', str(path)], check=True)
    else:
        ImageGrab.grab().save(path)


class Receiver:
    """Contrato sintético local. O primeiro POST fica gravado e perde a resposta."""
    def __init__(self):
        self.receiving = threading.Event()
        self.cut = threading.Event()
        self.online = threading.Event()
        self.documents = {}
        self.attempts = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, payload):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if self.headers.get('Authorization') != 'Bearer fixture':
                    self.send_error(403)
                    return
                body = self.rfile.read(int(self.headers['Content-Length']))
                sha = hashlib.sha256(body).hexdigest()
                owner.attempts.append(sha)
                receipt = dict(protocol=sha[:32], sha256=sha, company_id=1,
                               establishment='12345678000195', env='piloto-producao-restrita')
                if not owner.receiving.is_set():
                    owner.documents[sha] = receipt
                    owner.receiving.set()
                    owner.cut.wait(timeout=40)
                    self.close_connection = True
                elif not owner.online.is_set():
                    self.send_error(503)
                else:
                    self.reply(202, owner.documents.setdefault(sha, receipt))

            def do_GET(self):
                protocol = self.path.rsplit('/', 1)[-1]
                receipt = next((r for r in owner.documents.values() if r['protocol'] == protocol), None)
                if not receipt:
                    self.send_error(404)
                    return
                self.reply(200, {**receipt, 'sha': receipt['sha256'], 'state': 'concluido',
                                 'files': [dict(state='disponivel', detail='')]})

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def close(self):
        self.cut.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def main():
    exe = shutil.which(sys.argv[1]) or sys.argv[1]
    screenshot = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        env = dict(os.environ, ESCRITURA_SYNC_DATA_DIR=str(root / 'profile'))
        children = []
        receiver = Receiver()

        def run(*args):
            return subprocess.run([exe, *args], env=env, capture_output=True, timeout=14)

        def start(*args):
            with (root / 'processos.log').open('ab') as log:
                p = subprocess.Popen([exe, *args], env=env, stdout=log, stderr=log)
            children.append(p)
            return p

        def status():
            r = run('--status')
            r.check_returncode()
            return json.loads(r.stdout)

        def panel():
            return status().get('panel') or {}

        try:
            group = [start() for _ in range(4)]
            # Aguarde o primeiro processo sem abrir a base pela CLI durante a criação.
            until(lambda: (root/'profile/fila.db').exists(), 'Perfil novo não foi inicializado')
            until(lambda: panel().get('ui_ready'), 'Vue não iniciou na janela nativa')
            pid=panel()['pid']
            until(lambda: sum(p.poll() is None for p in group)==1, 'A corrida de abertura criou várias interfaces')
            source = root / 'XML'
            source.mkdir()
            originals = {
                'entrada-exemplo.xml': b'<NFe><infNFe><ide><mod>55</mod></ide></infNFe></NFe>',
                'cancelamento-exemplo.xml': b'<procEventoNFe><evento><tpEvento>110111</tpEvento></evento></procEventoNFe>',
            }
            for filename,body in originals.items():
                path=source/filename
                path.write_bytes(body)
                os.utime(path,(time.time()-5,time.time()-5))
            with closing(sqlite3.connect(root/'profile/fila.db')) as db:
                db.execute("INSERT INTO binding VALUES(1,?,1,?,?,?,?)",
                           (receiver.url, '12345678000195', 'fixture', json.dumps([str(source)]), 'piloto-producao-restrita'))
                db.commit()
            (root/'profile/sync.request').touch()
            assert receiver.receiving.wait(timeout=30), 'Monitor não iniciou o envio na pasta autorizada'
            assert [p.pid for p in group if p.poll() is None] == [pid]
            assert all(p.returncode in (0,None) for p in group)
            worker=until(lambda: status()['worker_pid'], 'Monitor ausente')
            assert run('--worker').returncode == 75
            run('--session-service').check_returncode()
            before=panel()['activations']
            run('--hide-panel').check_returncode()
            until(lambda: panel().get('visible') is False, 'A bandeja não ocultou a janela')
            run().check_returncode()
            until(lambda: panel().get('visible') and panel()['activations']>before, 'A segunda abertura não restaurou a janela')
            assert panel()['pid']==pid and status()['worker_pid']==worker
            # A segunda janela foi bloqueada com um POST ainda em curso.
            receiver.cut.set()
            until(lambda: status()['counts']['error']>0, 'Resposta perdida não permaneceu na fila')
            native=start('--service')
            until(lambda: status()['worker_pid'] not in (0,worker), 'Serviço nativo não assumiu a fila')
            worker=status()['worker_pid']
            run('--service').check_returncode()
            run('--session-service').check_returncode()
            assert run('--worker').returncode==75
            owner=next(p for p in group if p.pid==pid)
            owner.kill(); owner.wait(timeout=12)
            reopened=start()
            def ready_after_crash():
                current = panel()
                if reopened.poll() is not None:
                    raise RuntimeError(f'Reabertura encerrou com código {reopened.returncode}')
                return current.get('pid') == reopened.pid and current.get('ui_ready')
            try:
                until(ready_after_crash, 'Não recuperou a janela após término anormal')
            except RuntimeError as error:
                output = (root / 'processos.log').read_bytes()[-2400:].decode(errors='replace')
                raise RuntimeError(f'{error}; esperado={reopened.pid}, painel={panel()}. {output}') from error
            assert status()['worker_pid']==worker and status()['counts']['total']==2 and status()['counts']['delivered']==0
            run('--close-panel').check_returncode()
            reopened.wait(timeout=12)
            beat=status()['heartbeat']
            until(lambda: status()['heartbeat']>beat, 'Monitor parou ao fechar o painel')
            assert status()['worker_pid']==worker and native.poll() is None
            os.kill(worker,signal.SIGTERM)
            until(lambda: status()['worker_pid'] not in (0,worker), 'O supervisor não recuperou o worker interrompido')
            assert run('--worker').returncode==75
            receiver.online.set()
            (root/'profile/sync.request').touch()
            until(lambda: status()['counts']['delivered']==2, 'Não retomou os XMLs com a interface fechada', seconds=100)
            assert len(receiver.documents)==2 and len(receiver.attempts)>=3
            with closing(sqlite3.connect(root/'profile/fila.db')) as evidence:
                assert evidence.execute('SELECT count(DISTINCT receipt) FROM queue').fetchone()[0]==2
            assert all((source/name).read_bytes()==body for name,body in originals.items())
            if screenshot:
                credentials={"login":"operador","password":"Senha-ficticia-de-aceite-93!"}
                subprocess.run([exe,'--create-admin'],input=json.dumps(credentials).encode(),env=env,check=True)
                final_panel=start()
                until(lambda: panel().get('pid')==final_panel.pid and panel().get('ui_ready'), 'Painel de evidência indisponível')
                time.sleep(1.5)
                capture(screenshot.with_name('login.png'))
                if sys.platform == 'linux':
                    subprocess.run(['xdotool','type','operador'],check=True)
                    subprocess.run(['xdotool','key','Tab'],check=True)
                    subprocess.run(['xdotool','type',credentials["password"]],check=True)
                    subprocess.run(['xdotool','key','Return'],check=True)
                    def authenticated():
                        with closing(sqlite3.connect(root/'profile/escritura-sync.db')) as proof:
                            return proof.execute("SELECT 1 FROM usuarios WHERE login='operador' AND ultimo_login_em IS NOT NULL").fetchone()
                    until(authenticated,'Login na janela instalada não foi aceito')
                    time.sleep(1)
                    capture(screenshot)
                if sys.platform == 'linux':
                    # Navegação pela busca do template na janela WebKit instalada.
                    for label, target in [('Fila e hist','fila'), ('Perfis de usu','perfis'), ('/sistema','parametros')]:
                        subprocess.run(['xdotool','key','ctrl+k'],check=True)
                        time.sleep(.25)
                        subprocess.run(['xdotool','key','ctrl+a'],check=True)
                        subprocess.run(['xdotool','type',label],check=True)
                        time.sleep(.3)
                        subprocess.run(['xdotool','key','Return'],check=True)
                        time.sleep(.8)
                        capture(screenshot.with_name(target+'.png'))
                run('--close-panel').check_returncode();final_panel.wait(timeout=15)
            print('Instalação nativa: corrida em perfil novo, segunda abertura durante POST, serviço, queda da janela e do worker, dois XMLs entregues uma vez após perda de recibo.')
        finally:
            receiver.close()
            for child in reversed(children):
                if child.poll() is None:
                    child.kill();child.wait(timeout=12)
            try:
                pid=status()['worker_pid']
                if pid: os.kill(pid,signal.SIGTERM)
            except (OSError,subprocess.SubprocessError): pass
            time.sleep(.5)


if __name__=='__main__':
    main()
