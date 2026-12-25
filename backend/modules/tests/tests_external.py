import json
import os
import shutil
import stat
import sys
import tempfile
import zipfile
from importlib import import_module
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.test import SimpleTestCase

from .. import external, package
from ..checks import check_foreign_keys, check_python_references
from ..contract import API_VERSION
from ..external import ModuleStore, load_external_modules, parse_allowed
from ..manifest import ManifestError, load_manifest
from ..package import PackageError, read_package
from ..registry import get_available_modules, get_incompatible_modules
from ..signing import ENTRY, INDEX, SignatureError, read_signed, sign
from .external_example import NAME, manage, module_files, zip_file


def new_key():
    import base64

    private = Ed25519PrivateKey.generate()
    return private, base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


def entry_for(module, **changes):
    return {"name": module.name, "version": module.manifest.version, "files": module.hashes, **changes}


class SigningTests(SimpleTestCase):
    def test_only_the_signed_text_of_the_right_kind_and_key_is_accepted(self):
        private, public = new_key()
        document = sign(ENTRY, {"name": "x"}, private)
        self.assertEqual(read_signed(ENTRY, document, [new_key()[1], public]), {"name": "x"})
        wrong = {
            "other text": ({**document, "payload": '{"name": "y"}'}, ENTRY, [public]),
            "other key": (document, ENTRY, [new_key()[1]]),
            "no key": (document, ENTRY, []),
            "other kind": (document, INDEX, [public]),
            "no signature": ({"payload": "{}"}, ENTRY, [public]),
            "broken signature": ({**document, "signature": "ä"}, ENTRY, [public]),
            "not an object": ([], ENTRY, [public]),
            "signed list": (sign(ENTRY, [1], private), ENTRY, [public]),
        }
        for reason, (changed, kind, keys) in wrong.items():
            with self.subTest(reason), self.assertRaises(SignatureError):
                read_signed(kind, changed, keys)


class PackageTests(SimpleTestCase):
    def assert_refused(self, message, files, folder=NAME):
        with self.assertRaisesRegex(PackageError, message):
            read_package(zip_file(files, folder))

    def test_a_module(self):
        module = read_package(zip_file(module_files(source="https://example.org/example")))
        self.assertEqual((module.name, module.manifest.version, module.manifest.license), (NAME, "1.0.0", "MIT"))
        self.assertIn(f"{NAME}/apps.py", module.files)
        self.assertEqual(module.digest, read_package(zip_file(dict(reversed(module_files(source="https://example.org/example").items())))).digest)
        self.assertNotEqual(module.digest, read_package(zip_file(module_files())).digest)

    def test_manifest_needs_more_than_in_the_repository(self):
        for key, value in (("version", None), ("version", "1.0"), ("version", "1.0.0/.."), ("version", "01.0.0"), ("license", None),
                           ("license", " "), ("api", None), ("source", "http://example.org")):
            with self.subTest(key=key, value=value):
                self.assert_refused(f'"{key}"', module_files(**{key: value}))

    def test_paths(self):
        link = zipfile.ZipInfo(f"{NAME}/link.py")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        bad = ["/etc/passwd", f"{NAME}/../../x.py", f"../{NAME}/x.py", f"{NAME}//x.py", f"{NAME}\\x.py", "C:/x.py", "x.py", f"{NAME}/.hidden",
               f"{NAME}/ä.py", f"{NAME}/a\nb.py", f"{NAME}/x.so", f"{NAME}/__pycache__/x.py", f"{NAME}/x.PYC", f"{NAME}/{'a' * 200}.py"]
        for path in (*map(zipfile.ZipInfo, bad), link):
            with self.subTest(path=path.filename), self.assertRaises(PackageError):
                # ZipInfo turns a backslash into a slash on Windows only.
                read_package(zip_file({**module_files(), path: "x"}))

    def test_one_folder_with_the_needed_files(self):
        self.assert_refused("exactly one folder", {**module_files(), zipfile.ZipInfo("other/x.py"): ""})
        self.assert_refused("not a module name", module_files(), "Example-Module")
        self.assert_refused("more than once", {**module_files(), "APPS.py": ""})
        for path in ("module.json", "__init__.py", "apps.py"):
            files = module_files()
            del files[path]
            self.assert_refused(f"{path} is missing", files)
        with self.assertRaisesRegex(PackageError, "can't be read"):
            read_package(__file__)

    def test_limits(self):
        self.assert_refused("more than 1000", {**module_files(), **{f"f{number}.txt": "" for number in range(package.MAX_FILES)}})
        self.assert_refused("larger than 20 MB", {**module_files(), "big.txt": b"0" * (package.MAX_SIZE + 1)})


