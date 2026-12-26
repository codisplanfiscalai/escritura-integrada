#!/usr/bin/env python3
"""Smoke real no Docker: GUI web compilada, sessão/PostgreSQL e perfis opcionais."""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import re
import secrets
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from image_tools import OPTIONAL_NAMES, SERVICE_IMAGE_NAMES, read_json, run, validate_manifest, write_json
from image_tools import ROOT
from assistant_distribution import lock as assistant_lock, offline_reference
from package_deploy import deployment_env


def validate_compose_templates(manifest):
    """Compose real, inclusive app-only com todas as senhas opcionais vazias."""
    run(["docker", "compose", "version"])
    with tempfile.TemporaryDirectory(prefix="escritura-compose-check-") as temporary:
        for environment in ("production", "develop"):
            # Config-only fixtures: the same main Compose uses online or pinned
            # image references from .env, never a generated override YAML.
            original = deployment_env(manifest, environment).replace('POSTGRES_PASSWORD=\n','POSTGRES_PASSWORD=synthetic-compose-check-only\n').replace('ESCRITURA_APP_DATA_BIND=\n',
                'ESCRITURA_APP_DATA_BIND=./data/escritura-' + environment + '/app\n')
            for mode in ('online', 'fixed'):
                contents = original
                if mode == 'fixed':
                    pins = {('ESCRITURA_IMAGE' if name == 'app' else name.upper() + '_IMAGE'):manifest['images'][name]['reference']
                            for name in ('app', *SERVICE_IMAGE_NAMES)}
                    contents = '\n'.join(line.split('=',1)[0]+'='+pins[line.split('=',1)[0]]
                                           if line.split('=',1)[0] in pins else line
                                           for line in original.splitlines())+'\n'
                env_file = Path(temporary) / (environment + '-' + mode + '.env')
                env_file.write_text(contents, encoding='utf-8')
                config = ["docker", "compose", "--env-file", env_file,
                          "--file", ROOT / "deploy" / environment / "compose.yaml"]
                run([*config, "config", "--quiet"])
                for profile in (*OPTIONAL_NAMES, 'opens3'):
                    run([*config, "--profile", profile, "config", "--quiet"])


def wait_healthy(name, timeout=180):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = run(["docker", "inspect", "--format", "{{json .State}}", name], capture=True)
        state = json.loads(result.stdout)
        if state.get("Health", {}).get("Status") == "healthy":
            return
        if state.get("Status") in {"exited", "dead"}:
            raise RuntimeError("Container encerrou antes do healthcheck: " + name)
        time.sleep(2)
    raise RuntimeError("Healthcheck não aprovou no prazo: " + name)


def http_json(opener, url, data=None):
    body = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with opener.open(request, timeout=10) as response:
        return json.load(response)


def container_url(name):
    """Uma porta host efêmera pode ser realocada quando o container reinicia."""
    port = run(["docker", "port", name, "8000/tcp"], capture=True).stdout.strip()
    if not re.fullmatch(r"127\.0\.0\.1:\d+", port):
        raise RuntimeError("Porta do smoke não está restrita a loopback.")
    return "http://" + port


def assert_no_public_ports(name):
    result = run(["docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}", name], capture=True)
    ports = json.loads(result.stdout) or {}
    if any(ports.values()):
        raise RuntimeError("Serviço opcional publicou porta no host: " + name)


def smoke_pgadmin(opener, url, entry, username, password):
    referer = url + entry + 'browser/'
    with opener.open(url + entry, timeout=15) as response:
        if response.url != referer or b'pgAdmin 4' not in response.read():
            raise RuntimeError('A interface oficial do pgAdmin não abriu pelo Escritura.')
    with opener.open(url + entry + 'browser/js/utils.js', timeout=15) as response:
        javascript = response.read().decode()
    token = re.search(r"pgAdmin\['csrf_token'\]\s*=\s*'([^']+)'", javascript)
    if token is None:
        raise RuntimeError('O pgAdmin não entregou o token CSRF da sessão.')
    headers = {'Origin': url, 'Referer': referer, 'Sec-Fetch-Site': 'same-origin',
               'Content-Type': 'application/json', 'X-pgA-CSRFToken': token[1]}
    unlock = urllib.request.Request(url + entry + 'browser/master_password', b'{}', headers)
    with opener.open(unlock, timeout=15) as response:
        if not json.load(response)['data']['present']:
            raise RuntimeError('O hook do pgAdmin não inicializou a chave da sessão.')
    # The clean pgAdmin volume has the default group (1), Escritura (2), and its first server (1).
    endpoint = url + entry + 'browser/server/connect/2/1'
    prompt = urllib.request.Request(endpoint, b'{}', headers)
    try:
        with opener.open(prompt, timeout=15):
            raise RuntimeError('O pgAdmin deveria solicitar a senha do servidor compartilhado.')
    except urllib.error.HTTPError as exc:
        if exc.code != 428 or json.load(exc)['result']['username'] != username:
            raise RuntimeError(f'O pgAdmin falhou ao selecionar a credencial PostgreSQL (HTTP {exc.code}).') from None
    body = json.dumps({'password': password}).encode()
    with opener.open(urllib.request.Request(endpoint, body, headers), timeout=15) as response:
        result = json.load(response)
    if result.get('success') != 1 or not result['data']['connected']:
        raise RuntimeError('O pgAdmin não se conectou ao PostgreSQL pelo proxy do Escritura.')


