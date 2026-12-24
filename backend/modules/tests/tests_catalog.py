import http.server
import json
import os
import signal
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import (
    CustomUser,
    InstanceSettings,
    ModuleSetting,
    Notification,
)
from test_support import CREDENTIAL

from .. import catalog, external
from ..external import ModuleStore, load_external_modules, write_json
from ..package import read_package
from ..signing import ENTRY, INDEX, sign
from ..trial import TrialError
from .external_example import NAME, module_files, zip_file
from .tests_external import ProcessTestCase, new_key


class CatalogServer:
    """A catalog on this machine: files by path, or a function that answers."""

    def __init__(self, test):
        self.private, self.public = new_key()
        self.files, self.requests, self.counter = {}, [], 1
        self.entries, self.withdrawn = [], []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(self.path)
                answer = outer.files.get(self.path)
                if isinstance(answer, str):
                    self.send_response(302)
                    self.send_header("Location", answer)
                    self.end_headers()
                    return
                self.send_response(200 if answer is not None else 404)
                self.end_headers()
                self.wfile.write(answer or b"")

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        test.addCleanup(self.server.server_close)
        test.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/index.json"

    def add(self, files, private=None, **changes):
        """Put a version into the catalog."""
        data = zip_file(files)
        package = read_package(data)
        path = f"/files/{package.name}-{package.manifest.version}.zip"
        self.files[path] = data.getvalue()
        self.entries.append(sign(ENTRY, {
            "name": package.name, "version": package.manifest.version, "url": path, "files": package.hashes,
            "manifest": json.loads(files["module.json"]), **changes,
        }, private or self.private))
        self.publish()
        return package

    def publish(self, **changes):
        index = {"counter": self.counter, "modules": self.entries, "withdrawn": self.withdrawn, **changes}
        self.files["/index.json"] = json.dumps(sign(INDEX, index, self.private)).encode()


class NowThread:
    """Runs a thread at once, so that a test doesn't have to wait for it."""

    def __init__(self, target, args, **options):
        self.start = lambda: target(*args)


class CatalogTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(external._loaded.clear)
        self.store = ModuleStore(Path(directory.name) / "modules")
        self.catalog = CatalogServer(self)
        settings = override_settings(
            EXTERNAL_MODULES_DIR=self.store.root, MODULE_CATALOG_URL=self.catalog.url,
            MODULE_CATALOG_KEYS=(self.catalog.public,), EXTERNAL_MODULES_ENABLED=True,
        )
        settings.enable()
        self.addCleanup(settings.disable)
        self.trial = patch.object(catalog, "run_trial").start()
        patch.object(catalog.threading, "Thread", NowThread).start()
        # The connection of the test must stay open.
        patch.object(catalog, "close_old_connections").start()
        self.addCleanup(patch.stopall)
        self.admin = CustomUser.objects.create_superuser("admin", password=CREDENTIAL)
        self.client = APIClient()
        self.client.force_login(self.admin)
        InstanceSettings.objects.update_or_create(pk=1, defaults={"enabled_modules": []})

    def load(self):
        return self.client.get("/api/external-modules/catalog/")

    def status(self):
        return self.client.get("/api/external-modules/").json()

    def install(self, version="1.0.0", name=NAME):
        return self.client.post("/api/external-modules/catalog/", {"name": name, "version": version}, format="json")

    def restart(self):
        load_external_modules(self.store.root, keys=(self.catalog.public,))
        catalog.finish_installations()

    def assert_error(self, response, status, code):
        self.assertEqual((response.status_code, response.json()["code"]), (status, code), response.content)

    def assert_not_installed(self, code):
        self.assertEqual(self.install().status_code, 202)
        job = self.status()["job"]
        self.assertEqual((job["state"], job["error"]["code"]), ("failed", code), job)
        self.assertEqual(self.store.read_state(), {})
        self.assertFalse((self.store.root / NAME).exists())
        return job

    def test_install_update_and_remove(self):
        self.catalog.add(module_files())
        [module] = self.load().json()["modules"]
        self.assertEqual((module["name"], module["version"], module["installed_version"], module["uses"]), (NAME, "1.0.0", None, ["page"]))
        self.assertEqual(self.install().json()["state"], "running")
        self.assertEqual(self.status()["job"]["state"], "done")
        self.trial.assert_called_once()
        self.assertEqual(self.status()["installed"], [{"name": NAME, "version": "1.0.0", "running_version": None, "withdrawn": None}])
        self.assertTrue(self.status()["restart_needed"])
        self.restart()
        self.assertFalse(self.status()["restart_needed"])

        self.catalog.add(module_files(version="1.10.0", uses=["page", "outbound"]))
        self.catalog.add(module_files(version="1.9.0"))
        [module] = self.load().json()["modules"]
        self.assertEqual((module["version"], module["is_update"], module["new_uses"]), ("1.10.0", True, ["outbound"]))
        self.install("1.10.0")
        # The old files stay until the new version has started.
        self.assertTrue((self.store.root / NAME / "1.0.0").is_dir())
        self.assertEqual(self.status()["installed"][0]["running_version"], "1.0.0")
        self.install("1.9.0")
        self.assertEqual(self.status()["job"]["error"]["code"], "module_older_version")
        self.restart()
        self.assertEqual([path.name for path in (self.store.root / NAME).iterdir()], ["1.10.0"])

        InstanceSettings.objects.update(enabled_modules=[NAME])
        self.assert_error(self.client.delete(f"/api/external-modules/installed/{NAME}/"), 400, "module_still_enabled")
        InstanceSettings.objects.update(enabled_modules=[])
        # The Django app isn't installed in the test process.
        self.assert_error(self.client.delete(f"/api/external-modules/installed/{NAME}/?delete_data=true"), 400, "module_not_loaded")
        ModuleSetting.objects.create(module=NAME, key="x", value=1)
        self.assertEqual(self.client.delete(f"/api/external-modules/installed/{NAME}/").status_code, 204)
        self.assertTrue(ModuleSetting.objects.filter(module=NAME).exists())
        self.assertEqual(self.status()["installed"], [{"name": NAME, "version": None, "running_version": "1.10.0", "withdrawn": None}])
        self.assertFalse((self.store.root / NAME).exists())
        self.assert_error(self.client.delete(f"/api/external-modules/installed/{NAME}/"), 400, "module_unavailable")

    def test_only_administrators_with_a_session(self):
        urls = (("get", "/api/external-modules/"), ("get", "/api/external-modules/catalog/"), ("post", "/api/external-modules/catalog/"),
                ("post", "/api/external-modules/restart/"),
                ("delete", f"/api/external-modules/installed/{NAME}/"))
        from account_auth.models import UserAPIKey

        _, key = UserAPIKey.objects.create_key(name="key", user=self.admin)
        member = APIClient()
        member.force_login(CustomUser.objects.create_user("member", password=CREDENTIAL))
        for method, url in urls:
            with self.subTest(url=url, method=method):
                self.assertEqual(getattr(member, method)(url).status_code, 403)
                self.assertIn(getattr(APIClient(), method)(url).status_code, (401, 403))
                self.assertIn(getattr(APIClient(), method)(url, HTTP_AUTHORIZATION=f"Api-Key {key}").status_code, (401, 403))
        strict = APIClient(enforce_csrf_checks=True)
        strict.force_login(self.admin)
        self.assertEqual(strict.post("/api/external-modules/catalog/", {}, format="json").status_code, 403)
        self.assertEqual(self.catalog.requests, [])

    def test_a_catalog_that_cannot_be_trusted(self):
        self.catalog.add(module_files())
        good = self.catalog.files["/index.json"]
        other, _ = new_key()
        for reason, content in {
            "other key": json.dumps(sign(INDEX, {"counter": 9, "modules": [], "withdrawn": []}, other)).encode(),
            "signed as an entry": json.dumps(sign(ENTRY, {"counter": 9, "modules": [], "withdrawn": []}, self.catalog.private)).encode(),
            "changed": good.replace(b"1.0.0", b"1.0.1"),
            "incomplete": json.dumps(sign(INDEX, {"counter": 9, "modules": []}, self.catalog.private)).encode(),
            "withdrawal that can't be read": json.dumps(sign(INDEX, {"counter": 9, "modules": [], "withdrawn": ["x"]}, self.catalog.private)).encode(),
            "no JSON": b"<html>",
        }.items():
            with self.subTest(reason):
                self.catalog.files["/index.json"] = content
                self.assert_error(self.load(), 502, "module_catalog_invalid")
        self.catalog.files["/index.json"] = good
        self.assertEqual(self.load().status_code, 200)

    def test_an_older_index(self):
        self.catalog.add(module_files())
        self.catalog.withdrawn, self.catalog.counter = [{"name": NAME, "version": "1.0.0", "reason": "Broken."}], 2
        old = self.catalog.files["/index.json"]
        self.catalog.publish()
        self.assertEqual(self.load().json()["modules"], [])
        self.catalog.files["/index.json"] = old
        self.assert_error(self.load(), 502, "module_catalog_outdated")
        self.assert_error(self.install(), 502, "module_catalog_outdated")
        # Another catalog counts on its own.
        with override_settings(MODULE_CATALOG_URL=self.catalog.url.replace("127.0.0.1", "localhost")):
            self.assertEqual(self.load().status_code, 200)

    def test_entries_that_do_not_fit_are_left_out(self):
        self.catalog.add(module_files(), private=new_key()[0])
        self.catalog.add(module_files(version="1.1.0"), version="1.2.0")
        self.catalog.add(module_files(version="1.3.0"), manifest={})
        with self.assertLogs("modules.catalog", "WARNING"):
            self.assertEqual(self.load().json()["modules"], [])
        # Of a module that needs a newer version, the newest one that runs here is offered.
        self.catalog.add(module_files(version="2.0.0", api=99))
        self.assertEqual(self.load().json()["modules"][0]["problem"]["code"], "needs_newer_core")
        self.catalog.add(module_files(version="1.4.0"))
        module = self.load().json()["modules"][0]
        self.assertEqual((module["version"], module["problem"]), ("1.4.0", None))
        self.install("2.0.0")
        self.assertEqual(self.status()["job"]["error"]["code"], "module_incompatible")
        self.assert_error(self.install("9.9.9"), 404, "module_not_in_catalog")

    def test_other_files_than_signed(self):
        package = self.catalog.add(module_files())
        path = f"/files/{package.name}-1.0.0.zip"
        for reason, content in {
            "changed": zip_file({**module_files(), "urls.py": "import os"}).getvalue(),
            "additional": zip_file({**module_files(), "more.py": ""}).getvalue(),
            "no ZIP file": b"<html>",
        }.items():
            with self.subTest(reason):
                self.catalog.files[path] = content
                self.assert_not_installed("module_package_invalid")
        del self.catalog.files[path]
        self.assert_not_installed("module_download_failed")
        self.trial.assert_not_called()

    def test_downloads(self):
        for url in ("http://example.org/x", "file:///etc/passwd", "ftp://example.org/x", "https:///x", "http://127.0.0.1.example.org/", "//x"):
            self.assertFalse(catalog.is_allowed_url(url), url)
        self.assertTrue(catalog.is_allowed_url("https://example.org/x"))
        base = self.catalog.url.removesuffix("/index.json")
        self.catalog.files |= {"/a": "/b", "/b": b"content", "/away": "http://192.0.2.1/x", "/loop": "/loop"}
        self.assertEqual(catalog.download(f"{base}/a", 10), b"content")
        for path in ("/away", "/loop", "/missing"):
            with self.subTest(path), self.assertRaises(catalog.CatalogError):
                catalog.download(base + path, 10)
        with self.assertRaisesRegex(catalog.CatalogError, "larger"):
            catalog.download(f"{base}/b", 6)

    def test_a_failed_trial_changes_nothing(self):
        self.catalog.add(module_files())
        self.trial.side_effect = TrialError("RuntimeError: broken")
        self.assertEqual(self.assert_not_installed("module_trial_failed")["error"]["detail"], "RuntimeError: broken")
        self.trial.side_effect = RuntimeError("something else")
        with self.assertLogs("modules.catalog", "ERROR"):
            self.assert_not_installed("internal_server_error")

    def test_one_installation_at_a_time_and_an_interrupted_one(self):
        self.catalog.add(module_files())
        with self.store.try_lock(catalog.JOB_FILE):
            external.write_json(self.store.root / catalog.JOB_FILE, {"name": NAME, "version": "1.0.0", "state": "running", "step": "trial"})
            self.assertEqual(self.status()["job"]["state"], "running")
            self.assert_error(self.install(), 409, "module_busy")
        self.assertEqual(self.status()["job"]["error"]["code"], "module_installation_interrupted")

    def test_restart(self):
        with patch.dict("os.environ"), patch("os.kill") as kill:
            for variable in ("ENTRYPOINT_PID", "ENTRYPOINT_START"):
                os.environ.pop(variable, None)
            self.assertIsNone(self.status()["start"])
            self.assert_error(self.client.post("/api/external-modules/restart/"), 409, "module_restart_unavailable")
            os.environ.update(ENTRYPOINT_PID="1", ENTRYPOINT_START="1766500000")
            self.assertEqual(self.status()["start"], "1766500000")
            self.store.root.mkdir(parents=True, exist_ok=True)
            with self.store.try_lock(catalog.JOB_FILE):
                write_json(self.store.root / catalog.JOB_FILE, {"name": NAME, "version": "1.0.0", "state": "running", "step": "trial"})
                self.assert_error(self.client.post("/api/external-modules/restart/"), 409, "module_busy")
            kill.assert_not_called()
            self.assertEqual(self.client.post("/api/external-modules/restart/").status_code, 202)
            kill.assert_called_once_with(1, signal.SIGUSR2)

    def test_withdrawn_version(self):
        self.catalog.add(module_files())
        self.install()
        self.restart()
        self.catalog.withdrawn, self.catalog.counter = [{"name": NAME, "version": "1.0.0", "reason": "It loses notes."}], 2
        self.catalog.publish()
        for _ in range(2):
            self.assertEqual(self.load().json()["modules"], [])
        self.assertEqual(self.status()["installed"][0]["withdrawn"], "It loses notes.")
        [notification] = Notification.objects.filter(kind="module_withdrawn")
        self.assertEqual((notification.user, notification.message), (self.admin, "It loses notes."))
        # It keeps running: the catalog has no switch for it.
        self.assertIsNone(external.get_external_module(NAME).problem)
        self.assert_error(self.install(), 404, "module_not_in_catalog")

    def sign_again(self, private, **changes):
        """The same versions, signed with another key."""
        self.catalog.private = private
        self.catalog.entries = [
            sign(ENTRY, {**json.loads(entry["payload"]), **changes}, private) for entry in self.catalog.entries
        ]
        self.catalog.counter += 1
        self.catalog.publish()

    def start(self, *keys):
        """A start of an instance that trusts these keys. Returns the code of the problem of the module, or None."""
        load_external_modules(self.store.root, keys=keys)
        catalog.finish_installations()
        problem = external.get_external_module(NAME).problem
        return problem and problem.code

    def test_the_key_of_the_catalog_changes(self):
        old, (private, new) = self.catalog.public, new_key()
        self.catalog.add(module_files())
        self.install()
        self.assertIsNone(self.start(old))
        self.sign_again(private)
        # Unknown: nothing of it is used.
        self.assert_error(self.load(), 502, "module_catalog_invalid")
        with override_settings(MODULE_CATALOG_KEYS=(old, new)):
            self.assertIsNone(self.start(old, new))
            # Without a visit, the entry still has the old signature.
            self.assertEqual(self.start(new), "not_trusted")
            self.start(old, new)
            self.assertEqual(self.load().status_code, 200)
            self.assertFalse(self.status()["restart_needed"])
        self.assertIsNone(self.start(new))
        self.assertEqual(self.start(old), "not_trusted")

    def test_the_old_key_was_removed_too_early(self):
        private, new = new_key()
        self.catalog.add(module_files())
        self.install()
        self.sign_again(private)
        with override_settings(MODULE_CATALOG_KEYS=(new,)):
            self.assertEqual(self.start(new), "not_trusted")
            self.assertFalse(self.status()["restart_needed"])
            # The visit repairs it, and the page asks for the restart that it needs.
            self.assertFalse(self.load().json()["modules"][0]["is_repair"])
            self.assertTrue(self.status()["restart_needed"])
            self.assertIsNone(self.start(new))
            self.assertFalse(self.status()["restart_needed"])

    def test_a_new_signature_of_a_withdrawn_version(self):
        old, (private, new) = self.catalog.public, new_key()
        self.catalog.add(module_files())
        self.install()
        self.start(old)
        self.catalog.withdrawn = [{"name": NAME, "version": "1.0.0", "reason": "It loses notes."}]
        self.sign_again(private)
        with override_settings(MODULE_CATALOG_KEYS=(old, new)):
            self.load()
        self.assertIsNone(self.start(new))

    def test_a_new_signature_only_counts_for_the_same_files(self):
        package = self.catalog.add(module_files())
        self.install()
        entry = self.store.directory(NAME, "1.0.0") / external.ENTRY_FILE
        before = entry.read_text()
        private, new = new_key()
        self.sign_again(private, files={**package.hashes, f"{NAME}/urls.py": "0" * 64})
        with override_settings(MODULE_CATALOG_KEYS=(self.catalog.public, new)):
            self.assertEqual(self.load().status_code, 200)
        self.assertEqual(entry.read_text(), before)
        # Allowed by its hash and installed without an entry: the catalog doesn't change what decides about it.
        entry.unlink()
        self.sign_again(private, files=package.hashes)
        with override_settings(MODULE_CATALOG_KEYS=(new,)):
            self.assertEqual(self.load().status_code, 200)
        self.assertFalse(entry.exists())

    def test_the_same_version_again(self):
        self.catalog.add(module_files())
        self.install()
        self.start(self.catalog.public)
        self.assertFalse(self.load().json()["modules"][0]["is_repair"])
        folder = self.store.directory(NAME, "1.0.0")
        for code, damage in (
            ("files_missing", lambda: self.store.discard(NAME, "1.0.0")),
            ("files_changed", lambda: (folder / NAME / "urls.py").write_text("import os")),
            ("not_trusted", (folder / external.ENTRY_FILE).unlink),
            ("start_failed", self.fail_at_the_start),
        ):
            with self.subTest(code):
                damage()
                self.assertEqual(self.start(self.catalog.public), code)
                self.assertFalse(self.status()["restart_needed"])
                self.assertTrue(self.load().json()["modules"][0]["is_repair"])
                self.install()
                self.assertEqual(self.status()["job"]["state"], "done")
                self.assertFalse(self.load().json()["modules"][0]["is_repair"])
                self.assertTrue(self.status()["restart_needed"])
                self.assertIsNone(self.start(self.catalog.public))
                self.assertFalse(self.status()["restart_needed"])

    def fail_at_the_start(self):
        with self.store.change_state() as state:
            state[NAME]["started"] = False
        catalog.abandon_new_modules()

    def test_the_day_of_the_catalog(self):
        self.catalog.add(module_files())
        self.assertIsNone(self.load().json()["created"])
        for created, answer in (("2026-12-24", "2026-12-24"), ("yesterday", None), (5, None)):
            self.catalog.publish(created=created)
            self.assertEqual(self.load().json()["created"], answer)

    def test_without_a_catalog(self):
        for changes in ({"MODULE_CATALOG_URL": ""}, {"MODULE_CATALOG_KEYS": ()}, {"EXTERNAL_MODULES_ENABLED": False}):
            with self.subTest(changes), override_settings(**changes):
                self.assertFalse(self.status()["catalog"])
                self.assert_error(self.load(), 404, "module_catalog_not_configured")