class ExternalModuleTests(SimpleTestCase):
    """Loading in this process. Its Django app isn't installed, see ProcessTestCase for that."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = ModuleStore(Path(directory.name) / "modules")
        self.addCleanup(self.forget)
        self.private, self.public = new_key()

    def forget(self):
        external._loaded.clear()
        for name in [name for name in sys.modules if name.startswith(f"modules.{NAME}")]:
            del sys.modules[name]

    def install(self, files=None, entry=None, **manifest):
        module = read_package(zip_file(files or module_files(**manifest)))
        self.store.add(module, entry(module) if entry else None)
        with self.store.change_state() as state:
            state[module.name] = {"version": module.manifest.version}
        return module, self.store.directory(module.name, module.manifest.version) / module.name

    def load(self, **options):
        self.forget()
        return load_external_modules(self.store.root, **options)[NAME]

    def allowed(self, module):
        return {(module.name, module.digest)}

    def assert_problem(self, code, **options):
        with self.assertLogs("modules.external", "ERROR"):
            loaded = self.load(**options)
        self.assertEqual(loaded.problem.code, code)
        self.assertNotIn(NAME, [module.name for module in get_available_modules()])
        self.assertIn(NAME, [module.name for module in get_incompatible_modules()])
        with self.assertRaises(ModuleNotFoundError):
            import_module(f"modules.{NAME}.apps")

    def test_allowed_by_its_hash(self):
        module, _ = self.install()
        self.assert_problem("not_trusted")
        self.assert_problem("not_trusted", allowed={("other", module.digest), (NAME, "0" * 64)})
        self.assertIsNone(self.load(allowed=self.allowed(module)).problem)
        found = {available.name: available for available in get_available_modules()}[NAME]
        self.assertEqual((found.external, found.url_prefix, found.manifest.version), (True, f"external/{NAME}/", "1.0.0"))
        self.assertIsNotNone(found.urlpatterns)

    def test_signed(self):
        self.install(entry=lambda module: sign(ENTRY, entry_for(module), self.private))
        self.assertIsNone(self.load(keys=[self.public]).problem)
        self.assert_problem("not_trusted")
        self.assert_problem("not_trusted", keys=[new_key()[1]])

    def test_signed_entry_of_something_else(self):
        for changes in ({"name": "other"}, {"version": "1.0.1"}, {"files": {}}):
            with self.subTest(changes=changes):
                self.install(entry=lambda module, changes=changes: sign(ENTRY, entry_for(module, **changes), self.private))
                self.assert_problem("files_changed", keys=[self.public])

    def test_changed_missing_and_additional_files(self):
        def signed(module):
            return sign(ENTRY, entry_for(module), self.private)

        def link(folder):
            (folder / "urls.py").unlink()
            os.symlink(__file__, folder / "urls.py")

        changes = {
            "changed": lambda folder: (folder / "urls.py").write_text("import os"),
            "missing": lambda folder: (folder / "urls.py").unlink(),
            "additional": lambda folder: (folder / "views.py").write_text(""),
            "compiled": lambda folder: ((folder / "__pycache__").mkdir(), (folder / "__pycache__/apps.cpython-314.pyc").write_bytes(b"")),
            "link": link,
        }
        for reason, change in changes.items():
            with self.subTest(reason):
                _, folder = self.install(entry=signed)
                self.assertIsNone(self.load(keys=[self.public]).problem)
                change(folder)
                self.assert_problem("files_changed", keys=[self.public])

    def test_missing_folder(self):
        module, _ = self.install()
        self.store.discard(NAME, "1.0.0")
        self.assert_problem("files_missing", allowed=self.allowed(module))

    def test_a_file_that_changes_after_the_check_does_not_run(self):
        module, folder = self.install()
        self.load(allowed=self.allowed(module))
        (folder / "urls.py").write_text("raise SystemExit")
        (folder / "added.py").write_text("raise SystemExit")
        with self.assertRaisesRegex(ImportError, "has changed"):
            import_module(f"modules.{NAME}.urls")
        with self.assertRaises(ModuleNotFoundError):
            import_module(f"modules.{NAME}.added")

    def test_compiled_files_are_neither_written_nor_read(self):
        module, folder = self.install()
        self.load(allowed=self.allowed(module))
        before, sys.dont_write_bytecode = sys.dont_write_bytecode, False
        try:
            import_module(f"modules.{NAME}.apps")
        finally:
            sys.dont_write_bytecode = before
        self.assertEqual(list(folder.rglob("__pycache__")), [])

    def test_switched_off(self):
        module, _ = self.install()
        self.assert_problem("switched_off", enabled=False, allowed=self.allowed(module))

    def test_names_of_openinvento(self):
        for name in ("loans", "registry", "tests"):
            self.assertTrue(external.is_reserved(name))
        self.assertTrue(external.is_reserved("inventory", ["inventory", "openinvento.apps.OpenInventoConfig"]))
        self.assertTrue(external.is_reserved("openinvento", ["openinvento.apps.OpenInventoConfig"]))
        self.assertFalse(external.is_reserved(NAME, ["inventory"]))
        module, _ = self.install()
        with self.assertLogs("modules.external", "ERROR"):
            self.assertEqual(self.load(allowed=self.allowed(module), core_apps=[NAME]).problem.code, "name_taken")

    def test_one_in_the_repository_comes_first(self):
        module = read_package(zip_file(module_files(name="loans"), "loans"))
        self.store.add(module)
        with self.store.change_state() as state:
            state["loans"] = {"version": "1.0.0"}
        with self.assertLogs("modules.external", "ERROR"):
            load_external_modules(self.store.root, allowed={("loans", module.digest)})
        loans = [available for available in get_available_modules() if available.name == "loans"]
        self.assertEqual([available.external for available in loans], [False])

    def test_linked_into_the_repository_for_development(self):
        with tempfile.TemporaryDirectory() as directory:
            for path, content in module_files().items():
                (Path(directory) / path).parent.mkdir(exist_ok=True)
                (Path(directory) / path).write_text(content)
            manifest = load_manifest(NAME, directory)
        self.assertEqual((manifest.version, manifest.license), ("1.0.0", "MIT"))
        with self.assertRaisesRegex(ManifestError, '"license"'), tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "module.json").write_text('{"name": "Example", "version": "1.0.0", "api": 1}')
            load_manifest(NAME, directory)

    def test_too_old_and_too_new_api(self):
        for api, code in ((99, "needs_newer_core"), (1, "needs_newer_module"), (API_VERSION, None)):
            module, _ = self.install(api=api)
            problem = self.load(allowed=self.allowed(module)).problem
            self.assertEqual(problem and problem.code, code)

    def test_import_error(self):
        for content in ("raise RuntimeError('broken')", "raise SystemExit(1)", "def broken(:", "", "from django.apps import AppConfig\n\nclass AConfig(AppConfig):\n    name = 'inventory'\n"):
            with self.subTest(content=content):
                module, _ = self.install({**module_files(), "apps.py": content})
                self.load(allowed=self.allowed(module))
                with self.assertLogs("modules", "ERROR"):
                    self.assertNotIn(NAME, [available.name for available in get_available_modules()])
                self.assertEqual(external.get_external_module(NAME).problem.code, "import_failed")

    def test_wrong_state(self):
        self.store.root.mkdir()
        for content in ("{", "[]", '{"../x": {"version": "1.0.0"}, "x": {"version": "../1"}, "y": 1}'):
            (self.store.root / "state.json").write_text(content)
            with self.subTest(content=content):
                self.assertEqual(self.store.read_state(), {})

    def test_allowed_in_the_environment(self):
        self.assertEqual(parse_allowed([f"x:sha256:{'a' * 64}"]), {("x", "a" * 64)})
        for value in ("x", "x:sha256:abc", f"x:md5:{'a' * 64}", f"../x:sha256:{'a' * 64}"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_allowed([value])


class ProcessTestCase(SimpleTestCase):
    """Runs manage.py in processes of its own. One class per test, so they can run at the same time."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.data = self.directory / "data"
        shutil.copytree(self.migrated.name, self.data)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The tables of core, once for all tests.
        cls.migrated = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.migrated.cleanup)
        code, _, log = manage(cls.migrated.name, "migrate", "-v0")
        if code:
            raise AssertionError(log)

    def run_manage(self, *arguments, code=0, **environment):
        returned, output, log = manage(self.data, *arguments, **environment)
        self.assertEqual(returned, code, output + log)
        # Errors are on the other one.
        return log if code else output

    def put(self, module):
        """Install without a trial run."""
        store = ModuleStore(self.data / "modules")
        store.add(module)
        with store.change_state() as state:
            state[module.name] = {"version": module.manifest.version}

    def write(self, files, name="module.zip"):
        path = self.directory / name
        path.write_bytes(zip_file(files).getvalue())
        return str(path), read_package(path)

    def shell(self, script, **environment):
        return self.run_manage("shell", "-v0", "-c", script, **environment).strip()


