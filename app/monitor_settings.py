"""Configuração fiscal por instalação do Monitor Escriture."""
import json
from pathlib import PurePosixPath, PureWindowsPath

from .core import DomainError
from .reception_service import UF_CODES

SERVICES = ('NF-e', 'CT-e', 'NFS-e', 'RS NF-e', 'RS NFC-e', 'RS CT-e', 'SC NF-e')
def location(state):
    state = (state or '').strip().upper()
    return {"state":state, "uf":UF_CODES.get(state, "")}


def effective(policy, uf):
    if not policy:
        return None
    services = [s for s in policy["services"] if
                (uf or s == 'NFS-e') and (not s.startswith('RS ') or uf == '43')
                and (not s.startswith('SC ') or uf == '42')]
    return dict(policy, uf=uf, services=services)


DDL = """
CREATE TABLE IF NOT EXISTS monitor_settings (
 credential TEXT PRIMARY KEY REFERENCES sync_installations(credential) ON DELETE CASCADE,
 version INTEGER NOT NULL, policy TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS monitor_computers (
 credential TEXT PRIMARY KEY REFERENCES sync_installations(credential) ON DELETE CASCADE,
 folders TEXT NOT NULL);
"""


def folder_paths(paths, platform=None):
    if not isinstance(paths, list) or len(paths) > 64:
        raise DomainError('Informe até 64 pastas de captura.', 422)
    result = []
    for path in paths:
        if not isinstance(path, str) or not 1 <= len(path) <= 1024 or any(ord(c) < 32 for c in path):
            raise DomainError('Caminho de captura inválido.', 422)
        value = path.strip()
        posix = platform in ('linux', 'macos') or (platform is None and value.startswith('/') and not value.startswith('//'))
        folder = PurePosixPath(value) if posix else PureWindowsPath(value)
        if not folder.is_absolute() or '..' in folder.parts or folder.drive.startswith(('\\\\?', '\\\\.')):
            raise DomainError('Informe um caminho absoluto da estação ou do compartilhamento UNC.', 422)
        result.append(str(folder))
    return list(dict.fromkeys(result))


def validate(value):
    if not isinstance(value, dict) or set(value) - {'folders','nfce_ba_svrs'} != {'mode', 'services', 'uf', 'science'}:
        raise DomainError('Confira os parâmetros da instalação.', 422)
    mode, services, uf, science = (value[k] for k in ('mode', 'services', 'uf', 'science'))
    if mode not in ('local', 'server') or type(science) is not bool or not isinstance(services, list):
        raise DomainError('Configuração fiscal inválida.', 422)
    if any(item not in SERVICES for item in services) or len(services) != len(set(services)):
        raise DomainError('Selecione serviços fiscais válidos.', 422)
    if uf not in ['', *UF_CODES.values()] or (mode == 'local' and any(s != 'NFS-e' for s in services) and not uf):
        raise DomainError('Preencha a UF no cadastro do estabelecimento para habilitar esta consulta.', 422)
    if mode == 'server' and services:
        raise DomainError('Configure os serviços do servidor em Recepção fiscal.', 422)
    if any(s.startswith('RS ') and uf != '43' or s.startswith('SC ') and uf != '42' for s in services):
        raise DomainError('O serviço estadual deve corresponder à UF do estabelecimento.', 422)
    from .nfce_download_policy import normalize
    nfce = normalize(value["nfce_ba_svrs"], mode, uf) if "nfce_ba_svrs" in value else None
    return dict(mode=mode, services=services, uf=uf, science=science, **({"nfce_ba_svrs":nfce} if nfce is not None else {}),
                folders=folder_paths(value["folders"]) if value.get("folders") is not None else None)


def write(conn, ident, policy, version):
    if isinstance(policy, dict) and "nfce_ba_svrs" not in policy and version:
        previous = conn.execute("SELECT policy FROM monitor_settings WHERE credential=?", (ident,)).fetchone()
        saved = json.loads(previous[0]) if previous else {}
        if "nfce_ba_svrs" in saved:
            policy = dict(policy, nfce_ba_svrs=saved["nfce_ba_svrs"])
    policy = validate(policy)
    if type(version) is not int or version < 0:
        raise DomainError('Versão da configuração inválida.', 422)
    value = json.dumps(policy)
    if version == 0:
        result = conn.execute('INSERT INTO monitor_settings(credential,version,policy) VALUES(?,1,?) '
                              'ON CONFLICT(credential) DO NOTHING', (ident, value))
    else:
        result = conn.execute('UPDATE monitor_settings SET policy=?, version=version+1 WHERE credential=? AND version=?',
                              (value, ident, version))
    if result.rowcount != 1:
        raise DomainError('A configuração foi alterada. Recarregue a instalação antes de salvar.', 409)