class TrialTests(ProcessTestCase):
    def test_a_module_that_would_stop_the_start_is_not_installed(self):
        before = (self.data / "db.sqlite3").read_bytes()
        broken = {
            "models": {"models.py": "raise RuntimeError('broken models')"},
            "urls": {"urls.py": "raise RuntimeError('broken urls')"},
            "ready": {"apps.py": module_files()["apps.py"] + "\n    def ready(self):\n        raise RuntimeError('broken ready')\n"},
            "migration": {"migrations/0002_more.py": (
                "from django.db import migrations\n\n\ndef fail(apps, schema_editor):\n    raise RuntimeError('broken migration')\n\n\n"
                f"class Migration(migrations.Migration):\n    dependencies = [('{NAME}', '0001_initial')]\n"
                "    operations = [migrations.RunPython(fail)]\n"
            )},
        }
        for name, changes in broken.items():
            path, _ = self.write({**module_files(), **changes})
            with self.subTest(name):
                self.assertIn(f"broken {name}" if name != "urls" else "could not be imported", self.run_manage("module", "install", path, code=1))
        path, _ = self.write(module_files(on_delete="CASCADE"))
        self.assertIn("modules.E003", self.run_manage("module", "install", path, code=1))
        self.assertEqual((self.data / "db.sqlite3").read_bytes(), before)
        self.assertEqual(ModuleStore(self.data / "modules").read_state(), {})
        self.assertEqual([path.name for path in (self.data / "modules").iterdir() if path.is_dir()], [])