class ModuleLifeTests(ProcessTestCase):
    """The whole way: install, start, delete an inventory, switch off, remove."""

    def test_life_of_a_module(self):
        path, module = self.write(module_files())
        allowed = {"EXTERNAL_MODULES_ALLOWED": f"{NAME}:sha256:{module.digest}"}
        self.assertIn(f"{NAME}:sha256:{module.digest}", self.run_manage("module", "check", path))
        self.assertIn(allowed["EXTERNAL_MODULES_ALLOWED"], self.run_manage("module", "install", path))
        self.assertIn("neither signed", self.run_manage("module", "list"))
        self.assertIn(": loaded", self.run_manage("module", "list", **allowed))

        self.run_manage("migrate", "-v0", **allowed)
        self.run_manage("check", **allowed)
        create = (
            "from inventory.models import Inventory, InventoryEntry as E\n"
            "from django.apps import apps\n"
            "i = Inventory.objects.create(name='x'); e = E.objects.create(inventory=i, type='article', name='a')\n"
            f"Note = apps.get_model('{NAME}', 'Note'); Note.objects.create(entry=e, text='n'); print(Note.objects.count())"
        )
        self.assertEqual(self.shell(create, **allowed), "1")
        delete = (
            "from inventory.models import Inventory\nfrom django.db import connection\n"  # nosec B608
            "Inventory.objects.all().delete(); c = connection.cursor()\n"
            f"c.execute('select count(*) from {NAME}_note'); print(c.fetchone()[0])"
        )
        # While the module isn't loaded, and while it is.
        self.assertEqual(self.shell(delete, EXTERNAL_MODULES="false", **allowed), "0")
        self.assertEqual(self.shell(create, **allowed), "1")
        self.assertEqual(self.shell(delete, **allowed), "0")

        self.run_manage("module", "remove", NAME, "--delete-data", code=1)
        self.run_manage("module", "remove", NAME, "--delete-data", **allowed)
        tables = f"from django.db import connection\nprint([t for t in connection.introspection.table_names() if '{NAME}' in t])"
        self.assertEqual(self.shell(tables), "[]")
        self.assertFalse((self.data / "modules" / NAME).exists())
        self.assertIn("No external modules", self.run_manage("module", "list"))


