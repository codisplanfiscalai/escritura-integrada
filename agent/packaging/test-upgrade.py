"""Teste Linux isolado do supervisor, rollback e retomada da fila perante um receptor HTTP sintético."""

import tomllib, base64, hashlib, json, os, signal, sqlite3, subprocess, sys, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def wait(check):
    for _ in range(160):
        value = check()
        if value:
            return value
        time.sleep(0.25)
    raise RuntimeError("Tempo de teste excedido")


def main():
    if sys.platform != "linux":
        raise SystemExit("Exige Linux.")
    key = Ed25519PrivateKey.generate()
    b64 = lambda b: base64.b64encode(b).decode()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        env = dict(
            os.environ,
            XDG_DATA_HOME=directory,
            ESCRITURA_AGENT_UPDATE_PUBLIC_KEY="",
        )
        subprocess.run(["cargo", "build", "--locked"], cwd=root / "src-tauri", env=env, check=True)
        exe = Path(env.get("CARGO_TARGET_DIR", root / "src-tauri/target")) / "debug/escritura-sync"
        version = tomllib.loads((root / "src-tauri/Cargo.toml").read_text())["package"]["version"]
        major_minor, patch = version.rsplit(".", 1)
        next_version = lambda n: f"{major_minor}.{int(patch)+n}"
        subprocess.run([exe, "--health"], env=env, check=True)
        credentials=json.dumps({"login":"operador","password":"Senha-ficticia-atualizacao-93!"}).encode()
        subprocess.run([exe,"--create-admin"],input=credentials,env=env,check=True)
        public = key.public_key().public_bytes_raw()
        keyfile = folder / "distribuidor.pub"
        keyfile.write_text(b64(public))
        fingerprint = hashlib.sha256(public).hexdigest()
        enroll = [exe, "--trust-update-key", keyfile]
        assert subprocess.run(enroll + ["0" * 64], input=credentials, env=env).returncode != 0
        subprocess.run(enroll + [fingerprint], input=credentials,env=env, check=True)
        other = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        keyfile.write_text(b64(other))
        assert subprocess.run(enroll + [hashlib.sha256(other).hexdigest()],input=credentials, env=env).returncode != 0
        raw = b"<teste/>"
        sha = hashlib.sha256(raw).hexdigest()
        inbox = folder / "xml-pendentes"
        inbox.mkdir()
        original = inbox / "nota.xml"
        original.write_bytes(raw)
        os.utime(original,(time.time()-10,time.time()-10))
        dirs = json.dumps([str(inbox)])
        cnpj = "12345678000195"
        accepted = []
        ready = threading.Event()

        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if body != raw:
                    self.send_error(400)
                    return
                if not ready.is_set():
                    self.send_error(503)
                    return
                accepted.append(body)
                self.send_response(202)
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        dict(
                            protocol="a" * 32,
                            env="beta-producao",
                            company_id=1,
                            establishment=cnpj,
                            sha256=sha,
                        )
                    ).encode()
                )

        server = HTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        db = sqlite3.connect(folder / "EscrituraSync/fila.db", isolation_level=None)
        db.execute(
            "INSERT INTO binding VALUES(1,?,1,?,'fixture',?,'beta-producao')",
            (f"http://127.0.0.1:{server.server_port}", cnpj, dirs),
        )
        db.execute("INSERT INTO queue(sha,name,raw) VALUES(?,'nota.xml',?)", (sha, raw))
        proc = subprocess.Popen([exe, "--service"], env=env, start_new_session=True)
        try:
            wait(lambda: db.execute("SELECT tries FROM queue").fetchone()[0])
            # Payload de teste com health positivo e falha de inicialização do processo.
            bad = folder / "bad"
            bad.write_text('#!/bin/sh\n[ "$1" = "--health" ]\n')

            def stage(path, ver):
                m = json.dumps(
                    dict(
                        version=ver,
                        platform="linux-x86_64",
                        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    )
                )
                mf = folder / "manifest"
                mf.write_text(
                    json.dumps(dict(manifest=m, signature=b64(key.sign(m.encode()))))
                )
                subprocess.run([exe, "--update", path, mf], input=credentials, check=True, env=env)

            stage(bad, next_version(1))
            wait(
                lambda: (
                    db.execute("SELECT version FROM agent_version").fetchone()[0]
                    == version
                )
            )
            assert db.execute("SELECT raw FROM queue").fetchone()[0] == raw
            stage(exe, next_version(2))
            ready.set()
            db.execute("UPDATE queue SET next=0")
            wait(lambda: db.execute("SELECT receipt FROM queue").fetchone()[0])
            assert (
                accepted == [raw]
                and db.execute("SELECT count(*) FROM binding").fetchone()[0] == 1
            )
            assert original.read_bytes() == raw
            assert db.execute("SELECT est,token,dirs FROM binding").fetchone() == (cnpj,"fixture",dirs)
            assert db.execute("SELECT count(*),count(receipt) FROM queue").fetchone() == (1,1)
            print(
                "Rollback, atualização assinada com fila pendente e entrega única confirmados."
            )
        finally:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait()
            db.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
