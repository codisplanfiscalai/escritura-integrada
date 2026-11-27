import os, sys, tempfile, time, threading, subprocess, json, hashlib, sqlite3
from pathlib import Path
from fastapi.testclient import TestClient
from app.postgres_operational import OperationalDatabase, settings_from_env
from app.api import create_app
from app.assisted_store import BETA
from app.core import cnpj_digits
import uvicorn, psycopg
import base64, http.client, socket


def wait(fn):
    for n in range(170):
        result = fn()
        if result:
            return result
        time.sleep(0.25)
    raise AssertionError("timeout")


def main():
    root = Path.cwd()
    exe = Path(os.environ.get("CARGO_TARGET_DIR", root / "agent/src-tauri/target")) / "debug/escritura-sync"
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
            f"/api/companies/{c}/integrations/sync",
            json={"name": "Instalação de teste", "analytics": True},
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
            url="https://127.0.0.1:54381",
            token=t,
            dirs=[str(inputs)],
        )
        user = {"login": "teste", "password": "Senha-local-de-teste-93!"}
        subprocess.run(
            [exe, "--create-admin"],
            input=json.dumps(user).encode(),
            env=env,
            check=True,
        )
        subprocess.run(
            [exe, "--pair"],
            input=json.dumps(dict(**user, config=cfg)).encode(),
            env=env,
            check=True,
        )

        def local(command, **params):
            output = subprocess.check_output(
                [exe, command],
                input=json.dumps(dict(**user, **params)).encode(),
                env=env,
            )
            return json.loads(output)

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        local(
            "--local-settings",
            options=dict(
                api=True, webhook=True, port=port, extensions="xml,txt,zip", interval=3
            ),
        )
        api_token = local(
            "--source", action="create", name="ERP de teste", channel="api"
        )["token"]
        hook_token = local(
            "--source", action="create", name="Folha de teste", channel="webhook"
        )["token"]
        ws_token = local(
            "--source", action="create", name="ERP WebSocket de teste", channel="websocket"
        )["token"]

        def call(method, path, token, body=None, **headers):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
            conn.request(
                method,
                path,
                body,
                dict({"Authorization": "Bearer " + token}, **headers),
            )
            result = conn.getresponse()
            code, data = result.status, json.loads(result.read())
            conn.close()
            return code, data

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
            assert (
                call(
                    "POST",
                    "/v1/arquivos",
                    hook_token,
                    b"teste",
                    **{"X-File-Name": "a.txt"},
                )[0]
                == 401
            )
            code, local_xml = call(
                "POST", "/v1/arquivos", api_token, raw, **{"X-File-Name": "nota.xml"}
            )
            assert (
                code == 202
                and local_xml["duplicado"]
                and local_xml["sha256"] == hashlib.sha256(raw).hexdigest()
            )
            from websockets.exceptions import InvalidStatus
            from websockets.sync.client import connect

            url = f"ws://127.0.0.1:{port}/v1/arquivos/ws"
            def ws_client(token):
                return connect(url,additional_headers={"Authorization":"Bearer "+token},proxy=None,open_timeout=4)
            try:
                with ws_client(api_token):
                    raise AssertionError("O token da API abriu um socket fiscal.")
            except InvalidStatus as denied:
                assert denied.response.status_code == 401
            body = json.dumps({"filename":"nota.xml","content_base64":base64.b64encode(raw).decode()})
            with ws_client(ws_token) as ws:
                ws.send(body)
                result = json.loads(ws.recv(timeout=4))
                assert result["status"] == 202 and result["result"]["duplicado"]
                assert result["result"]["protocolo_local"] == local_xml["protocolo_local"]
                ws.send("não é JSON")
                assert json.loads(ws.recv(timeout=4))["status"] == 422
                ws_id = db.execute("SELECT id FROM local_sources WHERE channel='websocket'").fetchone()[0]
                local("--source",action="revoke",id=ws_id)
                ws.send(body)
                assert json.loads(ws.recv(timeout=4))["status"] == 401
            assert call("POST","/v1/arquivos",ws_token,raw,**{"X-File-Name":"nfe.xml"})[0] == 401
            txt = (root / "tests/fixtures/sped_ficticio_020.txt").read_bytes()
            code, local_txt = call(
                "POST", "/v1/arquivos?filename=livro.txt", api_token, txt
            )
            assert code == 202 and not local_txt["duplicado"]
            opaque = b"\0Arquivo de layout desconhecido"
            envelope = json.dumps(
                {
                    "filename": "outro.dat",
                    "content_base64": base64.b64encode(opaque).decode(),
                }
            )
            code, hook = call(
                "POST",
                "/webhooks/arquivos",
                hook_token,
                envelope,
                **{"Content-Type": "application/json"},
            )
            assert code == 202
            assert call("GET", "/v1/recibos/" + hook["sha256"], api_token)[0] == 404
            assert (
                call("GET", "/webhooks/recibos/" + hook["sha256"], hook_token)[1][
                    "protocolo_escritura"
                ]
                is None
            )
            proc.terminate()
            proc.wait()
            server, thread = start()
            proc = subprocess.Popen([exe, "--worker"], env=env)
            wait(
                lambda: (
                    db.execute("select count(receipt) from queue").fetchone()[0] == 3
                )
            )
            from app.intake import process, status

            with app.state.db.read() as conn:
                assert (
                    conn.execute(
                        "SELECT count(*) FROM intake_batches WHERE company_id=?", (c,)
                    ).fetchone()[0]
                    == 3
                )
            while process(app.state.db):
                pass
            for receipt, sha in db.execute("SELECT receipt,sha FROM queue"):
                with app.state.db.read() as conn:
                    report = status(conn, c, receipt)
                    assert report["sha"] == sha
                    expected = "revisao" if sha == hook["sha256"] else "disponivel"
                    assert report["files"][0]["state"] == expected, report
            assert call("GET", "/v1/recibos/" + local_txt["sha256"], api_token)[1][
                "protocolo_escritura"
            ]
            assert (
                db.execute(
                    "SELECT count(*) FROM captures WHERE sha=?", (local_xml["sha256"],)
                ).fetchone()[0]
                == 3
            )
            assert (
                db.execute("SELECT count(*) FROM document_archive").fetchone()[0] == 1
            )
            assert path.read_bytes() == raw
            print(
                "Pasta, API, webhook, WebSocket autenticado, XML, SPED e binário para revisão: três recibos distintos após interrupção e reinício, com PostgreSQL por HTTPS."
            )
        finally:
            proc.terminate()
            proc.wait()
            server.should_exit = True
            thread.join()
            db.close()


if __name__ == "__main__":
    main()
