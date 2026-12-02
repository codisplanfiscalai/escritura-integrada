"""Smoke local do Monitor contra o receptor real, com TLS e um schema PostgreSQL descartável."""
import asyncio
from contextlib import ExitStack, suppress
import hashlib
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory

import httpx
import uvicorn

from app import intake
from tests.test_sync_agent import PostgresSyncAgentTests


def certificates(folder):
    cert = folder / 'ca.pem'
    key = folder / 'ca.key'
    server = folder / 'server.pem'
    private = folder / 'server.key'
    request = folder / 'server.csr'
    extensions = folder / 'extensions'
    extensions.write_text('subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n')
    commands = [
        ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=Monitor-CI-CA',
         '-addext', 'basicConstraints=critical,CA:TRUE', '-keyout', key, '-out', cert],
        ['req', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=127.0.0.1', '-keyout', private, '-out', request],
        ['x509', '-req', '-in', request, '-CA', cert, '-CAkey', key, '-CAcreateserial',
         '-days', '1', '-extfile', extensions, '-out', server],
    ]
    for command in commands:
        subprocess.run(['openssl', *command], check=True, capture_output=True)
    return cert, private, server


async def client_delivery(folder, origin, token, installation, ca, xml):
    """Usa o executável do operador e recebe pelo ERP, até o recibo final na estação."""
    env = os.environ | {'ESCRITURE_MONITOR_DATA': str(folder / 'estacao'), 'SSL_CERT_FILE': str(ca)}
    await asyncio.to_thread(subprocess.run, ['dotnet', 'build', 'monitor/Client', '--nologo'], check=True, timeout=120)
    binary = ['dotnet', 'monitor/Client/bin/Debug/net10.0/escriture-monitor.dll']

    async def command(*args, stdin=None):
        result = await asyncio.to_thread(subprocess.run, [*binary, *args], input=stdin, text=True,
                                         capture_output=True, env=env, timeout=30)
        if result.returncode:
            raise RuntimeError(f'Falha ao executar {args[0]}: {result.stderr}')
        return result.stdout.strip()

    await command('vincular', origin, stdin=token+'\n')
    erp = await command('emitir-origem', installation, 'api', 'ERP sintético')
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    await command('porta', str(port))
    endpoint = f'http://127.0.0.1:{port}'
    service = await asyncio.create_subprocess_exec(*binary, 'executar', env=env,
                                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with httpx.AsyncClient(base_url=endpoint, timeout=5, headers={'Authorization': 'Bearer '+erp},
                                     trust_env=False) as http:
            async with asyncio.timeout(20):
                while True:
                    if service.returncode is not None:
                        raise RuntimeError('O Monitor encerrou antes de abrir a recepção local.')
                    try:
                        accepted = await http.post('/v1/arquivos?filename=erp.xml', content=xml)
                        break
                    except httpx.ConnectError:
                        await asyncio.sleep(0.2)
            assert accepted.status_code == 202
            digest = hashlib.sha256(xml).hexdigest()
            assert accepted.json()['protocolo_local'] == digest
            async with asyncio.timeout(125):
                while True:
                    receipt = (await http.get('/v1/recibos/'+digest)).raise_for_status().json()
                    if receipt['estado'] == 'concluido':
                        assert receipt['protocolo_escritura']
                        break
                    await asyncio.sleep(0.5)
    finally:
        if service.returncode is None:
            service.terminate()
            try:
                await asyncio.wait_for(service.wait(), 10)
            except TimeoutError:
                service.kill()
                await service.wait()
    assert 'concluido' in await command('fila', installation)


async def verify():
    if not os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'):
        raise RuntimeError('Informe o PostgreSQL de teste.')
    case = PostgresSyncAgentTests('test_company_setup_rotation_revocation_and_detached_receipt')
    with ExitStack() as stack:
        stack.callback(case.doCleanups)
        case.setUp()
        stack.callback(case.tearDown)
        case.a = case.create_company('MONITOR-HTTPS', '123456780001')
        case.activate(case.a['id'])
        response = case.client.post(case.scope('/integrations/monitor'), json={'name': 'Monitor sintético'})
        response.raise_for_status()
        folder = Path(stack.enter_context(TemporaryDirectory()))
        ca, key, cert = certificates(folder)
        xml = (Path('tests/fixtures') / 'nfe_ficticia.xml').read_bytes().replace(b'<tpAmb>2', b'<tpAmb>1')
        source = folder / 'ficticia.xml'
        source.write_bytes(xml)
        listener = stack.enter_context(socket.socket())
        listener.bind(('127.0.0.1', 0))
        origin = f'https://127.0.0.1:{listener.getsockname()[1]}'
        # Somente a recepção e seu worker. Este fixture não inicia os agendadores fiscais.
        server = uvicorn.Server(uvicorn.Config(case.app, lifespan='off', access_log=False, log_level='warning',
                                               ssl_keyfile=str(key), ssl_certfile=str(cert)))
        serve = asyncio.create_task(server.serve(sockets=[listener]))
        process = asyncio.create_task(intake.run(case.core.db))
        try:
            async with asyncio.timeout(15):
                while not server.started:
                    if serve.done():
                        await serve
                        raise RuntimeError('Servidor encerrou antes de iniciar.')
                    await asyncio.sleep(0.05)
            env = os.environ | {'MONITOR_TEST_TOKEN': response.json()['token'], 'SSL_CERT_FILE': str(ca)}
            await asyncio.to_thread(subprocess.run, ['dotnet', 'run', '--project', 'monitor/Tests', '--',
                                    '--https', origin, str(source)], env=env, check=True, timeout=170)
            await client_delivery(folder, origin, response.json()['token'], response.json()['id'], ca, xml)
            with case.core.db.read() as conn:
                batches = conn.execute('SELECT raw,sha,state FROM intake_batches WHERE company_id=?', (case.a['id'],)).fetchall()
                assert len(batches) == 1
                assert bytes(batches[0]['raw']) == xml
                assert (batches[0]['sha'], batches[0]['state']) == (hashlib.sha256(xml).hexdigest(), 'concluido')
        finally:
            server.should_exit = True
            process.cancel()
            with suppress(asyncio.CancelledError):
                await process
            await serve
    print('PostgreSQL: um único lote concluído; SHA-256 e XML original conferidos.')


if __name__ == '__main__':
    asyncio.run(verify())
