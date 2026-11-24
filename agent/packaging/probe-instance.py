"""Janela nativa e processos do pacote instalado. Usa apenas o perfil temporário do teste."""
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


def main():
    exe = shutil.which(sys.argv[1]) or sys.argv[1]
    screenshot = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        env = dict(os.environ, ESCRITURA_SYNC_DATA_DIR=str(root / 'profile'))
        children = []

        def run(*args):
            return subprocess.run([exe, *args], env=env, capture_output=True, timeout=14)

        def start(*args):
            p = subprocess.Popen([exe, *args], env=env)
            children.append(p)
            return p

        def status():
            r = run('--status')
            r.check_returncode()
            return json.loads(r.stdout)

        def panel():
            return status().get('panel') or {}

        run('--health').check_returncode()
        source = root / 'XML'; source.mkdir()
        with sqlite3.connect(root/'profile/fila.db') as db:
            db.execute("INSERT INTO binding VALUES(1,?,1,?,?,?,?)", ('https://127.0.0.1:1', '12345678000195', 'fixture', json.dumps([str(source)]), 'piloto-producao-restrita'))
            db.execute("UPDATE runtime SET paused=1")
            for filename in ['entrada-exemplo.xml','evento-exemplo.xml']:
                body=('<exemplo>'+filename+'</exemplo>').encode()
                db.execute("INSERT INTO queue(sha,name,raw) VALUES(?,?,?)",(hashlib.sha256(body).hexdigest(),filename,body))
        try:
            group = [start() for _ in range(4)]
            until(lambda: panel().get('ui_ready'), 'Vue não iniciou na janela nativa')
            pid=panel()['pid']
            until(lambda: sum(p.poll() is None for p in group)==1, 'A corrida de abertura criou várias interfaces')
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
            if screenshot: capture(screenshot)
            native=start('--service')
            until(lambda: status()['worker_pid'] not in (0,worker), 'Serviço nativo não assumiu a fila')
            worker=status()['worker_pid']
            run('--service').check_returncode()
            run('--session-service').check_returncode()
            assert run('--worker').returncode==75
            owner=next(p for p in group if p.pid==pid)
            owner.kill(); owner.wait(timeout=12)
            reopened=start()
            until(lambda: panel().get('pid')==reopened.pid and panel().get('ui_ready'), 'Não recuperou a janela após término anormal')
            assert status()['worker_pid']==worker and status()['counts']['pending']==2
            run('--close-panel').check_returncode()
            reopened.wait(timeout=12)
            beat=status()['heartbeat']
            until(lambda: status()['heartbeat']>beat, 'Monitor parou ao fechar o painel')
            assert status()['worker_pid']==worker and native.poll() is None
            print('Instalação nativa: quatro aberturas, restauração, exclusão mútua, serviço, queda da interface e fila pendente confirmados.')
        finally:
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
