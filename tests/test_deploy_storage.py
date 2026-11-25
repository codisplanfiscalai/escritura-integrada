"""Safe storage preparation/cold-copy contracts; real Compose is smoke_storage.py."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deploy_storage as storage


@unittest.skipUnless(os.name == "posix", "Filesystem worker runs inside Linux Docker, not on the Windows host.")
class FilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        probe = mock.patch.object(storage, "probe_app_image", return_value={"permissions_ok": True, "identity": {"uid": 10001, "gid": 10001}})
        self.probe = probe.start()
        self.addCleanup(probe.stop)
        root = Path(self.temporary.name)
        self.project = root / "stack"
        self.project.mkdir()
        self.source = root / "source"
        self.plan = {"schema": storage.SCHEMA, "project": "synthetic-develop", "directory": str(self.project),
                     "helper_image": "sha256:" + "a" * 64, "compose_file": str(self.project / "compose.named.yaml"),
                     "sources": {name: {"name": "synthetic-" + name, "logical": name + "-data", "created_at": "synthetic"}
                                 for name in storage.TARGETS}}
        for name in storage.TARGETS:
            folder = self.source / name
            (folder / "nested").mkdir(parents=True)
            (folder / "nested/document.xml").write_bytes(b"<NFe>ficticia\x00\xff</NFe>\r\n")
            (folder / "empty").write_bytes(b"")
            os.chmod(folder / "nested/document.xml", 0o640)
            os.utime(folder / "nested/document.xml", ns=(1700000000123456789, 1700000000123456789))
        os.link(self.source / "app/nested/document.xml", self.source / "app/hardlink.xml")
        self.before = {name: storage.inventory(self.source / name) for name in storage.TARGETS}
        self.target = self.project / "data/synthetic-develop"

    def worker(self, plan, action, stage=None):
        return storage.filesystem_action(self.project, {"plan": plan, "action": action, "stage": stage}, self.source)

    def assert_originals(self):
        for name, expected in self.before.items():
            self.assertEqual(storage.inventory(self.source / name), expected)

    def test_copy_verify_preserves_all_bytes_metadata_and_hardlinks(self):
        with mock.patch.object(storage, "assert_stopped"), mock.patch.object(storage, "worker", side_effect=self.worker):
            self.assertTrue(storage.execute(self.plan)["verified"])
            self.assertTrue(storage.execute(self.plan, verify=True)["original_volumes_preserved"])
        self.assert_originals()
        for name, expected in self.before.items():
            self.assertEqual(storage.inventory(self.target / name), expected)
        self.assertEqual((self.target / "app/hardlink.xml").stat().st_ino,
                         (self.target / "app/nested/document.xml").stat().st_ino)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.target / ".storage-manifest.json").stat().st_mode), 0o600)

    def test_existing_empty_destination_and_file_are_never_replaced(self):
        self.target.mkdir(parents=True)
        inode = self.target.stat().st_ino
        with self.assertRaisesRegex(storage.StorageError, "Destino já existe"):
            self.worker(self.plan, "stage")
        self.assertEqual(self.target.stat().st_ino, inode)
        self.target.rmdir()
        self.target.write_bytes(b"do-not-touch")
        with self.assertRaises(storage.StorageError):
            self.worker(self.plan, "stage")
        self.assertEqual(self.target.read_bytes(), b"do-not-touch")
        self.assert_originals()

    def test_copy_failure_rolls_back_only_staging(self):
        real = storage.copy_tree
        def fail(source, target):
            if source.name == "postgres":
                raise OSError("Synthetic full disk after two copied services")
            return real(source, target)
        with mock.patch.object(storage, "copy_tree", side_effect=fail), self.assertRaises(OSError):
            self.worker(self.plan, "stage")
        self.assertFalse(self.target.exists())
        self.assertEqual(list((self.project / "data").iterdir()), [])
        self.assert_originals()

    def test_late_writer_aborts_staging_without_publishing(self):
        with mock.patch.object(storage, "assert_stopped", side_effect=[None, storage.StorageError("writer")]), \
                mock.patch.object(storage, "worker", side_effect=self.worker), self.assertRaisesRegex(storage.StorageError, "writer"):
            storage.execute(self.plan)
        self.assertFalse(self.target.exists())
        self.assertEqual(list((self.project / "data").iterdir()), [])
        self.assert_originals()

    def test_incompatible_app_permissions_abort_without_publishing_or_chowning_source(self):
        self.probe.return_value = {"permissions_ok": False, "identity": {"uid": 10001, "gid": 10001}}
        with mock.patch.object(storage, "assert_stopped"), mock.patch.object(storage, "worker", side_effect=self.worker), \
                self.assertRaisesRegex(storage.StorageError, "Pré-validação app UID/GID 10001:10001 recusada"):
            storage.execute(self.plan)
        self.assertFalse(self.target.exists())
        self.assertEqual(list((self.project / "data").iterdir()), [])
        self.assert_originals()

    def test_probe_directory_mtime_is_restored(self):
        def probe(image, source, **kwargs):
            path = Path(source) / ".probe"
            path.mkdir(); path.rmdir()
            return {"permissions_ok": True, "identity": {"uid": 10001, "gid": 10001}}
        self.probe.side_effect = probe
        with mock.patch.object(storage, "assert_stopped"), mock.patch.object(storage, "worker", side_effect=self.worker):
            result = storage.execute(self.plan)
        self.assertTrue(result["app_permissions_verified"])
        self.assertFalse(result["runtime_health_verified"])
        self.assertEqual(storage.inventory(self.target / "app"), self.before["app"])
        self.assert_originals()

    def test_probe_content_change_aborts_without_hiding_it_as_directory_mtime(self):
        def probe(image, source, **kwargs):
            (Path(source) / 'unexpected-file').write_bytes(b'synthetic unexpected mutation')
            return {'permissions_ok': True, 'identity': {'uid': 10001, 'gid': 10001}}
        self.probe.side_effect = probe
        with mock.patch.object(storage, 'assert_stopped'), mock.patch.object(storage, 'worker', side_effect=self.worker), \
                self.assertRaisesRegex(storage.StorageError, 'além de mtimes'):
            storage.execute(self.plan)
        self.assertFalse(self.target.exists())
        self.assertEqual(list((self.project / 'data').iterdir()), [])
        self.assert_originals()

    def test_corrupted_copy_prevents_commit_and_execute_cleans_staging(self):
        def corrupt(plan, action, stage=None):
            if action == "commit":
                (self.project / "data" / stage / "app/empty").write_bytes(b"corrupt")
            return self.worker(plan, action, stage)
        with mock.patch.object(storage, "assert_stopped"), mock.patch.object(storage, "worker", side_effect=corrupt), \
                self.assertRaisesRegex(storage.StorageError, "Destino divergiu"):
            storage.execute(self.plan)
        self.assertFalse(self.target.exists())
        self.assertEqual(list((self.project / "data").iterdir()), [])
        self.assert_originals()

    def test_exclusive_publish_refuses_destination_created_after_staging(self):
        stage = self.worker(self.plan, "stage")["stage"]
        self.target.mkdir()
        marker = self.target / "existing"
        marker.write_bytes(b"keep")
        with self.assertRaisesRegex(storage.StorageError, "Destino já existe"):
            self.worker(self.plan, "commit", stage)
        self.assertEqual(marker.read_bytes(), b"keep")
        self.worker(self.plan, "abort", stage)
        self.assert_originals()

    def test_source_change_after_copy_is_detected_without_publishing(self):
        stage = self.worker(self.plan, "stage")["stage"]
        (self.source / "redis/empty").write_bytes(b"new-write")
        with self.assertRaisesRegex(storage.StorageError, "Origem mudou"):
            self.worker(self.plan, "commit", stage)
        self.assertFalse(self.target.exists())
        self.worker(self.plan, "abort", stage)
        self.assertEqual((self.source / "redis/empty").read_bytes(), b"new-write")

    def test_symlinks_special_files_and_symlink_parent_are_refused(self):
        link = self.source / "app/external"
        link.symlink_to(self.source / "redis", target_is_directory=True)
        with self.assertRaisesRegex(storage.StorageError, "Link simbólico"):
            self.worker(self.plan, "stage")
        link.unlink()
        fifo = self.source / "app/fifo"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(storage.StorageError, "arquivo especial"):
            self.worker(self.plan, "stage")
        fifo.unlink()
        (self.project / "data").rmdir()
        (self.project / "data").symlink_to(self.source, target_is_directory=True)
        with self.assertRaisesRegex(storage.StorageError, "link simbólico"):
            self.worker(self.plan, "stage")
        self.assertFalse((self.source / "synthetic-develop").exists())

    def test_verify_refuses_other_project_and_changed_destination(self):
        self.worker(self.plan, "commit", self.worker(self.plan, "stage")["stage"])
        other = copy.deepcopy(self.plan)
        other["helper_image"] = "sha256:" + "b" * 64
        with self.assertRaisesRegex(storage.StorageError, "outro plano"):
            self.worker(other, "verify")
        (self.target / "mysql/empty").write_bytes(b"changed")
        with self.assertRaisesRegex(storage.StorageError, "Destino divergiu"):
            self.worker(self.plan, "verify")
        self.assert_originals()

    def test_only_known_mysql_runtime_socket_link_is_copied_without_following(self):
        link = self.source / "mysql/mysql.sock"
        link.symlink_to("/var/run/mysqld/mysqld.sock")
        before = storage.inventory(self.source / "mysql")
        self.worker(self.plan, "commit", self.worker(self.plan, "stage")["stage"])
        self.assertTrue((self.target / "mysql/mysql.sock").is_symlink())
        self.assertEqual(os.readlink(self.target / "mysql/mysql.sock"), "/var/run/mysqld/mysqld.sock")
        self.assertEqual(storage.inventory(self.target / "mysql"), before)
        link.unlink()
        link.symlink_to("/etc/shadow")
        with self.assertRaises(storage.StorageError):
            storage.inventory(self.source / "mysql")


class PlanTests(unittest.TestCase):
    def test_existing_bind_is_refused_with_preservation_route_without_copying_backup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            compose = root / "compose.current.yaml"
            compose.write_text("synthetic")
            config = {"name": "develop", "services": {name: {} for name in storage.TARGETS}}
            config["services"]["app"]["volumes"] = [{"type": "bind", "source": str(root / "data/app"), "target": "/data"}]
            with mock.patch.object(storage, "image_id", return_value="sha256:" + "a" * 64), \
                    mock.patch.object(storage, "docker", return_value=json.dumps(config)), \
                    mock.patch.object(storage, "volume_info") as volumes, mock.patch.object(storage, "worker") as worker, \
                    self.assertRaisesRegex(storage.StorageError, "ESCRITURA_APP_DATA_BIND"):
                storage.make_plan(root, "develop", "synthetic", compose)
            volumes.assert_not_called()
            worker.assert_not_called()
            self.assertFalse((root / "data").exists())

    def test_project_traversal_and_remote_daemon_are_refused(self):
        for name in ("../production", "", "/tmp/stack", "UPPER", "a/b", "a,b"):
            with self.subTest(name=name), self.assertRaises(storage.StorageError):
                storage.project_name(name)
        with mock.patch.dict(os.environ, {"DOCKER_HOST": "ssh://host"}, clear=True), \
                mock.patch.object(storage, "docker") as docker, self.assertRaises(storage.StorageError):
            storage.local_daemon()
        docker.assert_not_called()

    def test_init_refuses_existing_stack(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(storage, "image_id", return_value="sha256:" + "a" * 64), \
                mock.patch.object(storage, "docker", return_value="existing-container\n"), self.assertRaisesRegex(storage.StorageError, "já tem"):
            storage.make_plan(root, "existing", "synthetic")

    def test_init_refuses_custom_bind_instead_of_preparing_wrong_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'compose.yaml').write_text('synthetic')
            def docker(*args, **kwargs):
                if args[0] in {'ps', 'volume'}: return ''
                return json.dumps({'services': {'app': {'volumes': [{'type': 'bind', 'source': str(root / 'data/app'), 'target': '/data'}]}}})
            with mock.patch.object(storage, 'image_id', return_value='sha256:' + 'a'*64), \
                    mock.patch.object(storage, 'docker', side_effect=docker), \
                    mock.patch.object(storage, 'bind_configuration', return_value=('synthetic','./data/app')), \
                    self.assertRaisesRegex(storage.StorageError, 'layout padrão novo'):
                storage.make_plan(root, 'synthetic', 'synthetic')
            self.assertFalse((root / 'data').exists())

    def test_foreign_or_nonlocal_volumes_are_refused(self):
        value = {"Driver": "local", "Options": None, "CreatedAt": "test",
                 "Labels": {"com.docker.compose.project": "develop", "com.docker.compose.volume": "app-data"}}
        for mutation in ({"Driver": "nfs"}, {"Options": {"device": "/other"}}, {"Labels": {"com.docker.compose.project": "production"}}):
            with mock.patch.object(storage, "docker", return_value=json.dumps([{**value, **mutation}])), self.assertRaises(storage.StorageError):
                storage.volume_info("original", "develop", "app-data")

    def test_plan_resolves_actual_volume_names_and_omits_secrets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            compose = root / "compose.named.yaml"
            compose.write_text("synthetic")
            config = {"name": "develop", "services": {}, "volumes": {}}
            for name, target in storage.TARGETS.items():
                logical = name + "-data"
                config["services"][name] = {"image": "registry.invalid/tag-that-moved", "environment": {"PASSWORD": "SYNTHETIC_SECRET"},
                                             "volumes": [{"type": "volume", "source": logical, "target": target}]}
                config["volumes"][logical] = {"name": "actual-prefix_" + logical}
            config['services']['app']['volumes'].append({'type':'volume','source':'reception_vault','target':'/run/escritura/reception-vault'})
            config['volumes']['reception_vault']={'name':'actual-prefix_reception_vault'}
            selected = []
            def docker(*args, **kwargs):
                if args[0] == "compose": return json.dumps(config)
                if args[0] == "ps":
                    selected[:] = [args[-1].split("=")[-1]]
                    return "existing"
                name = selected[0]
                return json.dumps([{"Image": "sha256:" + "b" * 64,
                                    "Mounts": [{"Type": "volume", "Destination": storage.TARGETS[name], "Name": "actual-prefix_" + name + "-data"}] +
                                    ([{'Type':'volume','Destination':'/run/escritura/reception-vault','Name':'actual-prefix_reception_vault'}] if name=='app' else [])}])
            with mock.patch.object(storage, "image_id", side_effect=lambda value: value if storage.IMAGE_ID.fullmatch(value) else "sha256:" + "a" * 64) as images, \
                    mock.patch.object(storage, "docker", side_effect=docker), \
                    mock.patch.object(storage, "volume_info", side_effect=lambda n, p, l: {"name": n, "logical": l, "created_at": "test"}):
                plan = storage.make_plan(root, "develop", "synthetic", compose)
            self.assertEqual(plan["sources"]["app"]["name"], "actual-prefix_app-data")
            self.assertEqual('actual-prefix_reception_vault',plan['preserved_volumes']['reception_vault']['name'])
            self.assertNotIn('reception_vault',plan['sources'])
            self.assertNotIn("SYNTHETIC_SECRET", json.dumps(plan))
            self.assertNotIn("environment", json.dumps(plan))
            lock = storage.image_lock(plan)
            self.assertEqual(set(lock), {"services"})
            self.assertTrue(all(value == {"image": "sha256:" + "b" * 64, "pull_policy": "never"}
                                for value in lock["services"].values()))
            self.assertFalse(any(call.args[0] == "registry.invalid/tag-that-moved" for call in images.call_args_list))
            config['services']['app-data-init'] = {
                'volumes':[dict(config['services']['app']['volumes'][0])]}
            with mock.patch.object(storage, 'image_id', return_value='sha256:'+'b'*64), \
                    mock.patch.object(storage, 'docker', side_effect=docker), \
                    mock.patch.object(storage, 'volume_info', side_effect=lambda n,p,l: {'name':n,'logical':l,'created_at':'test'}):
                prepared = storage.make_plan(root, 'develop', 'synthetic', compose)
            self.assertEqual(prepared['images']['app'], prepared['images']['app-data-init'])
            self.assertEqual(storage.image_lock(prepared)['services']['app'],
                             storage.image_lock(prepared)['services']['app-data-init'])
            config['services']['app-data-init']['volumes'][0]['source'] = 'postgres-data'
            with mock.patch.object(storage, 'image_id', return_value='sha256:'+'b'*64), \
                    mock.patch.object(storage, 'docker', return_value=json.dumps(config)), \
                    self.assertRaisesRegex(storage.StorageError, 'mesmo volume'):
                storage.make_plan(root, 'develop', 'synthetic', compose)
            config['services'].pop('app-data-init')
            # The right project label alone does not permit swapping app and Redis volumes.
            config["services"]["app"]["volumes"].pop()  # Test original cross-service guard independently.
            config["services"]["app"]["volumes"][0]["source"] = "redis-data"
            with mock.patch.object(storage, "image_id", return_value="sha256:" + "a" * 64), \
                    mock.patch.object(storage, "docker", return_value=json.dumps(config)), self.assertRaisesRegex(storage.StorageError, "entre serviços"):
                storage.make_plan(root, "develop", "synthetic", compose)

    def test_plan_refuses_compose_that_disagrees_with_existing_container_mount(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            compose = root / "compose.named.yaml"
            compose.write_text("synthetic")
            config = {"name": "develop", "services": {
                name: {"volumes": [{"type": "volume", "source": name + "-data", "target": target}]}
                for name, target in storage.TARGETS.items()}, "volumes": {"app-data": {"name": "expected"}}}
            def docker(*args, **kwargs):
                if args[0] == "compose": return json.dumps(config)
                if args[0] == "ps": return "existing"
                return json.dumps([{"Mounts": [{"Type": "volume", "Destination": "/data", "Name": "other-data"}]}])
            with mock.patch.object(storage, "image_id", return_value="sha256:" + "a" * 64), \
                    mock.patch.object(storage, "docker", side_effect=docker), \
                    mock.patch.object(storage, "volume_info", return_value={"name": "expected"}), self.assertRaisesRegex(storage.StorageError, "diverge do mount"):
                storage.make_plan(root, "develop", "synthetic", compose)

    def test_running_paused_and_restarting_writers_and_volume_replacement_are_refused(self):
        plan = {"project": "develop", "sources": {"app": {"name": "original", "logical": "app-data", "created_at": "old"}}}
        for state in ("running", "paused", "restarting"):
            with mock.patch.object(storage, "docker", side_effect=["container", json.dumps([{"State": {"Status": state}}])]), \
                    self.assertRaisesRegex(storage.StorageError, "ativo"):
                storage.assert_stopped(plan)
        with mock.patch.object(storage, "docker", return_value=""), \
                mock.patch.object(storage, "volume_info", return_value={"created_at": "new"}), self.assertRaisesRegex(storage.StorageError, "identidade"):
            storage.assert_stopped(plan)


@unittest.skipUnless(os.name == "posix", "Permission worker runs inside Linux containers.")
class AppPermissionTests(unittest.TestCase):
    def test_root_identity_is_refused_without_privileged_permission_probe(self):
        with mock.patch.object(storage.os, "geteuid", return_value=0), mock.patch.object(Path, "mkdir") as mkdir:
            result = storage.app_permissions(Path("/nonexistent-fixture"))
        self.assertFalse(result["permissions_ok"])
        self.assertEqual(result["identity_error"], "root_runtime_refused")
        mkdir.assert_not_called()

    def test_missing_database_blocks_existing_bind_but_not_new_install_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            self.assertFalse(storage.app_permissions(path)["permissions_ok"])
            self.assertTrue(storage.app_permissions(path, database_required=False)["permissions_ok"])
            self.assertEqual(list(path.iterdir()), [])

    def test_wal_and_backup_denials_are_reported_without_writing_database_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "backups").mkdir()
            files = [path / "escritura.sqlite3", path / "escritura.sqlite3-wal", path / "escritura.sqlite3-shm", path / "backups/old.sqlite3"]
            for file in files:
                file.write_bytes(b"synthetic-bytes")
            real_open = storage.os.open
            def denied(file, flags, *args, **kwargs):
                if str(file).endswith(("-wal", "old.sqlite3")):
                    raise PermissionError(13, "synthetic permission denial")
                return real_open(file, flags, *args, **kwargs)
            with mock.patch.object(storage.os, "open", side_effect=denied):
                result = storage.app_permissions(path)
            self.assertFalse(result["permissions_ok"])
            self.assertTrue(result["checks"]["database"]["read"])
            self.assertFalse(result["checks"]["wal"]["read"])
            self.assertFalse(result["checks"]["wal"]["write"])
            self.assertIn("old.sqlite3", result["checks"]["backups"]["unreadable_entries"])
            for file in files:
                self.assertEqual(file.read_bytes(), b"synthetic-bytes")
            self.assertFalse(any(p.name.startswith(".escritura-preflight-") for p in path.rglob("*")))


class AppCheckProtocolTests(unittest.TestCase):
    def test_probe_uses_exact_image_user_without_root_override_or_added_capabilities(self):
        value = {"permissions_ok": False, "identity": {"uid": 10001, "gid": 10001}}
        with mock.patch.object(storage, "image_id", return_value="sha256:" + "a" * 64), \
                mock.patch.object(storage, "docker", return_value=json.dumps(value)) as docker:
            self.assertEqual(storage.probe_app_image("synthetic", "/stack/data/app"), value)
        command = docker.call_args.args
        self.assertNotIn("--user", command)
        self.assertNotIn("--cap-add", command)
        self.assertIn("--cap-drop", command)
        self.assertIn("sha256:" + "a" * 64, command)
        self.assertIn('_app_check', command)
        self.assertIn('def app_permissions(', docker.call_args.kwargs['stdin'])
        self.assertNotIn('/tool/storage.py', command)  # A private host script need not be readable by UID 10001.

    def test_permissions_success_is_not_started_or_recovery_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            compose = Path(temporary) / "compose.yaml"
            compose.write_text("synthetic")
            image = "sha256:" + "a" * 64
            state = {"Status": "exited", "Running": False, "Health": {"Status": "unhealthy"}}
            configured_user = ["10001:10001"]
            def docker(*args, **kwargs):
                if args[0] == "compose":
                    return json.dumps({"services": {"app": {"volumes": [{"type": "bind", "source": "/stack/data/app", "target": "/data"}]}}})
                if args[0] == "ps": return "container"
                if args[0] == "inspect":
                    return json.dumps([{"Image": image, "Config": {"User": configured_user[0]},
                                        "Mounts": [{"Type": "bind", "Source": "/stack/data/app", "Destination": "/data", "RW": True}], "State": state}])
                if args[0] == "image": return json.dumps([{"Id": image, "Os": "linux", "Config": {"User": "10001:10001"}}])
                if args[0] == "exec": return "ok"
                self.fail("Unexpected mutation")
            with mock.patch.object(storage, "docker", side_effect=docker), \
                    mock.patch.object(storage, "probe_app_image", return_value={"permissions_ok": True, "identity": {"uid": 10001, "gid": 10001}}):
                before = storage.check_app(compose, "synthetic")
                self.assertEqual(before["status"], "permissions_passed")
                self.assertFalse(before["health_checked"])
                self.assertFalse(before["recovery_complete"])
                self.assertEqual(storage.check_app(compose, "synthetic", True)["status"], "runtime_not_ready")
                state.update(Status="running", Running=True, Health={"Status": "healthy"})
                after = storage.check_app(compose, "synthetic", True)
                self.assertEqual(after["status"], "runtime_healthy")
                self.assertFalse(after["recovery_complete"])
                self.assertEqual(after["interface_validation"], "pending")
                configured_user[0] = "0:0"
                with self.assertRaisesRegex(storage.StorageError, "sobrescreve USER"):
                    storage.check_app(compose, "synthetic")


class BindSelectionTests(unittest.TestCase):
    @staticmethod
    def database(path):
        import sqlite3
        connection = sqlite3.connect(path)
        try:
            with connection:
                connection.execute('CREATE TABLE synthetic_fixture(value INTEGER)')
        finally:
            # The transaction context manager commits/rolls back; it does not close.
            connection.close()

    def test_database_fixture_closes_connection_before_cleanup(self):
        import sqlite3
        connect = sqlite3.connect
        opened = []
        def tracked(*args, **kwargs):
            connection = connect(*args, **kwargs)
            opened.append(connection)
            return connection
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / 'fixture.sqlite3'
            with mock.patch('sqlite3.connect', side_effect=tracked):
                self.database(database)
            try:
                self.assertEqual(len(opened), 1)
                with self.assertRaises(sqlite3.ProgrammingError):
                    opened[0].execute('SELECT 1')
                database.unlink()
            finally:
                for connection in opened:
                    connection.close()

    def test_only_existing_database_layout_is_selected_without_writes(self):
        for source in ('./data/app', './data/develop/app'):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary); folder=root/source; folder.mkdir(parents=True)
                db=folder/'escritura.sqlite3'; self.database(db); db.chmod(0o600)
                before=db.read_bytes(),db.stat().st_mtime_ns,stat.S_IMODE(db.stat().st_mode)
                selected=storage.select_app_bind(root,'develop')
                self.assertEqual(selected['source'],source)
                self.assertEqual(before,(db.read_bytes(),db.stat().st_mtime_ns,stat.S_IMODE(db.stat().st_mode)))

    def test_both_paths_refuse_even_if_one_is_empty_and_explicit_wins(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            for source in ('./data/app','./data/develop/app'):
                (root/source).mkdir(parents=True)
            self.database(root/'data/app/escritura.sqlite3')
            with self.assertRaisesRegex(storage.StorageError,'ambíguo'):
                storage.select_app_bind(root,'develop')
            self.assertEqual(storage.select_app_bind(root,'develop','./data/app')['source'],'./data/app')
            with self.assertRaisesRegex(storage.StorageError,'sem escritura.sqlite3'):
                storage.select_app_bind(root,'develop','./data/develop/app')

    def test_absent_and_empty_paths_never_create_an_app_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            with self.assertRaises(storage.StorageError): storage.select_app_bind(root,'develop')
            self.assertEqual(list(root.iterdir()),[])
            self.assertEqual(storage.select_app_bind(root,'develop',fresh=True)['source'],'./data/develop/app')
            self.assertEqual(list(root.iterdir()),[])
            (root/'data/app').mkdir(parents=True)
            with self.assertRaises(storage.StorageError): storage.select_app_bind(root,'develop')
            with self.assertRaises(storage.StorageError): storage.select_app_bind(root,'develop',fresh=True)
            self.assertFalse((root/'data/develop').exists())
            (root/'data/app/escritura.sqlite3').touch()
            with self.assertRaisesRegex(storage.StorageError,'vazio/truncado'): storage.select_app_bind(root,'develop')

    def test_explicit_missing_other_namespace_and_external_paths_never_fall_back(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); (root/'data/app').mkdir(parents=True); (root/'data/app/escritura.sqlite3').touch()
            for source in ('./missing','./data/production/app','../app','/data/app','./data/../app','./.'):
                with self.subTest(source=source),self.assertRaises(storage.StorageError): storage.select_app_bind(root,'develop',source)

    @unittest.skipUnless(os.name=='posix','Linux data paths')
    def test_symlink_database_or_path_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); (root/'data/app').mkdir(parents=True)
            (root/'data/app/escritura.sqlite3').symlink_to(root/'elsewhere')
            with self.assertRaises(storage.StorageError): storage.select_app_bind(root,'develop')
            (root/'data/app/escritura.sqlite3').unlink(); (root/'data/app').rmdir(); (root/'data/app').symlink_to(root)
            with self.assertRaises(storage.StorageError): storage.select_app_bind(root,'develop')

    def test_record_preserves_settings_mode_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); path=root/'.env'
            text='# synthetic settings\nCOMPOSE_PROJECT_NAME=develop\nPASSWORD="synthetic-only"\nESCRITURA_APP_DATA_BIND=\n'
            path.write_text(text); path.chmod(0o600)
            storage.record_app_bind(root,'develop','./data/app')
            self.assertIn('PASSWORD="synthetic-only"',path.read_text())
            self.assertIn('ESCRITURA_APP_DATA_BIND="./data/app"',path.read_text())
            if os.name=='posix': self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
            before=path.stat().st_ino,path.read_bytes()
            storage.record_app_bind(root,'develop','./data/app')
            self.assertEqual(before,(path.stat().st_ino,path.read_bytes()))
            path.write_bytes(b'SYNTHETIC_SECRET="unchanged"\r\nESCRITURA_APP_DATA_BIND=\r\n# keep\r\n')
            storage.record_app_bind(root,'develop','./data/app')
            self.assertTrue(path.read_bytes().startswith(b'SYNTHETIC_SECRET="unchanged"\r\n'))
            self.assertTrue(path.read_bytes().endswith(b'# keep\r\n'))

    def test_duplicate_and_multiline_dotenv_are_not_overwritten(self):
        for text in ('ESCRITURA_APP_DATA_BIND=\nESCRITURA_APP_DATA_BIND=./data/app\n', 'PASSWORD="line1\nline2"\n'):
            with tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary); path=root/'.env'; path.write_text(text)
                with self.assertRaises(storage.StorageError): storage.record_app_bind(root,'develop','./data/app')
                self.assertEqual(path.read_text(),text)

    def test_concurrent_dotenv_change_and_symlink_are_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); path=root/'.env'; path.write_text('ESCRITURA_APP_DATA_BIND=\n')
            snapshot=storage.env_snapshot(path)
            path.write_text('ESCRITURA_APP_DATA_BIND=./operator-choice\n')
            with self.assertRaises(storage.StorageError):
                storage.record_app_bind(root,'develop','./data/app',expected=(snapshot,))
            self.assertIn('./operator-choice',path.read_text())
            if os.name=='posix':
                path.unlink(); path.symlink_to(root/'private-target')
                with self.assertRaises(storage.StorageError): storage.record_app_bind(root,'develop','./data/app')
                self.assertFalse((root/'private-target').exists())

    def test_another_project_using_flat_bind_is_refused(self):
        for alias in (False, True):
            with self.subTest(alias=alias), tempfile.TemporaryDirectory() as temporary:
                # Match prepare_app's canonical host path, including Windows short-name resolution.
                root=Path(temporary).resolve(); (root/'compose.yaml').write_text('{}')
                env=root/'.env'; env.write_text('ESCRITURA_APP_DATA_BIND=\n')
                incoming=root
                if alias:
                    (root/'alias').mkdir()
                    incoming=root/'alias/..'
                def docker(*args,**kwargs):
                    if args[0]=='ps':
                        return '' if 'label=com.docker.compose.project=develop' in args else 'other'
                    if args[0]=='inspect' and '--format' in args:
                        return json.dumps({'project':'production','mounts':[{'Type':'bind','Source':str(root/'data/app')}]})
                    self.fail('Unexpected Docker call after cross-project detection')
                with mock.patch.dict(os.environ,{},clear=True), \
                        mock.patch.object(storage,'bind_configuration',return_value=('develop','')), \
                        mock.patch.object(storage,'image_id',return_value='sha256:'+'a'*64), \
                        mock.patch.object(storage,'bind_scan',return_value={'source':'./data/app','identity':{},'reason':'detected'}), \
                        mock.patch.object(storage,'probe_app_image') as probe, \
                        mock.patch.object(storage,'record_app_bind') as record, \
                        mock.patch.object(storage,'docker',side_effect=docker), self.assertRaisesRegex(storage.StorageError,'outro projeto'):
                    storage.prepare_app(incoming,'develop','local')
                probe.assert_not_called()
                record.assert_not_called()
                self.assertEqual(env.read_text(),'ESCRITURA_APP_DATA_BIND=\n')

    def test_permission_refusal_does_not_write_env_or_start_a_container(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); (root/'compose.yaml').write_text('{}'); env=root/'.env'; env.write_text('ESCRITURA_APP_DATA_BIND=\n')
            with mock.patch.dict(os.environ,{},clear=True), \
                    mock.patch.object(storage,'bind_configuration',return_value=('develop','')), \
                    mock.patch.object(storage,'image_id',return_value='sha256:'+'a'*64), \
                    mock.patch.object(storage,'bind_scan',return_value={'source':'./data/app','identity':{},'reason':'detected'}), \
                    mock.patch.object(storage,'docker',return_value='') as docker, \
                    mock.patch.object(storage,'probe_app_image',return_value={'permissions_ok':False,'identity':{'uid':10001,'gid':10001}}), \
                    self.assertRaisesRegex(storage.StorageError,'Permissões'):
                storage.prepare_app(root,'develop','local')
            self.assertEqual(env.read_text(),'ESCRITURA_APP_DATA_BIND=\n')
            self.assertTrue(all(c.args[0]=='ps' for c in docker.call_args_list))


class SingleComposePlanTests(unittest.TestCase):
    def test_new_plan_writes_only_json_and_retains_installed_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'plan.json'
            plan={'schema':storage.SCHEMA,'project':'fixture','directory':tmp,
                  'compose_file':str(Path(tmp)/'compose.yaml'),'helper_image':'sha256:'+'a'*64,
                  'sources':{},'images':{'app':'sha256:'+'b'*64}}
            args=['deploy_storage.py','plan','--project','fixture','--helper-image','local',
                  '--compose-file',plan['compose_file'],'--output',str(path)]
            with mock.patch.object(sys,'argv',args),mock.patch.object(storage,'local_daemon'), \
                    mock.patch.object(storage,'make_plan',return_value=plan),mock.patch('builtins.print'):
                storage.main()
                self.assertEqual(plan,json.loads(path.read_text()))
                self.assertFalse(path.with_suffix('.images.yaml').exists())
                with self.assertRaises(FileExistsError):storage.main()
                self.assertEqual(plan,json.loads(path.read_text()))
            for action in ('migrate','verify'):
                with mock.patch.object(sys,'argv',['deploy_storage.py',action,'--plan',str(path)]), \
                        mock.patch.object(storage,'local_daemon'),mock.patch.object(storage,'make_plan',return_value=plan), \
                        mock.patch.object(storage,'execute',return_value={'ok':True}) as execute,mock.patch('builtins.print'):
                    storage.main()
                    execute.assert_called_once_with(plan,verify=action=='verify')

    def test_legacy_image_lock_still_rejects_changes_before_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'plan.json';lock=path.with_suffix('.images.yaml')
            base={'schema':storage.SCHEMA,'project':'fixture','directory':tmp,
                  'compose_file':str(Path(tmp)/'compose.yaml'),'helper_image':'sha256:'+'a'*64,
                  'sources':{},'images':{'app':'sha256:'+'b'*64}}
            path.write_text(json.dumps(base|{'image_lock':str(lock)}));lock.write_text('{}')
            with mock.patch.object(sys,'argv',['deploy_storage.py','migrate','--plan',str(path)]), \
                    mock.patch.object(storage,'local_daemon'),mock.patch.object(storage,'make_plan',return_value=base), \
                    mock.patch.object(storage,'execute') as execute:
                with self.assertRaisesRegex(storage.StorageError,'lock legado'):storage.main()
                execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
