"""Cria a identidade Ed25519 do distribuidor e assina atualizações offline."""
import argparse
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def keygen(directory, password):
    directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    encrypted = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.BestAvailableEncryption(password))
    with os.fdopen(os.open(directory / 'assinatura.pem', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as private:
        private.write(encrypted)
    (directory / 'distribuidor.pub').write_text(base64.b64encode(public).decode('ascii') + '\n', encoding='ascii')
    fingerprint = hashlib.sha256(public).hexdigest()
    (directory / 'impressao-digital.txt').write_text(fingerprint + '\n', encoding='ascii')
    return fingerprint


def sign(package, version, platform, private, password, output):
    key = serialization.load_pem_private_key(private.read_bytes(), password)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError('A chave precisa ser Ed25519.')
    with package.open('rb') as binary:
        digest = hashlib.file_digest(binary, 'sha256').hexdigest()
    manifest = json.dumps(dict(version=version, platform=platform, sha256=digest), separators=(',', ':'))
    envelope = dict(manifest=manifest, signature=base64.b64encode(key.sign(manifest.encode('utf-8'))).decode('ascii'))
    with output.open('x', encoding='utf-8') as f:
        json.dump(envelope, f, ensure_ascii=False)
        f.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    new = commands.add_parser('gerar-chave')
    new.add_argument('diretorio', type=Path)
    release = commands.add_parser('assinar')
    release.add_argument('executavel', type=Path)
    release.add_argument('--chave', required=True, type=Path)
    release.add_argument('--versao', required=True)
    release.add_argument('--plataforma', required=True, choices=['windows-x86_64', 'linux-x86_64', 'macos-x86_64', 'macos-aarch64'])
    release.add_argument('--saida', required=True, type=Path)
    args = parser.parse_args()
    password = getpass.getpass('Senha da chave de assinatura: ').encode()
    if args.command == 'gerar-chave':
        if not password or password != getpass.getpass('Confirme a senha: ').encode():
            parser.error('Informe e confirme a senha da chave.')
        print(keygen(args.diretorio, password))
    else:
        sign(args.executavel, args.versao, args.plataforma, args.chave, password, args.saida)


if __name__ == '__main__':
    main()