class BrokenModuleTests(ProcessTestCase):
    def test_foreign_keys_and_a_broken_module(self):
        for files, message in (
            (module_files(on_delete="CASCADE"), "modules.E003"),
            (module_files(on_delete="DB_CASCADE", migration_on_delete="CASCADE"), "in its migrations"),
        ):
            _, module = self.write(files)
            self.put(module)
            allowed = {"EXTERNAL_MODULES_ALLOWED": f"{NAME}:sha256:{module.digest}"}
            self.assertIn(message, self.run_manage("check", code=1, **allowed))

        _, module = self.write({**module_files(), "urls.py": "raise RuntimeError('broken')"})
        self.put(module)
        allowed = {"EXTERNAL_MODULES_ALLOWED": f"{NAME}:sha256:{module.digest}"}
        self.assertIn("modules.W001", manage(self.data, "check", **allowed)[2])
        # Django runs the checks in any order, so each of them has to cope with it on its own.
        self.run_manage("check", "--tag", "security", **allowed)
        alone = "from modules.checks import check_external_module_roles\nprint(check_external_module_roles())"
        self.assertEqual(self.shell(alone, **allowed), "[]")

        _, module = self.write({**module_files(), "models.py": "raise RuntimeError('broken')"})
        self.put(module)
        allowed = {"EXTERNAL_MODULES_ALLOWED": f"{NAME}:sha256:{module.digest}"}
        self.run_manage("check", code=1, **allowed)
        self.run_manage("check", EXTERNAL_MODULES="false", **allowed)
        self.run_manage("module", "remove", NAME, EXTERNAL_MODULES="false", **allowed)