def smoke_opens3(opener, url, entry, bucket):
    headers = {'Referer': url + '/', 'Sec-Fetch-Site': 'same-origin'}
    home = urllib.request.Request(url + entry, headers=headers)
    for attempt in range(10):
        try:
            with opener.open(home, timeout=10) as response:
                if b'OpenS3 Console' not in response.read():
                    raise RuntimeError('O console OpenS3 não abriu pelo Escritura.')
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 503 or attempt == 9:
                raise
            time.sleep(1)
    buckets = urllib.request.Request(url + entry + 'api/v1/buckets', headers=headers)
    with opener.open(buckets, timeout=10) as response:
        listed = json.load(response)['buckets']
    if bucket not in {item['name'] for item in listed}:
        raise RuntimeError('O OpenS3 não listou o bucket usando a sessão do Escritura.')


def smoke_fresh_minio(images, *, offline=False):
    project = 'escritura-first-' + uuid.uuid4().hex[:10]
    with tempfile.TemporaryDirectory(prefix=project+'-') as directory:
        root = Path(directory)
        template = ROOT / 'deploy/develop/compose.yaml'
        config = json.loads(template.read_text())
        config['services']['app']['ports'] = ['127.0.0.1::8000/tcp']
        if offline:
            # docker save/load preserves the archive tag, not registry RepoDigests.
            # verify_load already checked its image ID before invoking this smoke.
            config['services']['assistant-core']['image'] = offline_reference()
            config['services']['assistant-core']['pull_policy'] = 'never'
        (root/'compose.yaml').write_text(json.dumps(config))
        env = {**os.environ, 'COMPOSE_PROFILES':'minio', 'ESCRITURA_APP_DATA_BIND':'./data/app',
               'ASSISTANT_CORE_IMAGE':assistant_lock()['image'],
               'ESCRITURA_POSTGRES_DATA_BIND':'', 'ESCRITURA_DATABASE_SCHEMA':'public',
               'ESCRITURA_MIGRATION_SOURCE':'',
               'ESCRITURA_IMAGE':images['app']['reference'], 'POSTGRES_IMAGE':images['postgres']['reference'],
               'POSTGRES_USER':'escritura','POSTGRES_DB':'escritura','POSTGRES_PASSWORD':secrets.token_hex(24),
               'PGADMIN_IMAGE':images['pgadmin']['reference'],
               'OPENS3_IMAGE':images['opens3']['reference'],
               'MINIO_IMAGE':images['minio']['reference'],'MINIO_ROOT_USER':'smoke-admin',
               'MINIO_ROOT_PASSWORD':secrets.token_hex(24),'ESCRITURA_MINIO_ENDPOINT':'http://minio:9000',
               'ESCRITURA_MINIO_BUCKET':'arquivos-fresh-ci','ESCRITURA_MINIO_CREATE_BUCKET':'1'}
        env.update(ESCRITURA_MINIO_ACCESS_KEY=env['MINIO_ROOT_USER'], ESCRITURA_MINIO_SECRET_KEY=env['MINIO_ROOT_PASSWORD'])
        compose = ['docker','compose','--project-directory',root,'-p',project,'-f',root/'compose.yaml']
        try:
            run([*compose,'up','-d','--pull','never'],env=env)
            app = run([*compose,'ps','-q','app'],capture=True,env=env).stdout.strip()
            wait_healthy(app)
            core = run([*compose,'ps','-q','assistant-core'],capture=True,env=env).stdout.strip()
            wait_healthy(core)
            assert_no_public_ports(core)
            pgadmin = run([*compose,'ps','-q','pgadmin'],capture=True,env=env).stdout.strip()
            wait_healthy(pgadmin)
            assert_no_public_ports(pgadmin)
            opens3 = run([*compose,'ps','-q','opens3'],capture=True,env=env).stdout.strip()
            assert_no_public_ports(opens3)
            # Check the published image through the very same gateway used in Dockge.
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            url = container_url(app)
            entry = '/ferramentas/pgadmin/'
            http_json(opener, url + '/api/setup', {'username': 'smoke-pgadmin', 'password': secrets.token_urlsafe(32)})
            settings = http_json(opener, url + '/api/system/assistant/settings')
            if settings['enabled'] is not False:
                raise RuntimeError('A instalação fictícia não pode ativar inferência externa.')
            run([*compose,'stop','assistant-core'],env=env)
            try:
                http_json(opener, url + '/api/system/assistant/settings')
            except urllib.error.HTTPError as exc:
                if not 500 <= exc.code < 600:
                    raise
            else:
                raise RuntimeError('O host não reportou a indisponibilidade do Core separado.')
            session = http_json(opener, url + '/api/session')
            if not session.get('authenticated'):
                raise RuntimeError('A queda do Core interrompeu a sessão manual.')
            tools = session.get('vendor_tools', {})
            if tools.get('postgres') != entry or tools.get('minio') != '/ferramentas/opens3/':
                raise RuntimeError('O Compose não habilitou os consoles na sessão do Escritura.')
            smoke_pgadmin(opener, url, entry, env['POSTGRES_USER'], env['POSTGRES_PASSWORD'])
            smoke_opens3(opener, url, tools['minio'], env['ESCRITURA_MINIO_BUCKET'])
            run([*compose,'start','assistant-core'],env=env)
            wait_healthy(core)
            if http_json(opener, url + '/api/system/assistant/settings')['revision'] != settings['revision']:
                raise RuntimeError('O estado do Core mudou após reiniciar a mesma instalação.')
            run([*compose,'exec','-T','app','python','-c',
                 "from app.object_store import MinioFiles; from pathlib import Path; "
                 "assert Path('/data/backup-control').is_dir(); assert MinioFiles().request('HEAD')[0] == 200"],env=env)
            bind = root/'data'/project/'minio'
            info = bind.stat()
            if (info.st_uid,info.st_gid,info.st_mode & 0o777) != (10001,10001,0o700):
                raise RuntimeError('O bind novo do MinIO não recebeu o dono e modo esperados.')
        finally:
            run([*compose,'down','--volumes','--remove-orphans'],env=env,check=False)
            if (root/'data').exists():
                run(['docker','run','--rm','--pull','never','--network','none','--user','0:0',
                     '--mount',f'type=bind,src={root},dst=/fixture','--entrypoint','python',images['app']['reference'],
                     '-c', 'import shutil; shutil.rmtree("/fixture/data")'])


