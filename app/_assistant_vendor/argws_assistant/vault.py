"""Private original/artifact storage used by a host; the engine sees references only."""
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import os

from .contracts import Fault

MIMES = {'xml': 'application/xml', 'pdf': 'application/pdf', 'csv': 'text/csv; charset=utf-8', 'png': 'image/png',
         'jpeg': 'image/jpeg', 'webp': 'image/webp'}


class Vault:
    def __init__(self, store, cipher):
        self.store, self.cipher = store, cipher
        self.root = store.root / 'originals'
        self.root.mkdir(mode=0o700, exist_ok=True)

    def put(self, context, raw, *, name, kind, conversation, object_kind='attachment', operation=None, metadata=None):
        self.store.check(context)
        digest = sha256(raw).hexdigest()
        key = sha256((context.scope+conversation+digest+str(operation)).encode()).hexdigest()
        # Content-addressed private namespace. Never use the submitted filename as a path.
        path = self.root / key
        if not path.exists():
            temporary = self.root / (str(uuid4())+'.part')
            try:
                with temporary.open('xb') as output:
                    os.chmod(temporary, 0o600)
                    output.write(self.cipher.encrypt(raw))
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        return self.store.create(context, object_kind, {'conversation': conversation, 'name': name, 'kind': kind,
            'sha256': digest, 'size': len(raw), 'operation': operation, **(metadata or {})},
            dedupe=key, status='attached' if object_kind == 'attachment' else 'ready', private={'key': key})

    def read(self, context, ident, object_kind='attachment'):
        row = self.store.get(context, object_kind, ident)
        key = self.store.private(context, object_kind, ident)['key']
        import re
        if not re.fullmatch(r'[a-f0-9]{64}', key):
            raise Fault('attachment_integrity', 'Referência privada inválida.', 409)
        try:
            raw = self.cipher.decrypt((self.root / key).read_bytes())
        except Exception:
            raise Fault('attachment_integrity', 'Arquivo privado indisponível ou corrompido.', 409) from None
        if len(raw) != row['size'] or sha256(raw).hexdigest() != row['sha256']:
            raise Fault('attachment_integrity', 'Integridade do arquivo inválida.', 409)
        return raw, MIMES[row['kind']], row['name']

    def delete_conversation(self, context, ident, revision):
        import re
        keys = self.store.delete_conversation(context, ident, revision)
        for key in keys:
            if re.fullmatch(r'[a-f0-9]{64}', key):
                (self.root / key).unlink(missing_ok=True)


def local_cipher(root):
    """Installation-owned encryption key, generated once; no external account/env needed.

    Backup/restore must include this key with the private state. It is never shipped
    in an application package, logged, or returned by an API.
    """
    from cryptography.fernet import Fernet
    path = Path(root) / 'vault.key'
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descriptor, 'wb') as file:
            file.write(Fernet.generate_key())
            file.flush()
            os.fsync(file.fileno())
    return Fernet(path.read_bytes())
