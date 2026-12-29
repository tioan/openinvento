import tempfile
from pathlib import Path

from django.test import TestCase

from account_auth.models import InstanceSettings

from .. import external
from ..external import ModuleStore, load_external_modules
from ..package import read_package
from .external_example import NAME, module_files, zip_file

FRONTEND = {
    "frontend/index.js": "export {}", "frontend/style.css": "a{}", "frontend/logo.svg": "<svg/>", "frontend/notes.txt": "x",
    "frontend/locales/de.json": "{}", "frontend/locales/en.json": "{}",
}


class ExternalFrontendTests(TestCase):
    """Not signed in, because public pages need the files too."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(external._loaded.clear)
        self.store = ModuleStore(directory.name)
        self.install({**module_files(), **FRONTEND})
        self.enable(NAME)

    def install(self, files):
        module = read_package(zip_file(files))
        self.folder = self.store.add(module) / NAME
        with self.store.change_state() as state:
            state[NAME] = {"version": "1.0.0"}
        load_external_modules(self.store.root, allowed={(NAME, module.digest)})

    def enable(self, *names):
        InstanceSettings.objects.update_or_create(pk=1, defaults={"enabled_modules": list(names)})

    def frontends(self):
        return self.client.get("/api/modules/external/").json()["modules"]

    def test_files_of_an_enabled_module(self):
        [frontend] = self.frontends()
        self.assertEqual((frontend["module"], frontend["style"], frontend["locales"]), (NAME, True, ["de", "en"]))
        response = self.client.get(f"{frontend['base']}index.js")
        self.assertEqual((response.content, response["Content-Type"]), (b"export {}", "text/javascript; charset=utf-8"))
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("immutable", response["Cache-Control"])
        for path in ("style.css", "locales/de.json", "logo.svg"):
            self.assertEqual(self.client.get(frontend["base"] + path).status_code, 200, path)
        for path in ("notes.txt", "missing.js", "../apps.py", "..%2fapps.py", "../module.json", "%2e%2e/module.json", "", "locales"):
            self.assertEqual(self.client.get(frontend["base"] + path).status_code, 404, path)
        self.assertEqual(self.client.get(f"/api/modules/external/{NAME}/{'0' * 64}/index.js").status_code, 404)
        self.assertEqual(self.client.get(f"/api/modules/external/loans/{'0' * 64}/index.js").status_code, 404)

    def test_whether_it_may_have_public_pages(self):
        self.assertIs(self.frontends()[0]["public"], False)
        self.install({**module_files(uses=["page", "public-page"]), **FRONTEND})
        self.assertIs(self.frontends()[0]["public"], True)

    def test_nothing_from_a_disabled_module(self):
        base = self.frontends()[0]["base"]
        self.enable("loans")
        self.assertEqual(self.frontends(), [])
        self.assertEqual(self.client.get(f"{base}index.js").status_code, 404)

    def test_a_changed_file_is_not_served(self):
        base = self.frontends()[0]["base"]
        Path(self.folder, "frontend/index.js").write_text("alert(1)")
        self.assertEqual(self.client.get(f"{base}index.js").status_code, 404)

    def test_a_module_without_a_frontend(self):
        self.install(module_files())
        self.assertEqual(self.frontends(), [])
