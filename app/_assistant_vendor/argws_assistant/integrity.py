"""Verify the embedded artifact locally; no registry, Hub or remote service involved."""
import hashlib
import json
from pathlib import Path
from .contracts import Fault


def verify(package_root=None):
    root = Path(package_root) if package_root else Path(__file__).resolve().parent
    lock_path = root.parent / 'core.lock.json'
    if not lock_path.exists():
        raise Fault('core_integrity', 'O pacote do assistente não contém trava de integridade.', 503)
    lock = json.loads(lock_path.read_text())
    files = lock['files']
    from . import __version__
    if lock.get('version') != __version__ or lock.get('manifest') != '2.0':
        raise Fault('core_incompatible', 'Versão do assistente incompatível com o adaptador.', 503)
    for name, digest in files.items():
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise Fault('core_integrity', 'A integridade do pacote do assistente não confere.', 503)
    actual = {str(p.relative_to(root)) for p in root.rglob('*')
              if p.is_file() and '__pycache__' not in p.parts and p.suffix in {'.py', '.js', '.css'}}
    if actual != set(files) or hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest() != lock['sha256']:
        raise Fault('core_integrity', 'O conteúdo do pacote do assistente mudou.', 503)
    return {key: lock[key] for key in ('version', 'revision', 'sha256', 'manifest')}