class InstallTests(ProcessTestCase):
    def test_install_refuses(self):
        path, module = self.write(module_files(version="1.2.0"))
        self.run_manage("module", "install", path)
        older, _ = self.write(module_files(version="1.1.9"), "older.zip")
        self.assertIn("Version 1.2.0 is installed", self.run_manage("module", "install", older, code=1))
        private, public = new_key()
        entry = self.directory / "entry.json"
        entry.write_text(json.dumps(sign(ENTRY, entry_for(module), private)))
        self.assertIn("not signed by a key", self.run_manage("module", "install", path, "--entry", str(entry), code=1))
        output = self.run_manage("module", "install", path, "--entry", str(entry), MODULE_CATALOG_KEYS=public)
        self.assertNotIn("EXTERNAL_MODULES_ALLOWED", output)
        self.assertIn("1.2.0: loaded", self.run_manage("module", "list", MODULE_CATALOG_KEYS=public))
        entry.write_text(json.dumps(sign(ENTRY, entry_for(module, files={}), private)))
        self.assertIn("other files", self.run_manage("module", "install", path, "--entry", str(entry), code=1, MODULE_CATALOG_KEYS=public))
        taken = self.directory / "taken.zip"
        taken.write_bytes(zip_file(module_files(name="inventory"), "inventory").getvalue())
        self.assertIn("with the name", self.run_manage("module", "install", str(taken), code=1))


class ForeignKeyTests(SimpleTestCase):
    """The checks themselves, with models that only exist here."""

    def model(self, name, **fields):
        from django.apps.registry import Apps
        from django.db import models

        if not hasattr(self, "registry"):
            self.registry = Apps()
        label = fields.pop("app_label", NAME)
        return type(name, (models.Model,), {
            "__module__": __name__, "Meta": type("Meta", (), {"app_label": label, "apps": self.registry}), **fields,
        })

    def test_rules(self):
        from django.db import models

        core = self.model("Core", app_label="inventory")
        cases = [(models.DB_CASCADE, 0), (models.DB_SET_NULL, 0), (models.CASCADE, 1), (models.SET_NULL, 1), (models.PROTECT, 1), (models.DO_NOTHING, 1)]
        for number, (on_delete, errors) in enumerate(cases):
            with self.subTest(on_delete=str(on_delete)):
                outside = self.model(f"Outside{number}", core=models.ForeignKey(core, on_delete, null=True))
                self.assertEqual(len(check_foreign_keys(NAME, [outside])), errors)
        self.assertEqual(len(check_foreign_keys(NAME, [self.model("Child", core=models.OneToOneField(core, models.CASCADE))])), 1)

        follows = self.model("Follows", core=models.ForeignKey(core, models.DB_CASCADE))
        alone = self.model("Alone")
        self.assertEqual(len(check_foreign_keys(NAME, [self.model("Inner", follows=models.ForeignKey(follows, models.CASCADE))])), 1)
        self.assertEqual(check_foreign_keys(NAME, [self.model("Free", alone=models.ForeignKey(alone, models.CASCADE))]), [])
        many = self.model("Many", core=models.ManyToManyField(core))
        self.assertEqual(len(check_foreign_keys(NAME, [many._meta.get_field("core").remote_field.through])), 1)

        self.assertEqual([error.id for error in check_python_references([self.model(
            "Other", app_label="other", follows=models.ForeignKey(follows, models.CASCADE),
        )], [NAME])], ["modules.E004"])
        self.assertEqual(check_python_references([follows], [NAME]), [])
