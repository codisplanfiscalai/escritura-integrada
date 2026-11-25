"""MinIO instance and IAM operations through the official MinIO Client."""
import http.client
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from .core import DomainError, audit
from .minio_manager import MinioManager
from .object_store import configured

ROOT = '/api/minio-admin'
CLIENT = Path('/opt/escritura/minio/mc')
IAM_NAME = r'^[A-Za-z0-9][A-Za-z0-9_.@+-]{0,127}$'
MAX_OUTPUT = 4 * 1024 * 1024


class ChangeUser(BaseModel):
    user: str = Field(pattern=IAM_NAME)
    action: Literal['enable', 'disable', 'attach', 'detach']
    policy: str | None = Field(default=None, pattern=IAM_NAME)


def client_path():
    override = os.getenv('ESCRITURA_MINIO_ADMIN_CLIENT')
    path = Path(override) if override else CLIENT
    return path if path.is_absolute() and path.is_file() else None


class MinioAdmin:
    def __init__(self, manager, client):
        self.manager = manager
        self.client = client

    def command(self, *parts):
        endpoint = self.manager.endpoint
        access = quote(self.manager.credentials.access_key, safe='')
        secret = quote(self.manager.credentials.secret_key.get_secret_value(), safe='')
        env = {'MC_HOST_escritura': f'{endpoint.scheme}://{access}:{secret}@{endpoint.netloc}'}
        for name in ('PATH', 'SYSTEMROOT', 'SSL_CERT_FILE', 'SSL_CERT_DIR'):
            if name in os.environ:
                env[name] = os.environ[name]
        with TemporaryDirectory(prefix='escritura-mc-') as config:
            try:
                result = subprocess.run([str(self.client), '--config-dir', config, '--json', '--no-color', 'admin', *parts],
                                        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, timeout=20, check=False)
            except (OSError, subprocess.TimeoutExpired):
                raise DomainError('A administração do MinIO não respondeu.', 503, 'minio_admin_unavailable') from None
        if result.returncode != 0:
            raise DomainError('O MinIO recusou a operação. Confira a credencial de administração e as permissões.',
                              502, 'minio_admin_operation')
        if len(result.stdout) > MAX_OUTPUT:
            raise DomainError('O catálogo retornado pelo MinIO excede o limite.', 502, 'minio_admin_size')
        try:
            values = [json.loads(line) for line in result.stdout.splitlines() if line]
            if any(not isinstance(value, dict) or value.get('status') != 'success' for value in values):
                raise ValueError
            return values
        except ValueError:
            raise DomainError('O MinIO retornou uma resposta administrativa inválida.', 502, 'minio_admin_response') from None

    def summary(self):
        entries = self.command('info', 'escritura')
        report = (entries[0].get('info') if entries else None)
        if not isinstance(report, dict):
            raise DomainError('O MinIO não retornou o estado do servidor.', 502, 'minio_admin_response')
        return {name: report.get(name, {}).get(metric) for name, metric in [
                    ('buckets','count'), ('objects','count'), ('versions','count'), ('usage','size')]} | {
                    'mode': report.get('mode'), 'region': report.get('region'),
                    'servers': [{k: server.get(k) for k in ('state','endpoint','version','uptime')}
                                for server in report.get('servers', [])]}

    def users(self):
        protected = {self.manager.credentials.access_key, os.getenv('ESCRITURA_MINIO_ACCESS_KEY')}
        return [{'name': item['accessKey'], 'status': item.get('userStatus'), 'policies': item.get('policyName') or '',
                 'protected': item['accessKey'] in protected}
                for item in self.command('user','list','escritura') if item.get('accessKey')]

    def policies(self):
        return [item['policy'] for item in self.command('policy','list','escritura') if item.get('policy')]

    def policy_detail(self, policy):
        result = self.command('policy','info','escritura',policy)
        return result[0].get('policyInfo', {}) if result else {}

    def change(self, command):
        protected = {self.manager.credentials.access_key, os.getenv('ESCRITURA_MINIO_ACCESS_KEY')}
        if command.user in protected:
            raise DomainError('A credencial operacional é protegida neste painel.', 409, 'minio_admin_protected')
        if command.action in {'attach','detach'}:
            if not command.policy:
                raise DomainError('Selecione uma política.', 422, 'minio_admin_policy')
            self.command('policy',command.action,'escritura',command.policy,'--user='+command.user)
        else:
            self.command('user',command.action,'escritura',command.user)


def register(app, db):
    router = APIRouter(prefix=ROOT)

    def storage():
        if not configured(db) or app.state.demo:
            raise DomainError('A instalação utiliza outro armazenamento.', 409, 'minio_admin_unavailable')
        manager = MinioManager.from_env()
        if manager is None:
            raise DomainError('Confira o endereço e a credencial do MinIO.', 409, 'minio_admin_unavailable')
        return manager

    def admin():
        client = client_path()
        if client is None:
            raise DomainError('Cliente de administração indisponível nesta instalação.', 409, 'minio_admin_unavailable')
        return MinioAdmin(storage(), client)

    @router.get('/overview')
    def overview():
        manager = storage()
        command_client = client_path()
        if command_client is not None:
            try:
                return MinioAdmin(manager, command_client).summary()
            except DomainError as error:
                if error.code != 'minio_admin_operation':
                    raise
        endpoint = manager.endpoint
        client = http.client.HTTPSConnection if endpoint.scheme == 'https' else http.client.HTTPConnection
        connection = client(endpoint.hostname, endpoint.port, timeout=5)
        try:
            connection.request('GET', '/minio/health/live')
            status = 'online' if connection.getresponse().status == 200 else 'Indisponível'
        except (OSError, http.client.HTTPException):
            status = 'Indisponível'
        finally:
            connection.close()
        return {'buckets':len(manager.buckets()['buckets']), 'limited':True,
                'servers':[{'endpoint':endpoint.netloc, 'state':status}]}

    @router.get('/users')
    def users():
        return {'users': admin().users()}

    @router.get('/policies')
    def policies():
        return {'policies': admin().policies()}

    @router.get('/policy')
    def policy(policy: str = Query(pattern=IAM_NAME)):
        return {'details': admin().policy_detail(policy)}

    @router.post('/users')
    def change_user(request: Request, payload: ChangeUser):
        backend = admin()
        actor = request.state.session['user']['username']
        with db.transaction() as conn:
            audit(conn, None, actor, 'solicitado', 'minio-iam', payload.user,
                  {'operation':payload.action,'policy':payload.policy})
        backend.change(payload)
        with db.transaction() as conn:
            audit(conn, None, actor, 'concluído', 'minio-iam', payload.user,
                  {'operation':payload.action,'policy':payload.policy})
        return {'updated':True}

    app.include_router(router)
