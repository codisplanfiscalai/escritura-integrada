"""Volume preparation preserves bytes and confines ownership changes to the queue."""
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import unittest

from app.container_data import prepare


@unittest.skipUnless(os.name == 'posix', 'O preparador roda no contêiner Linux.')
class ContainerDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp) / 'data'
        self.uid, self.gid = os.getuid(), os.getgid()

    def prepare(self):
        return prepare(self.root, self.uid, self.gid)

    def test_fresh_volume_creates_private_directories_and_is_repeatable(self):
        self.assertEqual('ready', self.prepare()['backup_directories'])
        paths = [self.root, self.root/'backup-control', self.root/'backup-control/work',
                 self.root/'backup-control/restores']
        before = {p: p.stat() for p in paths}
        self.prepare()
        for path in paths:
            current = path.stat()
            self.assertEqual(0o700, stat.S_IMODE(current.st_mode))
            self.assertEqual((self.uid,self.gid), (current.st_uid,current.st_gid))
            self.assertEqual(before[path].st_ino, current.st_ino)
            self.assertEqual(before[path].st_ctime_ns, current.st_ctime_ns)

    def test_existing_queue_preserves_contents_and_does_not_change_other_app_files(self):
        queue = self.root/'backup-control/work/previous'
        queue.mkdir(parents=True)
        item = queue/'archive.bin'
        item.write_bytes(b'previous-backup\x00\xff')
        item.chmod(0o644)
        original = self.root/'original.xml'
        original.write_bytes(b'<NFe>preserved</NFe>')
        original.chmod(0o640)
        before = original.stat()
        digest = hashlib.sha256(item.read_bytes()).digest()
        inode = item.stat().st_ino
        self.root.chmod(0o555)
        self.prepare()
        self.assertEqual(digest, hashlib.sha256(item.read_bytes()).digest())
        self.assertEqual(inode, item.stat().st_ino)
        self.assertEqual(0o600, stat.S_IMODE(item.stat().st_mode))
        self.assertEqual(before, original.stat())
        self.assertEqual(b'<NFe>preserved</NFe>', original.read_bytes())

    def test_queue_symlink_is_refused_without_touching_its_destination(self):
        outside = Path(self.temp)/'outside'
        outside.mkdir()
        self.root.mkdir()
        (self.root/'backup-control').symlink_to(outside, target_is_directory=True)
        before = outside.stat()
        with self.assertRaises(OSError):
            self.prepare()
        self.assertEqual(before, outside.stat())

    def test_nested_links_and_special_files_are_refused(self):
        self.prepare()
        queue = self.root/'backup-control'
        outside = Path(self.temp)/'outside.bin'
        outside.write_bytes(b'preserved')
        before = outside.stat()
        link = queue/'link'
        link.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.prepare()
        link.unlink()
        os.link(outside, link)
        with self.assertRaises(ValueError):
            self.prepare()
        link.unlink()
        os.mkfifo(link)
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertEqual(before.st_mode, outside.stat().st_mode)
        self.assertEqual(b'preserved', outside.read_bytes())

    def test_directory_placeholders_and_root_symlinks_are_refused(self):
        self.root.mkdir()
        queue = self.root/'backup-control'
        queue.write_bytes(b'not a directory')
        with self.assertRaises(OSError):
            self.prepare()
        self.assertEqual(b'not a directory', queue.read_bytes())
        queue.unlink()
        outside = Path(self.temp)/'outside'
        outside.mkdir()
        self.root.rmdir()
        self.root.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            self.prepare()
        self.assertEqual([], list(outside.iterdir()))
