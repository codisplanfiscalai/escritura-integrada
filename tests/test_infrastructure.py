"""Contratos de distribuição sem daemon Docker; smoke real pertence ao CI."""
from __future__ import annotations

import copy
import gzip
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from deploy_storage import TARGETS
from build_images import assert_identity, pinned_remote
from export_images import save_gzip, verify_load
from image_tools import GHCR_PREFIX, IMAGE_NAMES, OPTIONAL_NAMES, SERVICE_IMAGE_NAMES, image_plan, load_catalog, validate_manifest, validate_version
from package_deploy import deployment_env, package, release_compose
from sync_deploy_templates import sync
from smoke_images import container_url, validate_compose_templates


def published_fixture():
    """Manifesto inteiramente fictício; não representa publicação realizada."""
    data = image_plan("0.4.0-test.1", "develop", "a" * 40)
    data["status"] = "published"
    for index, item in enumerate(data["images"].values(), 1):
        item["digest"] = "sha256:" + str(index) * 64
        item["image_id"] = "sha256:" + str(index + 1) * 64
        item["public_pullable"] = False
    return data


class InfrastructureTests(unittest.TestCase):
    def test_smoke_rediscover_port_and_reject_non_loopback_mapping(self):
        responses = [subprocess.CompletedProcess([], 0, "127.0.0.1:49152\n", ""),
                     subprocess.CompletedProcess([], 0, "127.0.0.1:49153\n", ""),
                     subprocess.CompletedProcess([], 0, "0.0.0.0:49154\n", "")]
        with mock.patch("smoke_images.run", side_effect=responses):
            self.assertEqual(container_url("synthetic-app"), "http://127.0.0.1:49152")
            self.assertEqual(container_url("synthetic-app"), "http://127.0.0.1:49153")
            with self.assertRaisesRegex(RuntimeError, "loopback"):
                container_url("synthetic-app")

    @unittest.skipUnless(shutil.which("git"), "Teste de checkout requer Git.")
    def test_git_checkout_preserves_build_bytes_even_with_autocrlf_enabled(self):
        """Reproduz a configuração de checkout que divergiu no runner Windows."""
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            target = Path(temporary) / "checkout"
            source.mkdir()
            target.mkdir()
            fixtures = {
                ".gitattributes": (ROOT / ".gitattributes").read_bytes(),
                "docker/base.Dockerfile": (ROOT / "docker/base.Dockerfile").read_bytes(),
                "docker/runtime.lock": (ROOT / "docker/runtime.lock").read_bytes(),
                "docker/mirrors/redis-entrypoint.sh": (ROOT / "docker/mirrors/redis-entrypoint.sh").read_bytes(),
                "frontend/src/example.vue": b"<template>\n  <main>Teste</main>\n</template>\n",
                "app/assets/synthetic.png": b"\x89PNG\r\n\x1a\n\x00synthetic\r\n",
            }
            for name, content in fixtures.items():
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            commands = [["git", "init", "--quiet"],
                        ["git", "-c", "core.autocrlf=true", "add", "."],
                        ["git", "-c", "core.autocrlf=true", "checkout-index", "--all", "--force",
                         "--prefix=" + target.as_posix() + "/"]]
            for command in commands:
                subprocess.run(command, cwd=source, check=True, capture_output=True)
            for name, expected in fixtures.items():
                with self.subTest(file=name):
                    self.assertEqual((target / name).read_bytes(), expected)

    def test_upstream_catalog_has_verified_pins_and_only_expected_images(self):
        catalog = load_catalog()
        self.assertEqual(set(catalog["images"]), set(IMAGE_NAMES))
        for item in catalog["upstreams"].values():
            self.assertNotIn("latest", item["reference"])
            self.assertIn("@sha256:", item["reference"])
            self.assertIn({"architecture": "amd64", "os": "linux"}, item["platforms"])
        self.assertEqual(catalog["minio_source"]["version"], "RELEASE.2025-10-15T17-29-55Z")
        self.assertEqual(len(catalog["minio_source"]["sha256"]), 64)

    def test_runtime_lock_pins_all_runtime_packages_and_windows_marker(self):
        text = (ROOT / "docker/runtime.lock").read_text()
        blocks = [b for b in text.split("\n\n") if re.search(r"(?m)^[a-z][\w.-]*==", b)]
        self.assertEqual(len(blocks), 60)
        for name in ('jsonschema', 'attrs', 'jsonschema-specifications', 'referencing', 'rpds-py'):
            self.assertRegex(text, rf'(?m)^{name}==')
        self.assertIn('websockets==16.0', text)
        for block in blocks:
            self.assertRegex(block, r"--hash=sha256:[0-9a-f]{64}")
        self.assertIn('colorama==0.4.6 ; sys_platform == "win32"', text)
        for pin in ('cryptography==50.0.0', 'cffi==2.1.1', 'pycparser==3.0'):
            self.assertIn(pin, text)
        self.assertNotIn("--extra-index-url", text)

    def test_a1_runtime_platform_markers_preserve_macos_intel_base_app(self):
        from packaging.requirements import Requirement
        from scripts.ci.dependencies import runtime_constraints
        pins=[Requirement(line) for line in runtime_constraints((ROOT/'docker/runtime.lock').read_text()).splitlines()]
        a1=[pin for pin in pins if pin.name in {'cryptography','cffi','pycparser'}]
        self.assertEqual(3,len(a1))
        for system,machine,expected in [('darwin','x86_64',False),('darwin','arm64',True),('linux','x86_64',True),('win32','AMD64',True)]:
            for pin in a1:
                self.assertEqual(expected,pin.marker.evaluate({'sys_platform':system,'platform_machine':machine}))
        requirement=next(Requirement(line) for line in (ROOT/'requirements.txt').read_text().splitlines() if line.startswith('cryptography=='))
        self.assertFalse(requirement.marker.evaluate({'sys_platform':'darwin','platform_machine':'x86_64'}))
        spec=(ROOT/'escritura-integrada-macos.spec').read_text()
        self.assertIn("if platform.machine() != 'x86_64':",spec)

    def test_distribution_names_are_safe_and_semver_plus_maps_to_oci(self):
        self.assertEqual(validate_version("1.2.3-dev.4+build.5"), "1.2.3-dev.4_build.5")
        for invalid in ("latest", "../1.2.3", "1.2.3\nTOKEN=bad", "1.2.3;rm", "1.2"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_version(invalid)

    def test_base_and_mirror_identity_stable_app_identity_tracks_source(self):
        first = image_plan("0.4.0-test.1", "develop", "a" * 40)
        second = image_plan("0.4.0-test.1", "develop", "b" * 40)
        for name in ("base", *SERVICE_IMAGE_NAMES):
            self.assertEqual(first["images"][name]["tag"], second["images"][name]["tag"])
        self.assertNotEqual(first["images"]["app"]["content_id"], second["images"]["app"]["content_id"])
        self.assertEqual(first["images"]["app"]["tag"], second["images"]["app"]["tag"])

    def test_existing_tag_with_different_content_or_commit_is_rejected(self):
        wanted = image_plan("0.4.0-test.1", "develop", "a" * 40)["images"]["app"]
        actual = {"platform": "linux/amd64", "labels": {"io.escritura.content-id": wanted["content_id"], "org.opencontainers.image.revision": "a" * 40, "org.opencontainers.image.version": wanted["tag"]}}
        assert_identity("app", wanted, actual, "a" * 40)
        with self.assertRaisesRegex(RuntimeError, "outro commit"):
            assert_identity("app", wanted, actual, "b" * 40)
        actual["labels"]["io.escritura.content-id"] = "b" * 64
        with self.assertRaisesRegex(RuntimeError, "outro conteúdo"):
            assert_identity("app", wanted, actual, "a" * 40)

    def test_registry_authorization_failure_is_not_treated_as_free_tag(self):
        denied = subprocess.CompletedProcess([], 1, "", "unauthorized: authentication required")
        missing = subprocess.CompletedProcess([], 1, "", "manifest unknown")
        with mock.patch("build_images.run", return_value=denied), self.assertRaises(RuntimeError):
            pinned_remote(GHCR_PREFIX + ":0.4.0", publish=True)
        with mock.patch("build_images.run", return_value=missing):
            self.assertIsNone(pinned_remote(GHCR_PREFIX + ":0.4.0", publish=True))

    def test_compose_only_publishes_one_app_port_without_build_or_source_mount(self):
        for environment in ("production", "develop"):
            path = ROOT / "deploy" / environment / "compose.yaml"
            data = json.loads(path.read_text())
            self.assertEqual(set(data["services"]), {"app", "app-data-init", "minio-data-init", "assistant-core", *SERVICE_IMAGE_NAMES})
            self.assertTrue(data["networks"]["internal"]["internal"])
            self.assertEqual(data["services"]["app"]["networks"], ["application", "internal", "assistant"])
            count = 0
            for name, service in data["services"].items():
                self.assertNotIn("build", service)
                if name in {'app-data-init', 'minio-data-init'}:
                    target = 'app' if name == 'app-data-init' else 'minio'
                    extra = [] if target == 'app' else ['--minio']
                    self.assertEqual(service['network_mode'], 'none')
                    self.assertEqual(service['user'], '0:0')
                    self.assertEqual(service['entrypoint'], ['python','-m','app.container_data', *extra, '--serve'])
                    self.assertEqual(service['volumes'], data['services'][target]['volumes'][:1])
                    self.assertEqual(service.get('profiles'), data['services'][target].get('profiles'))
                    self.assertEqual(service['image'], data['services']['app']['image'])
                    self.assertTrue(service['read_only'])
                    self.assertEqual(service['cap_drop'], ['ALL'])
                    self.assertEqual(set(service['cap_add']), {'CHOWN','DAC_OVERRIDE','FOWNER','SETUID','SETGID'})
                    self.assertEqual(service['restart'], 'unless-stopped')
                    self.assertEqual(service['healthcheck']['test'], ['CMD','test','-f','/run/escritura-init/ready'])
                    self.assertEqual(data['services'][target]['depends_on'][name], {'condition':'service_healthy'})
                    self.assertNotIn('ports', service)
                    self.assertNotIn('environment', service)
                    continue
                if name == 'assistant-core':
                    self.assertEqual(service['image'], '${ASSISTANT_CORE_IMAGE:-ghcr.io/wkarts/argws-assistant-core:latest}')
                    self.assertNotIn('ports', service)
                    self.assertEqual(service['user'], '10001:10001')
                    self.assertEqual(service['pull_policy'], 'always')
                    self.assertTrue(data['networks']['assistant']['internal'])
                    self.assertNotIn('assistant-core',data['services']['app']['depends_on'])
                    continue
                if name == "opens3":
                    self.assertEqual(service['network_mode'], 'service:app')
                    self.assertEqual(service['depends_on']['app'], {'condition': 'service_started', 'restart': True})
                    self.assertEqual(service['profiles'], ['minio', 'opens3'])
                    self.assertEqual(service['environment']['CONSOLE_HOSTNAME'], '127.0.0.1')
                    self.assertEqual(data['services']['app']['environment']['ESCRITURA_OPENS3_ENABLED'], '1')
                    self.assertNotIn('ports', service)
                    continue
                if name == "pgadmin":
                    self.assertEqual(service["network_mode"], "service:app")
                    self.assertEqual(service["depends_on"]["app"], {"condition": "service_started", "restart": True})
                    self.assertEqual("127.0.0.1", service["environment"]["PGADMIN_LISTEN_ADDRESS"])
                    self.assertEqual("1", data["services"]["app"]["environment"]["ESCRITURA_PGADMIN_ENABLED"])
                    self.assertRegex(service["image"],
                                     r"^\$\{PGADMIN_IMAGE:-" + re.escape(GHCR_PREFIX) + r"-pgadmin:9\.19-[a-f0-9]{16}\}$")
                    self.assertEqual(["pgadmin_data:/var/lib/pgadmin"], service["volumes"])
                    self.assertIn("/misc/ping", service["healthcheck"]["test"][-1])
                    self.assertNotIn("ports", service)
                    self.assertNotIn("profiles", service)
                    continue
                self.assertNotIn("network_mode", service)
                self.assertNotIn("privileged", service)
                self.assertEqual(service["pull_policy"], "always" if name == "app" else "missing")
                self.assertIn("healthcheck", service)
                for mount in service.get("volumes", []):
                    if isinstance(mount,str):
                        self.assertIn(name, {'app','postgres'})
                        self.assertEqual(mount, '${ESCRITURA_APP_DATA_BIND:-app_data}:/data' if name=='app' else '${ESCRITURA_POSTGRES_DATA_BIND:-postgres_data}:/var/lib/postgresql/data')
                        continue
                    if name == "app" and mount["target"] == "/run/escritura/reception-vault":
                        self.assertEqual(mount, {"type":"volume", "source":"reception_vault", "target":"/run/escritura/reception-vault"})
                        continue
                    if name == 'app' and mount['target'] == '/run/assistant':
                        self.assertEqual(mount, {'type':'volume','source':'assistant_transport','target':'/run/assistant','read_only':True})
                        continue
                    self.assertEqual(mount["type"], "bind")
                    expected = "./data/${COMPOSE_PROJECT_NAME:-escritura-" + environment + "}/" + name
                    if name == "app":
                        expected = "${ESCRITURA_APP_DATA_BIND:?Execute deploy_storage.py prepare-app antes de atualizar; init prepara instalacao nova}"
                    self.assertEqual(mount["source"], expected)
                    self.assertEqual(mount["target"], TARGETS[name])
                    self.assertEqual(mount["bind"], {"create_host_path": name in {'minio','mysql','redis'}})
                count += len(service.get("ports", []))
                if name != "app":
                    if name=='postgres':
                        self.assertNotIn('profiles',service)
                        self.assertEqual(data['services']['app']['environment']['ESCRITURA_DATABASE_BACKEND'],'postgresql')
                        self.assertEqual(data['services']['app']['depends_on']['postgres']['condition'],'service_healthy')
                    else:
                        self.assertEqual(service["profiles"], [name])
                    self.assertEqual(service["networks"], ["internal"])
                    self.assertNotIn("ports", service)
            self.assertEqual(count, 1)
            self.assertIsInstance(data["services"]["app"]["ports"][0], str)
            self.assertTrue(data["services"]["app"]["ports"][0].startswith("${ESCRITURA_BIND:-127.0.0.1}:"))
            self.assertTrue(data["services"]["app"]["read_only"])

    def test_stage_projects_and_ports_differ_and_volumes_are_not_global(self):
        prod = json.loads((ROOT / "deploy/production/compose.yaml").read_text())
        dev = json.loads((ROOT / "deploy/develop/compose.yaml").read_text())
        self.assertNotEqual(prod["name"], dev["name"])
        self.assertNotEqual(prod["services"]["app"]["ports"], dev["services"]["app"]["ports"])
        for data in (prod, dev):
            self.assertEqual({"reception_vault": {}, "app_data": {}, "postgres_data": {}, "pgadmin_data": {}, "assistant_state": {}, "assistant_transport": {}}, data["volumes"])
        self.assertNotEqual(prod["services"]["redis"]["volumes"], dev["services"]["redis"]["volumes"])
        self.assertEqual((ROOT / "compose.yaml").read_bytes(), (ROOT / "deploy/production/compose.yaml").read_bytes())

    def test_dockge_ports_use_short_syntax_with_the_same_loopback_and_tcp_mapping(self):
        # Dockge's card parser calls split('/') on each port. Long-form objects
        # are valid Compose, but can hide the app card in affected Dockge versions.
        for environment, default_port in (("production", "8000"), ("develop", "8001")):
            data = json.loads((ROOT / "deploy" / environment / "compose.yaml").read_text())
            ports = data["services"]["app"]["ports"]
            port_variable = "${ESCRITURA_PORT:-" + default_port + "}"
            self.assertEqual(ports, ["${ESCRITURA_BIND:-127.0.0.1}:" + port_variable + ":8000/tcp"])
            for published_port in (default_port, "48001"):
                with self.subTest(environment=environment, published_port=published_port):
                    resolved = ports[0].replace("${ESCRITURA_BIND:-127.0.0.1}", "127.0.0.1").replace(port_variable, published_port)
                    address, protocol = resolved.split("/")
                    self.assertEqual(address.split(":"), ["127.0.0.1", published_port, "8000"])
                    self.assertEqual(protocol, "tcp")

    def test_optional_credentials_do_not_block_compose_interpolation(self):
        for environment in ("production", "develop"):
            text = (ROOT / "deploy" / environment / "compose.yaml").read_text()
            required = re.findall(r"\$\{([A-Z_]+):?\?", text)
            self.assertEqual(set(required), {"ESCRITURA_IMAGE", "POSTGRES_PASSWORD"})
            for name in ("REDIS_PASSWORD", "MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD", "MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD"):
                self.assertIn("${" + name + ":-}", text)

    def test_deploy_examples_follow_current_content_tags(self):
        self.assertEqual(sync(check=True), [])

    def test_sync_repairs_online_app_policy_without_changing_optional_services_or_state(self):
        plan = image_plan((ROOT / "VERSION").read_text().strip(), "develop", "0" * 40)
        with tempfile.TemporaryDirectory() as temporary, mock.patch("sync_deploy_templates.image_plan", return_value=plan):
            root = Path(temporary)
            shutil.copytree(ROOT / "deploy", root / "deploy")
            shutil.copy2(ROOT / "VERSION", root / "VERSION")
            shutil.copy2(ROOT / "compose.yaml", root / "compose.yaml")
            before = {}
            for environment in ("production", "develop"):
                path = root / "deploy" / environment / "compose.yaml"
                data = json.loads(path.read_text())
                data["services"]["app"]["pull_policy"] = "missing"
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                before[environment] = copy.deepcopy(data)
            (root / "compose.yaml").write_bytes((root / "deploy/production/compose.yaml").read_bytes())
            # sync() reports native relative paths (str(Path)), including on Windows.
            expected = {str(Path("compose.yaml")),
                        *(str(Path("deploy") / environment / "compose.yaml") for environment in before)}
            self.assertEqual(set(sync(root=root, check=True)), expected)
            for environment in before:
                path = root / "deploy" / environment / "compose.yaml"
                self.assertEqual(json.loads(path.read_text()), before[environment])
            self.assertEqual(set(sync(root=root)), expected)
            self.assertEqual(sync(root=root, check=True), [])
            for environment, old in before.items():
                old["services"]["app"]["pull_policy"] = "always"
                self.assertEqual(json.loads((root / "deploy" / environment / "compose.yaml").read_text()), old)
            self.assertEqual((root / "compose.yaml").read_bytes(), (root / "deploy/production/compose.yaml").read_bytes())

    def test_generated_env_is_ready_for_app_and_has_no_fixed_password(self):
        data = published_fixture()
        for environment, port in (("production", "8000"), ("develop", "8001")):
            value = deployment_env(data, environment)
            pairs = dict(line.split("=", 1) for line in value.splitlines() if "=" in line and not line.startswith("#"))
            self.assertEqual(pairs["ESCRITURA_PORT"], port)
            self.assertEqual(pairs["COMPOSE_PROJECT_NAME"], "escritura-" + environment)
            self.assertEqual(pairs["ESCRITURA_APP_DATA_BIND"], "")
            example = (ROOT / 'deploy' / environment / '.env.example').read_text()
            self.assertIn('ESCRITURA_APP_DATA_BIND=\n', example)
            self.assertNotIn("@sha256", value)
            for key, content in pairs.items():
                if "PASSWORD" in key:
                    self.assertEqual(content, "")
                if key == "ASSISTANT_CORE_IMAGE":
                    self.assertEqual(content, "ghcr.io/wkarts/argws-assistant-core:latest")
                elif key.endswith("_IMAGE"):
                    self.assertTrue(content.startswith(GHCR_PREFIX))
            self.assertEqual(pairs["MINIO_ROOT_USER"], "")

    def test_develop_tracks_channel_but_production_and_optional_images_stay_pinned(self):
        for channel in ("develop", "production"):
            data = published_fixture()
            data["channel"] = channel
            original = copy.deepcopy(data)
            for environment in ("production", "develop"):
                pairs = dict(line.split("=", 1) for line in deployment_env(data, environment).splitlines()
                             if "=" in line and not line.startswith("#"))
                expected = GHCR_PREFIX + ":develop" if environment == "develop" else data["images"]["app"]["reference"]
                self.assertEqual(pairs["ESCRITURA_IMAGE"], expected)
                for name in SERVICE_IMAGE_NAMES:
                    self.assertEqual(pairs[name.upper() + "_IMAGE"], data["images"][name]["reference"])
                self.assertEqual(pairs["ASSISTANT_CORE_IMAGE"], "ghcr.io/wkarts/argws-assistant-core:latest")
            self.assertEqual(data, original)
        example = (ROOT / "deploy/develop/.env.example").read_text()
        self.assertIn("ESCRITURA_IMAGE=" + GHCR_PREFIX + ":develop\n", example)
        for name in SERVICE_IMAGE_NAMES:
            self.assertIn(f'{name.upper()}_IMAGE={GHCR_PREFIX}-{name}:latest\n', example)

    def test_release_override_pins_only_images_and_policy_without_touching_state(self):
        data = published_fixture()
        override = release_compose(data)
        self.assertEqual(set(override), {"services"})
        self.assertEqual(set(override["services"]), {"app", "app-data-init", "minio-data-init", *SERVICE_IMAGE_NAMES})
        for name, service in override["services"].items():
            self.assertEqual(service, {"image": data["images"]['app' if name.endswith('-data-init') else name]["reference"], "pull_policy": "missing"})
            self.assertNotIn(":develop", service["image"])
            self.assertNotIn("@", service["image"])
        # Release file is explicit, never an auto-loaded compose.override.yaml.
        for environment in ("production", "develop"):
            base = json.loads((ROOT / "deploy" / environment / "compose.yaml").read_text())
            merged = copy.deepcopy(base)
            for name, values in override["services"].items():
                merged["services"][name].update(values)
            for name in merged["services"]:
                before = {k: v for k, v in base["services"][name].items() if k not in {"image", "pull_policy"}}
                after = {k: v for k, v in merged["services"][name].items() if k not in {"image", "pull_policy"}}
                self.assertEqual(before, after)
            self.assertEqual(base.get("volumes", {}), merged.get("volumes", {}))
            self.assertEqual(base["name"], merged["name"])

    def test_ci_validates_online_and_fixed_configs_for_each_optional_profile(self):
        calls = []
        manifest = published_fixture()
        def fake_run(command, **kwargs):
            calls.append(command)
            if command[-2:] == ["config", "--quiet"]:
                files = [Path(command[i + 1]) for i, arg in enumerate(command) if arg == "--file"]
                self.assertEqual(1,len(files))
                self.assertEqual('compose.yaml',files[0].name)
                env_path = Path(command[command.index('--env-file')+1])
                values = dict(line.split('=',1) for line in env_path.read_text().splitlines() if '=' in line and not line.startswith('#'))
                if '-fixed.env' in env_path.name:
                    for name in ('app', *SERVICE_IMAGE_NAMES):
                        key = 'ESCRITURA_IMAGE' if name=='app' else name.upper()+'_IMAGE'
                        self.assertEqual(manifest['images'][name]['reference'],values[key])
                elif env_path.name.startswith('develop-'):
                    self.assertEqual(manifest['images']['app']['repository']+':develop',values['ESCRITURA_IMAGE'])
                self.assertEqual('synthetic-compose-check-only',values['POSTGRES_PASSWORD'])
                self.assertEqual('',values['REDIS_PASSWORD'])
                self.assertNotIn("up", command)  # Configuration check never deploys the moving alias.
            return subprocess.CompletedProcess(command, 0, "", "")
        with mock.patch("smoke_images.run", side_effect=fake_run):
            validate_compose_templates(manifest)
        self.assertEqual(calls[0], ["docker", "compose", "version"])
        configs = calls[1:]
        profiles = (*OPTIONAL_NAMES, 'opens3')
        self.assertEqual(len(configs), 4 * (1 + len(profiles)))  # 2 environments x 2 modes.
        self.assertTrue(all(command.count("--file") == 1 for command in configs))
        for profile in profiles:
            self.assertEqual(sum(profile in command for command in configs), 4)

    def test_manifest_rejects_plan_foreign_images_missing_digests_and_env_injection(self):
        data = published_fixture()
        for mutation in (lambda x: x.update(status="planned"),
                         lambda x: x["images"]["redis"].update(repository="docker.io/library/redis"),
                         lambda x: x["images"]["app"].update(digest=None),
                         lambda x: x["images"]["app"].update(tag="1.2.3\nPASSWORD=injected")):
            candidate = copy.deepcopy(data)
            mutation(candidate)
            with self.assertRaises(ValueError):
                validate_manifest(candidate)

    def test_deploy_zip_allowlist_excludes_local_source_data_and_secrets(self):
        data = published_fixture()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            shutil.copytree(ROOT / "deploy", root / "deploy")
            (root / "docs/assistant").mkdir(parents=True)
            shutil.copy2(ROOT / "docs/assistant/IA-API.md", root / "docs/assistant/IA-API.md")
            (root / "docker").mkdir()
            (root / "scripts").mkdir()
            shutil.copy2(ROOT / "scripts/deploy_storage.py", root / "scripts/deploy_storage.py")
            shutil.copy2(ROOT / "docs/DOCKER_STORAGE.md", root / "docs/DOCKER_STORAGE.md")
            shutil.copy2(ROOT / "docs/COFRE_A1_DOCKER.md", root / "docs/COFRE_A1_DOCKER.md")
            shutil.copy2(ROOT / "docs/DEPLOY.md", root / "docs/DEPLOY.md")
            shutil.copy2(ROOT / "docker/THIRD-PARTY.md", root / "docker/THIRD-PARTY.md")
            poison = b"SYNTHETIC_SECRET_MUST_NEVER_BE_PACKAGED"
            (root / "data/private-stack/app").mkdir(parents=True)
            (root / "data/private-stack/app/private.xml").write_bytes(poison)
            for name in (".env", "escritura.sqlite3", "recovered.exe", "private-source.py"):
                (root / name).write_bytes(poison)
            output = Path(temp) / "output"
            result = package(data, output, root=root)
            self.assertEqual(len(result["packages"]), 2)
            for entry in result["packages"]:
                with zipfile.ZipFile(output / entry["file"]) as archive:
                    self.assertEqual({Path(n).name for n in archive.namelist()},
                                     {"compose.yaml", "compose.ferramentas.yaml", ".env", ".env.example", "images.json", "LEIA-ME.txt", "DEPLOY.md", "STORAGE.md", "COFRE_A1.md", "deploy_storage.py", "THIRD-PARTY.md", "ASSISTENTE.md", "assistant-image.lock.json", "compose.offline.yaml"})
                    for name in archive.namelist():
                        self.assertNotIn(poison, archive.read(name))
                    compose_name = next(name for name in archive.namelist() if Path(name).name == "compose.yaml")
                    bundled_compose = json.loads(archive.read(compose_name))
                    template = json.loads((root / "deploy" / entry["environment"] / "compose.yaml").read_text())
                    self.assertEqual(bundled_compose, template)
                    self.assertEqual(bundled_compose['volumes'], {'reception_vault': {}, 'app_data': {}, 'postgres_data': {}, 'pgadmin_data': {}, 'assistant_state': {}, 'assistant_transport': {}})
                    self.assertNotIn('name', bundled_compose['volumes']['reception_vault'])
                    vault_mounts = [m for m in bundled_compose['services']['app']['volumes'] if isinstance(m,dict) and m['target']=='/run/escritura/reception-vault']
                    self.assertEqual(vault_mounts, [{'type': 'volume', 'source': 'reception_vault', 'target': '/run/escritura/reception-vault'}])
                    self.assertEqual('/run/escritura/reception-vault', bundled_compose['services']['app']['environment']['ESCRITURA_RECEPTION_VAULT_DIR'])
                    self.assertIn(b'COFRE A1', archive.read(next(n for n in archive.namelist() if Path(n).name == 'LEIA-ME.txt')))
                    # Assert the shipped bytes, not just equality to a possibly stale template.
                    for service_name, service in bundled_compose["services"].items():
                        self.assertEqual(service["pull_policy"], "always" if service_name in {"app", "assistant-core"} or service_name.endswith('-data-init') else "missing")
                    self.assertEqual(['compose.ferramentas.yaml', 'compose.offline.yaml', 'compose.yaml'], sorted(Path(n).name for n in archive.namelist() if Path(n).suffix in {'.yaml','.yml'}))
                    env_text = archive.read(next(n for n in archive.namelist() if Path(n).name == '.env')).decode()
                    env_values = dict(line.split('=',1) for line in env_text.splitlines() if line and not line.startswith('#'))
                    expected_app = data['images']['app']['reference'] if entry['environment']=='production' else data['images']['app']['repository']+':develop'
                    self.assertEqual(expected_app, env_values['ESCRITURA_IMAGE'])
                    self.assertEqual(env_values['ASSISTANT_CORE_IMAGE'], 'ghcr.io/wkarts/argws-assistant-core:latest')
                    offline = json.loads(archive.read(next(n for n in archive.namelist() if Path(n).name == 'compose.offline.yaml')))
                    self.assertEqual(offline['services']['assistant-core']['pull_policy'], 'never')
                    self.assertNotIn('latest', offline['services']['assistant-core']['image'])
                    for service_name in SERVICE_IMAGE_NAMES:
                        self.assertEqual(data['images'][service_name]['reference'], env_values[service_name.upper()+'_IMAGE'])
                    # The same Compose interpolates the verified pinned reference
                    # from .env, with no second file and no data/mount replacement.
                    self.assertTrue(bundled_compose['services']['app']['image'].startswith('${ESCRITURA_IMAGE:'))
                    self.assertEqual(data, json.loads(archive.read(next(n for n in archive.namelist() if Path(n).name=='images.json'))))
                    deploy_doc = archive.read(next(name for name in archive.namelist() if Path(name).name == "DEPLOY.md")).decode()
                    self.assertIn("(STORAGE.md)", deploy_doc)
                    self.assertNotIn("(DOCKER_STORAGE.md", deploy_doc)
                    readme_name = next(name for name in archive.namelist() if Path(name).name == "LEIA-ME.txt")
                    readme = archive.read(readme_name).decode()
                    self.assertIn("docker compose up -d", readme)
                    self.assertIn("ESCRITURA_MIGRATION_SOURCE=/data/escritura.sqlite3", readme)
                    self.assertEqual(env_values["ESCRITURA_MIGRATION_SOURCE"], "")
                    self.assertEqual(bundled_compose["services"]["app"]["environment"]["ESCRITURA_MIGRATION_SOURCE"],
                                     "${ESCRITURA_MIGRATION_SOURCE:-}")
                    self.assertIn("ESCRITURA_IMAGE", readme)
                    self.assertNotIn("-f compose.", readme.partition("### Interfaces de administração de código aberto")[0])
                    self.assertIn("--acknowledge-stopped-sqlite", readme)
                    self.assertIsInstance(bundled_compose["services"]["app"]["ports"][0], str)
                self.assertTrue((output / (entry["file"] + ".sha256")).is_file())
            self.assertEqual(result, package(data, output, root=root))
            self.assertTrue(result["contains_admin_helper"])
            self.assertFalse(result["contains_application_source"])

    def test_save_stream_is_valid_gzip_and_failure_removes_partial(self):
        payload = b"synthetic docker-save stream\n" * 1000
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "images.tar.gz"
            process = mock.Mock(stdout=io.BytesIO(payload))
            process.wait.return_value = 0
            with mock.patch("export_images.subprocess.Popen", return_value=process):
                save_gzip([GHCR_PREFIX + ":0.4.0-test"], target)
            self.assertEqual(gzip.decompress(target.read_bytes()), payload)
            target.unlink()
            failed = mock.Mock(stdout=io.BytesIO(payload))
            failed.wait.return_value = 1
            with mock.patch("export_images.subprocess.Popen", return_value=failed), self.assertRaises(RuntimeError):
                save_gzip([GHCR_PREFIX + ":0.4.0-test"], target)
            self.assertFalse(target.exists())
            self.assertFalse(target.with_suffix(".gz.part").exists())

    def test_load_verification_refuses_images_in_use_before_removing_tags(self):
        calls = []
        def fake_run(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, "container-in-use\n", "")
        with mock.patch("export_images.run", side_effect=fake_run), self.assertRaisesRegex(RuntimeError, "runner isolado"):
            verify_load(published_fixture(), Path("unused.tar.gz"), Path("unused.json"))
        self.assertFalse(any("rm" in command for command in calls))

    @unittest.skipUnless(os.name == "posix", "Guards sh são executados nos containers Linux e no CI Linux.")
    def test_real_entrypoint_guards_fail_clearly_for_missing_and_short_secrets(self):
        paths = {
            "redis": ("docker/mirrors/redis-entrypoint.sh", {"REDIS_PASSWORD": "short"}),
            "postgres": ("docker/mirrors/postgres-entrypoint.sh", {"POSTGRES_PASSWORD": "short"}),
            "mysql": ("docker/mirrors/mysql-entrypoint.sh", {"MYSQL_ROOT_PASSWORD": "short", "MYSQL_PASSWORD": "short"}),
            "minio": ("docker/minio-entrypoint.sh", {"MINIO_ROOT_USER": "ad", "MINIO_ROOT_PASSWORD": "short"}),
        }
        for name, (path, short_values) in paths.items():
            for extra in ({}, short_values):
                result = subprocess.run(["sh", str(ROOT / path)], env={"PATH": os.defpath, **extra}, text=True, capture_output=True)
                with self.subTest(name=name, missing=not extra):
                    self.assertEqual(result.returncode, 64)
                    self.assertIn("Perfil " + name, result.stderr)
                    self.assertNotIn("short", result.stderr)


if __name__ == "__main__":
    unittest.main()
