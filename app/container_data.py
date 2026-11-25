"""Prepare operational volumes and advertise readiness to Compose."""
import json
import os
from pathlib import Path
import signal
import stat
import sys


def _private(descriptor, uid, gid, mode):
    info = os.fstat(descriptor)
    if (info.st_uid, info.st_gid) != (uid, gid):
        os.fchown(descriptor, uid, gid)
    if stat.S_IMODE(info.st_mode) != mode:
        os.fchmod(descriptor, mode)


def _directory(name, parent):
    try:
        os.mkdir(name, mode=0o700, dir_fd=parent)
    except FileExistsError:
        pass
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)


def _queue(descriptor, device, uid, gid):
    """Only the backup queue tree; never traverse links or other filesystems."""
    for name in os.listdir(descriptor):
        before = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
        directory = stat.S_ISDIR(before.st_mode)
        if (before.st_dev != device or not (directory or stat.S_ISREG(before.st_mode))
                or (not directory and before.st_nlink != 1)):
            raise ValueError('A fila de backups contém link, mount ou arquivo especial; confira o volume.')
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_DIRECTORY if directory else 0)
        child = os.open(name, flags, dir_fd=descriptor)
        try:
            current = os.fstat(child)
            if (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino):
                raise ValueError('A fila de backups mudou durante a preparação.')
            _private(child, uid, gid, 0o700 if directory else 0o600)
            if directory:
                _queue(child, device, uid, gid)
        finally:
            os.close(child)


def prepare(root=Path('/data'), uid=10001, gid=10001):
    root = Path(root)
    root.mkdir(mode=0o700, exist_ok=True)
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        device = os.fstat(descriptor).st_dev
        _private(descriptor, uid, gid, 0o700)
        queue = _directory('backup-control', descriptor)
        try:
            if os.fstat(queue).st_dev != device:
                raise ValueError('A fila de backups precisa pertencer ao volume do app.')
            _private(queue, uid, gid, 0o700)
            for name in ('work', 'restores'):
                child = _directory(name, queue)
                os.close(child)
            _queue(queue, device, uid, gid)
        finally:
            os.close(queue)
    finally:
        os.close(descriptor)
    return {'data_directory': str(root), 'owner': f'{uid}:{gid}', 'backup_directories': 'ready'}


def main():
    args = sys.argv[1:]
    serve = '--serve' in args
    args = [arg for arg in args if arg != '--serve']
    ready = Path('/run/escritura-init/ready')
    try:
        if os.geteuid() != 0:
            raise ValueError('A preparação deve ser executada pelo contêiner de inicialização.')
        if serve:
            ready.unlink(missing_ok=True)
        if args == ['--minio']:
            descriptor = os.open('/data', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                # Preserve ownership and modes within the existing MinIO store.
                _private(descriptor, 10001, 10001, 0o700)
            finally:
                os.close(descriptor)
            print('Volume do MinIO preparado para 10001:10001.', flush=True)
        elif not args:
            print(json.dumps(prepare()), flush=True)
        else:
            raise ValueError('Argumento de preparação desconhecido.')
        if serve:
            os.setgroups([])
            os.setgid(10001)
            os.setuid(10001)
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
            signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
            ready.touch(mode=0o600)
            while True:
                signal.pause()
    except (OSError, ValueError) as exc:
        print('Preparação do volume recusada: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
