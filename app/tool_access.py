"""Authorization for instance-wide administration tools."""
import json
import os
from urllib.parse import urlsplit

from .core import DomainError, audit, pack
from .permissions import company_access, require

TOOLS = ('postgres', 'minio')
SCOPES = ('none', 'companies', 'selected', 'all')
READS = {
    'postgres-manager': {'cluster', 'database', 'objects', 'detail', 'data', 'server', 'history'},
    'minio-manager': {'buckets', 'objects', 'metadata', 'download', 'versions', 'versioning', 'history'},
}


def pgadmin_url():
    value = os.getenv('ESCRITURA_PGADMIN_URL', '').strip()
    try:
        address = urlsplit(value)
        if (address.hostname and address.port != 0 and address.username is None
                and not (address.query or address.fragment or '\\' in value or any(ord(c) <= 32 for c in value))
                and (address.scheme == 'https' or (address.scheme == 'http'
                     and address.hostname in {'localhost', '127.0.0.1', '::1'}))):
            return value
    except ValueError:
        pass
    return None


def workspace_tools(db, demo, admin, grants):
    from .object_store import configured
    if demo:
        return [], None
    postgres = db.backend == 'postgresql'
    minio = configured(db)
    candidates = ['postgres' if postgres else 'sqlite', 'minio' if minio else 'local-files']
    return ([name for name in candidates if admin or (name in TOOLS
                                                     and grants.get(name, {}).get('scope', 'none') != 'none')],
            pgadmin_url() if admin and postgres else None)


def read_only_route(path, method):
    parts = path.strip('/').split('/')
    return method == 'POST' and len(parts) == 3 and parts[2] in READS.get(parts[1], ())


def read_meta(conn, key, default):
    row = conn.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    return json.loads(row['value']) if row else default


def write_meta(conn, key, value):
    conn.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                 (key, pack(value)))


def validate_grants(value):
    if not isinstance(value, dict) or set(value) - set(TOOLS):
        raise DomainError('Acesso às ferramentas inválido.', 422)
    grants = {}
    for tool, grant in value.items():
        if not isinstance(grant, dict):
            raise DomainError('Acesso às ferramentas inválido.', 422)
        scope, names = grant.get('scope'), grant.get('resources', [])
        if (scope not in SCOPES or not isinstance(names, list) or len(names) > 500
                or any(not isinstance(name, str) or not name or len(name.encode()) > 63
                       or any(ord(char) < 32 for char in name) for name in names)):
            raise DomainError('Informe um escopo e nomes de recursos válidos.', 422)
        grants[tool] = {'scope': scope, 'resources': sorted(set(names)) if scope == 'selected' else []}
    return grants


def grants_for(conn, uid):
    return read_meta(conn, f'tool_grants:{uid}', {})


def resource_bindings(conn, tool):
    return read_meta(conn, f'tool_bindings:{tool}', {})


def authorize(conn, uid, tool, *, admin=False):
    require(conn, uid, None, admin=admin)
    role = conn.execute('SELECT role FROM users WHERE id=?', (uid,)).fetchone()['role']
    if role == 'admin':
        return {'admin': True, 'resources': None}
    grant = grants_for(conn, uid).get(tool, {})
    scope = grant.get('scope', 'none')
    if scope == 'none':
        raise DomainError('Seu usuário não tem acesso a esta ferramenta.', 403, 'forbidden')
    if scope == 'all':
        return {'admin': False, 'resources': None}
    resources = set(grant.get('resources', []))
    if scope == 'companies':
        resources = {name for name, cid in resource_bindings(conn, tool).items()
                     if company_access(conn, uid, cid)[0]}
    return {'admin': False, 'resources': resources}


def require_resource(access, name, operational):
    names = access['resources']
    if names is not None and (name not in names or name == operational):
        raise DomainError('Recurso não autorizado para este usuário.', 403, 'forbidden')


def assign_resource(conn, user, tool, name, cid):
    require(conn, user['id'], None, admin=True)
    if cid is not None and not conn.execute('SELECT 1 FROM companies WHERE id=?', (cid,)).fetchone():
        raise DomainError('Empresa não encontrada.', 404)
    bindings = resource_bindings(conn, tool)
    previous = bindings.get(name)
    if cid is None:
        bindings.pop(name, None)
    else:
        bindings[name] = cid
    write_meta(conn, f'tool_bindings:{tool}', bindings)
    audit(conn, None, user['username'], 'update', 'tool_resource', name,
          {'tool': tool, 'previous_company_id': previous, 'company_id': cid})


def forget_resource(conn, tool, name):
    # A deleted name can be created again. Drop previous name-based grants.
    bindings = resource_bindings(conn, tool)
    if name in bindings:
        del bindings[name]
        write_meta(conn, f'tool_bindings:{tool}', bindings)
    for row in conn.execute("SELECT key,value FROM meta WHERE key LIKE 'tool_grants:%'").fetchall():
        grants = json.loads(row['value'])
        grant = grants.get(tool, {})
        if name in grant.get('resources', []):
            grant['resources'].remove(name)
            write_meta(conn, row['key'], grants)
