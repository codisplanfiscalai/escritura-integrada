"""Exercise the first-access wizard provisioner and DPAPI on Windows."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

TOKEN = 'synthetic-installer-binding-token'
CNPJ = '11222333000181'


class BindingAPI(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/integrations/v1/sync/binding' or self.headers.get('Authorization') != f'Bearer {TOKEN}':
            self.send_error(401)
            return
        result = json.dumps({'company_id':1,'establishment':CNPJ,'company_name':'Empresa sintética',
                             'installation_id':'fixture-windows-setup','local_analytics':False,'policy_ttl':60}).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(result)))
        self.end_headers()
        self.wfile.write(result)

    def log_message(self, *_args):
        pass


def certificate(root):
    ca_key = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Escritura Sync test CA')])
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = datetime.now(timezone.utc)

    def issue(subject, issuer, public_key, is_ca):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public_key)
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
                .not_valid_after(now + timedelta(hours=1))
                .add_extension(x509.BasicConstraints(ca=is_ca, path_length=0 if is_ca else None), critical=True))

    ca = issue(ca_name, ca_name, ca_key.public_key(), True).sign(ca_key, hashes.SHA256())
    cert = (issue(name, ca_name, key.public_key(), False)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    key_path, cert_path, ca_path = root / 'key.pem', root / 'cert.pem', root / 'ca.pem'
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert_path, key_path)
    return ctx, ca_path


def run(executable, visual_directory=None):
    with TemporaryDirectory() as directory, ThreadingHTTPServer(('127.0.0.1',0),BindingAPI) as server:
        root = Path(directory)
        profile, folder = root/'perfil', root/'arquivos'
        folder.mkdir()
        tls, ca = certificate(root)
        server.socket = tls.wrap_socket(server.socket,server_side=True)
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        environment = dict(os.environ, ESCRITURA_SYNC_DATA_DIR=str(profile), ESCRITURA_SYNC_CA_FILE=str(ca))
        config = {'url':f'https://localhost:{server.server_port}','est':CNPJ,'token':TOKEN,'dirs':[str(folder)]}

        def invoke(action, **overrides):
            return subprocess.run([str(executable),'--installer-bind'],env=environment,text=True,encoding='utf-8',
                input=json.dumps({'action':action,'config':config|overrides}),capture_output=True,timeout=70)

        try:
            expected_version = (Path(__file__).resolve().parents[1] / 'VERSION').read_text().strip()
            status = subprocess.run([str(executable), '--status'], env=environment, check=True,
                                    capture_output=True, encoding='utf-8', timeout=70)
            assert json.loads(status.stdout)['version'] == expected_version
            assert invoke('verify',est='11222333000262').returncode != 0
            assert invoke('verify',token='invalid-token').returncode != 0
            preview=invoke('verify')
            assert preview.returncode == 0, preview.stderr
            assert json.loads(preview.stdout)['establishment']==CNPJ
            installed=invoke('commit')
            assert installed.returncode == 0, installed.stderr
            assert invoke('commit').returncode != 0
            assert TOKEN not in preview.stdout + installed.stdout + installed.stderr
            db = profile/'fila.db'
            with closing(sqlite3.connect(db)) as connection, connection:
                stored, files = connection.execute('SELECT token,dirs FROM binding').fetchone()
                assert stored.startswith('dpapi:v1:') and TOKEN not in stored
                assert Path(json.loads(files)[0]).is_dir()
                # Simulate an older deployed profile when the new binary opens it.
                connection.execute('UPDATE binding SET token=?',(TOKEN,))
                connection.execute("INSERT INTO queue(sha,name,raw) VALUES('fixture','original.xml',x'3c783e')")
            subprocess.run([str(executable),'--health'],env=environment,check=True,timeout=70)
            with closing(sqlite3.connect(db)) as connection, connection:
                migrated=connection.execute('SELECT token FROM binding').fetchone()[0]
                assert migrated.startswith('dpapi:v1:') and TOKEN not in migrated
                assert connection.execute('SELECT raw FROM queue').fetchone()[0]==b'<x>'
            print('Vínculo novo, CNPJ/token inválidos, DPAPI, migração do vínculo anterior e preservação da fila.')
            if visual_directory:
                assert sys.platform == 'win32'
                assist = Path(__file__).with_name('probe-windows-visual.ps1')
                visual_environment = dict(environment, ESCRITURA_SYNC_DATA_DIR=str(root/'perfil-assistente'),
                                          SYNC_VISUAL_URL=config['url'], SYNC_VISUAL_TOKEN=TOKEN,
                                          SYNC_VISUAL_CNPJ=CNPJ, SYNC_VISUAL_FOLDER=str(folder))
                subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(assist),
                                '-Executable',str(executable),'-OutputDirectory',str(visual_directory)],
                               env=visual_environment,check=True,timeout=110)
                with closing(sqlite3.connect(root/'perfil-assistente'/'fila.db')) as connection:
                    saved = connection.execute('SELECT est,token,dirs FROM binding').fetchone()
                    assert saved and saved[0] == CNPJ and saved[1].startswith('dpapi:v1:')
                    configured_folders = json.loads(saved[2])
                    assert len(configured_folders) == 1
                    # Rust canonicalizes to the extended Windows path form. Compare
                    # filesystem identity so equivalent aliases name the same folder.
                    assert folder.samefile(configured_folders[0])
                print('Assistente visual configurou o vínculo com confirmação real da janela.')
        finally:
            server.shutdown()
            thread.join(timeout=5)


if __name__=='__main__':
    run(Path(sys.argv[1]), Path(sys.argv[2]).resolve() if len(sys.argv)>2 else None)