def smoke(manifest, *, offline=False):
    images = manifest["images"]
    prefix = "escritura-smoke-" + uuid.uuid4().hex[:10]
    volume, network = prefix + "-data", prefix + "-internal"
    application_network=prefix+"-application"
    names = []
    results = {"started_at": datetime.now(timezone.utc).isoformat(), "status": "running", "checks": []}
    validate_compose_templates(manifest)
    results["checks"].append("compose: produção/develop válidos em app + PostgreSQL obrigatório e perfis opcionais")
    run(["docker", "volume", "create", volume])
    run(["docker", "network", "create", "--internal", network])
    run(["docker", "network", "create", application_network])
    try:
        from smoke_container_data import smoke as smoke_container_data
        results['checks'].extend(smoke_container_data(images['app']['reference']))
        smoke_fresh_minio(images, offline=offline)
        results['checks'].append('Core real no Compose: API nativa, sem porta pública, modo manual durante queda e estado preservado no retorno')
        results['checks'].append('Compose novo: pgAdmin conectado ao PostgreSQL e OpenS3 listando o bucket MinIO com a sessão do Escritura')
        run(["docker", "run", "--rm", "--pull", "never", "--network", "none", images["base"]["reference"], "python", "-m", "pip", "check"])
        results["checks"].append("base: dependências Python consistentes")
        pg_name=prefix+'-operational-postgres'
        names.append(pg_name)
        pg_env={**os.environ,'POSTGRES_PASSWORD':secrets.token_hex(24),'POSTGRES_USER':'escritura','POSTGRES_DB':'escritura',
                'POSTGRES_HOST':pg_name,'ESCRITURA_DATABASE_BACKEND':'postgresql'}
        pg_flags=[flag for key in ('POSTGRES_PASSWORD','POSTGRES_USER','POSTGRES_DB') for flag in ('--env',key)]
        app_flags=pg_flags+['--env','POSTGRES_HOST','--env','ESCRITURA_DATABASE_BACKEND']
        run(['docker','run','-d','--pull','never','--name',pg_name,'--network',network,*pg_flags,images['postgres']['reference']],env=pg_env)
        wait_healthy(pg_name);assert_no_public_ports(pg_name)
        name = prefix + "-app"
        names.append(name)
        run(["docker", "run", "--detach", "--pull", "never", "--name", name, "--read-only", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges:true", "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
             "--mount", "type=volume,src=" + volume + ",dst=/data", "--publish", "127.0.0.1::8000",
             "--network", application_network, "--network", network, *app_flags, "--env", "ESCRITURA_DEMO=0", images["app"]["reference"]],env=pg_env)
        wait_healthy(name)
        url = container_url(name)
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        health = http_json(opener, url + "/api/health")
        if health != {"status": "ok", "version": manifest["version"], "demo": False}:
            raise RuntimeError("Saúde/versão/modo inesperados na imagem da aplicação.")
        with opener.open(url + "/", timeout=10) as response:
            page = response.read().decode()
        assets = re.findall(r'(?:src|href)="(/assets/[^\"]+)"', page)
        if 'id="app"' not in page or not assets or not any(x.endswith(".js") for x in assets):
            raise RuntimeError("Interface compilada não foi servida pela imagem.")
        for asset in assets:
            with opener.open(url + asset, timeout=10) as response:
                if response.status != 200 or len(response.read()) < 50:
                    raise RuntimeError("Asset não foi servido: " + asset)
        first = http_json(opener, url + "/api/session")
        if not first.get("setup_required") or first.get("authenticated"):
            raise RuntimeError("Imagem não iniciou sem dados/usuário predefinidos.")
        session = http_json(opener, url + "/api/setup", {"username": "smoke-ci", "password": secrets.token_urlsafe(32)})
        if not session.get("authenticated"):
            raise RuntimeError("Configuração inicial falhou.")
        from smoke_auditor import run as audit_smoke
        results['auditor']=audit_smoke(opener,url,session)
        results['checks'].append('Auditor na imagem: XML, motor Python, consulta, relatórios PDF/XLSX e catálogo histórico')
        run(["docker", "restart", name])
        wait_healthy(name)
        # A CookieJar mantém o cookie do mesmo IP; o endereço publicado é consultado
        # novamente, em vez de reutilizar a porta efêmera anterior ao restart.
        url = container_url(name)
        again = http_json(opener, url + "/api/session")
        if not again.get("authenticated") or again.get("setup_required"):
            raise RuntimeError("Sessão/PostgreSQL não persistiram após reinício.")
        audit_job=http_json(opener,url+f"/api/companies/{again['active_company_id']}/auditor/jobs/{results['auditor']['job_id']}")
        if audit_job['status']!='completed' or not audit_job['reports']:
            raise RuntimeError('Auditoria e relatórios não persistiram após reinício da imagem.')
        run(["docker", "exec", name, "python", "-c",
             "from pathlib import Path; from app.db import configured_database; d=configured_database(); assert d.backend=='postgresql'; assert not Path('/data/escritura.sqlite3').exists()"])
        config_user = run(["docker", "inspect", "--format", "{{.Config.User}}", name], capture=True).stdout.strip()
        if config_user != "10001:10001":
            raise RuntimeError("Aplicação deve executar sem root.")
        results["checks"] += ["app: health/versão/demo desligado", "app: HTML/JS/CSS compilados",
                              "app: configuração inicial sem credencial predefinida", "app: sessão/PostgreSQL persistem após reinício",
                              "app: usuário 10001, filesystem de raiz somente leitura, porta loopback"]
        credentials = {
            "redis": {"REDIS_PASSWORD": secrets.token_hex(24)},
            "postgres": {"POSTGRES_PASSWORD": secrets.token_hex(24), "POSTGRES_USER": "escritura", "POSTGRES_DB": "escritura"},
            "mysql": {"MYSQL_ROOT_PASSWORD": secrets.token_hex(24), "MYSQL_PASSWORD": secrets.token_hex(24),
                      "MYSQL_USER": "escritura", "MYSQL_DATABASE": "escritura"},
            "minio": {"MINIO_ROOT_USER": "smoke-admin", "MINIO_ROOT_PASSWORD": secrets.token_hex(24)},
        }
        for service in OPTIONAL_NAMES:
            # Guard ocorre dentro da imagem, inclusive em docker compose direto.
            missing = run(["docker", "run", "--rm", "--pull", "never", "--network", "none", images[service]["reference"]], capture=True, check=False)
            if missing.returncode != 64 or "Perfil " not in (missing.stderr + missing.stdout):
                raise RuntimeError("Perfil " + service + " não rejeitou credenciais ausentes de forma explícita.")
            name = prefix + "-" + service
            names.append(name)
            command = ["docker", "run", "--detach", "--pull", "never", "--name", name, "--network", network]
            for variable in credentials[service]:
                command += ["--env", variable]
            command.append(images[service]["reference"])
            run(command, env={**os.environ, **credentials[service]})
            wait_healthy(name, timeout=300 if service == "mysql" else 180)
            assert_no_public_ports(name)
            results["checks"].append(service + ": credencial obrigatória, health e nenhuma porta publicada")
        file_env = {"ESCRITURA_MINIO_ENDPOINT": "http://" + prefix + "-minio:9000",
                    "ESCRITURA_MINIO_ACCESS_KEY": credentials["minio"]["MINIO_ROOT_USER"],
                    "ESCRITURA_MINIO_SECRET_KEY": credentials["minio"]["MINIO_ROOT_PASSWORD"],
                    "ESCRITURA_MINIO_BUCKET": "arquivos-ci"}
        app_with_minio = prefix + '-app-minio'
        flags = [flag for key in file_env for flag in ('--env',key)]
        run(['docker','stop',prefix+'-app'])
        names.append(app_with_minio)
        run(['docker','run','-d','--pull','never','--name',app_with_minio,'--network',network,
             '--mount','type=volume,src='+volume+',dst=/data',*app_flags,*flags,
             images['app']['reference']],env={**pg_env,**file_env})
        wait_healthy(app_with_minio)
        result = run(['docker','logs',app_with_minio],capture=True)
        if not re.search(r'MinIO: [1-9]\d* objetos verificados, [1-9]\d* bytes\.', result.stdout):
            raise RuntimeError('O app não sincronizou automaticamente o acervo sintetizado anteriormente.')
        run(['docker','restart',app_with_minio])
        wait_healthy(app_with_minio)
        result = run(['docker','logs',app_with_minio],capture=True)
        if result.stdout.count('objetos verificados,') != 1:
            raise RuntimeError('O restart repetiu a reconciliação do acervo já conferido.')
        results['checks'].append('Acervo PostgreSQL existente enviado e relido no MinIO antes da API; restart reaproveita conferência')
        results["status"] = "passed"
        results["finished_at"] = datetime.now(timezone.utc).isoformat()
        return results
    finally:
        # Remove somente recursos efêmeros que este processo criou.
        for name in reversed(names):
            run(["docker", "rm", "--force", "--volumes", name], capture=True, check=False)
        run(["docker", "network", "rm", network], capture=True, check=False)
        run(["docker", "network", "rm", application_network], capture=True, check=False)
        run(["docker", "volume", "rm", volume], capture=True, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--offline", action="store_true", help="Usar a referência do Core conferida após docker load, sem pull.")
    args = parser.parse_args()
    manifest = validate_manifest(read_json(args.images_manifest), require_published=False)
    try:
        result = smoke(manifest, offline=args.offline)
        from smoke_storage import smoke_storage
        result["storage"] = smoke_storage(manifest)
        from smoke_existing_bind import smoke_existing_bind
        result["existing_bind"] = smoke_existing_bind(manifest)
        write_json(args.output, result)
        return 0
    except Exception as exc:
        write_json(args.output, {"status": "failed", "error": str(exc), "finished_at": datetime.now(timezone.utc).isoformat()})
        raise


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print("ERRO: " + str(exc), file=sys.stderr)
        raise SystemExit(1)