class StartTests(ProcessTestCase):
    def test_the_next_start_keeps_a_copy_of_the_database_and_cleans_up(self):
        modules = self.data / "modules"
        allowed = []

        def start(files):
            path, module = self.write(files)
            allowed.append(f"{NAME}:sha256:{module.digest}")
            self.run_manage("module", "install", path)
            self.assertIs(ModuleStore(modules).read_state()[NAME]["started"], False)
            # Without the permission it doesn't start, so nothing is finished either.
            self.run_manage("migrate", "-v0")
            self.assertIs(ModuleStore(modules).read_state()[NAME]["started"], False)
            self.run_manage("migrate", "-v0", EXTERNAL_MODULES_ALLOWED=",".join(allowed))
            self.assertEqual(ModuleStore(modules).read_state()[NAME], {"version": module.manifest.version})

        start(module_files())
        self.assertEqual(len(list((modules / "backups").iterdir())), 1)
        # No migrations, no copy.
        start(module_files(version="1.1.0"))
        self.assertEqual(len(list((modules / "backups").iterdir())), 1)
        self.assertEqual(sorted(path.name for path in (modules / NAME).iterdir()), ["1.1.0"])

    def test_a_start_that_fails_goes_on_without_the_new_module(self):
        """Like docker/entrypoint.sh. The trial went well, for example because the disk is full only now."""
        broken = {**module_files(), "migrations/0002_more.py": (
            "from pathlib import Path\nfrom django.conf import settings\nfrom django.db import migrations\n\n\n"
            "def fail(apps, schema_editor):\n    if Path(settings.DATA_DIR, 'fail').exists():\n        raise RuntimeError('not now')\n\n\n"
            f"class Migration(migrations.Migration):\n    dependencies = [('{NAME}', '0001_initial')]\n"
            "    operations = [migrations.RunPython(fail)]\n"
        )}
        path, module = self.write(broken)
        allowed = {"EXTERNAL_MODULES_ALLOWED": f"{NAME}:sha256:{module.digest}"}
        self.run_manage("module", "install", path)
        (self.data / "fail").touch()
        self.run_manage("migrate", "-v0", code=1, **allowed)
        self.assertIn(NAME, self.run_manage("module", "abandon", EXTERNAL_MODULES="false", **allowed))
        self.run_manage("migrate", "-v0", **allowed)
        self.assertIn("The first start with this version failed", self.run_manage("module", "list", **allowed))
        # Nothing new any more, so the next failure is one of OpenInvento itself.
        self.run_manage("module", "abandon", code=1, **allowed)
        # Installed again, it gets another chance.
        (self.data / "fail").unlink()
        self.run_manage("module", "install", path)
        self.run_manage("migrate", "-v0", **allowed)
        self.assertIn(": loaded", self.run_manage("module", "list", **allowed))
