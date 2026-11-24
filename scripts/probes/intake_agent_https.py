import os, sys, tempfile, time, threading, subprocess, json, hashlib, sqlite3
from pathlib import Path
from fastapi.testclient import TestClient
from app.postgres_operational import OperationalDatabase, settings_from_env
from app.api import create_app
from app.assisted_store import BETA
from app.core import cnpj_digits
import uvicorn, psycopg


def wait(fn):
    for n in range(170):
        result = fn()
        if result:
            return result
        time.sleep(0.25)
    raise AssertionError("timeout")


def main():
    root = Path.cwd()
    exe = root / "agent/target/debug/escritura-sync"
    with tempfile.TemporaryDirectory() as work:
        w = Path(work)
        d = w / "data"
        d.mkdir()
        inputs = w / "xml"
        inputs.mkdir()
        os.environ.update(
            ESCRITURA_DATABASE_BACKEND="postgresql",
            ESCRITURA_DATABASE_URL=os.environ["ESCRITURA_POSTGRES_TEST_DSN"],
            ESCRITURA_DATABASE_SCHEMA="e2e_" + __import__("uuid").uuid4().hex,
        )
        with psycopg.connect(
            os.environ["ESCRITURA_DATABASE_URL"], autocommit=True
        ) as pg:
            pg.execute(
                psycopg.sql.SQL("CREATE SCHEMA {}").format(
                    psycopg.sql.Identifier(os.environ["ESCRITURA_DATABASE_SCHEMA"])
                )
            )
        OperationalDatabase(settings_from_env(), d, initialize=True)
        app = create_app(d)
        client = TestClient(app)
        r = client.post(
            "/api/setup", json={"username": "teste", "password": "Senha-ficticia-123!"}
        )
        client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        est = "123456780001" + cnpj_digits("123456780001")
        c = client.post(
            "/api/companies",
            json=dict(
                code="SYNC", name="Fixture", tax_id=est, regime="outros", state="SP"
            ),
        ).json()["id"]
        client.post("/api/context", json=dict(company_id=c, period="2026-11"))
        t = client.post(
            f"/api/companies/{c}/integrations/credentials",
            json={"scopes": ["assisted:ingest"]},
        ).json()["token"]

        def openssl(*args):
            subprocess.run(
                ["openssl", *args],
                cwd=w,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        openssl(
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            "ca.key",
            "-out",
            "ca.crt",
            "-subj",
            "/CN=Teste CA",
            "-days",
            "1",
        )
        openssl(
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            "server.key",
            "-out",
            "server.csr",
            "-subj",
            "/CN=localhost",
        )
        (w / "ext").write_text(
            "subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n"
        )
        openssl(
            "x509",
            "-req",
            "-in",
            "server.csr",
            "-CA",
            "ca.crt",
            "-CAkey",
            "ca.key",
            "-CAcreateserial",
            "-out",
            "server.crt",
            "-days",
            "1",
            "-extfile",
            "ext",
        )
        env = dict(
            os.environ,
            XDG_DATA_HOME=work,
            ESCRITURA_SYNC_CA_FILE=str(w / "ca.crt"),
            NO_PROXY="127.0.0.1",
            no_proxy="127.0.0.1",
        )

        def start():
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=54381,
                    log_level="error",
                    lifespan="off",
                    ssl_keyfile=str(w / "server.key"),
                    ssl_certfile=str(w / "server.crt"),
                )
            )
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            wait(lambda: server.started)
            return server, thread

        server, thread = start()
        cfg = dict(
            company=c,
            url="https://127.0.0.1:54381",
            env=BETA,
            est=est,
            token=t,
            dirs=[str(inputs)],
        )
        subprocess.run(
            [exe, "--pair"], input=json.dumps(cfg).encode(), env=env, check=True
        )
        server.should_exit = True
        thread.join()
        raw = (
            (root / "tests/fixtures/nfe_ficticia.xml")
            .read_bytes()
            .replace(b"<tpAmb>2", b"<tpAmb>1")
        )
        path = inputs / "documento.xml"
        path.write_bytes(raw)
        os.utime(path, (time.time() - 6, time.time() - 6))
        proc = subprocess.Popen([exe, "--worker"], env=env)
        db = sqlite3.connect(w / "EscrituraSync/fila.db")
        try:
            wait(lambda: db.execute("select max(tries) from queue").fetchone()[0])
            proc.terminate()
            proc.wait()
            server, thread = start()
            proc = subprocess.Popen([exe, "--worker"], env=env)
            receipt = wait(
                lambda: db.execute("select receipt from queue").fetchone()[0]
            )
            from app.intake import process, status

            process(app.state.db)
            with app.state.db.read() as conn:
                b = status(conn, c, receipt)
                assert (
                    b["state"] == "concluido"
                    and len(b["files"]) == 1
                    and b["sha"] == hashlib.sha256(raw).hexdigest()
                )
            assert (
                path.read_bytes() == raw
                and db.execute("select count(*) from queue").fetchone()[0] == 1
            )
            print(
                "HTTPS real, pareamento, queda, reinício, PostgreSQL e recibo único confirmados."
            )
        finally:
            proc.terminate()
            proc.wait()
            server.should_exit = True
            thread.join()
            db.close()


if __name__ == "__main__":
    main()
