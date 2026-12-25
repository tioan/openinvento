import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from test_support import CREDENTIAL

from .. import registry
from ..checks import check_incompatible_modules
from ..contract import API_VERSION, find_problem
from ..manifest import ManifestError, load_manifest


class ContractTests(SimpleTestCase):
    def test_versions(self):
        with patch("modules.contract.API_VERSION", 2), patch("modules.contract.ADDITIONS", ("jobs",)):
            self.assertIsNone(find_problem(None, []))
            self.assertIsNone(find_problem(2, ["jobs"]))
            self.assertEqual(find_problem(3, []).code, "needs_newer_core")
            self.assertEqual(find_problem(1, []).code, "needs_newer_module")
            missing = find_problem(2, ["jobs", "events", "actions"])
            self.assertEqual((missing.code, missing.missing), ("needs_newer_core", ("actions", "events")))

    def load(self, **content):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "module.json").write_text(json.dumps(content), encoding="utf-8")
            return load_manifest("example", directory)

    def test_manifest(self):
        self.assertIsNone(self.load(name="Example", api=API_VERSION).problem)
        # Another contract may have other keys, so they don't count as mistakes.
        newer = self.load(name="Example", description="Later.", api=99, uses=["hologram"], shape="round")
        self.assertEqual((newer.name, newer.description, newer.uses), ("Example", "Later.", ()))
        self.assertEqual(newer.problem.code, "needs_newer_core")
        self.assertEqual(self.load(api=99, name={"en": "Example"}).name, "example")

    def test_invalid_values_stop_the_start(self):
        for api in (0, -1, "1", 1.5, True, None):
            with self.subTest(api=api), self.assertRaisesRegex(ManifestError, '"api"'):
                self.load(name="Example", api=api)
        for requires in ("jobs", [1], {}):
            with self.subTest(requires=requires), self.assertRaisesRegex(ManifestError, '"requires"'):
                self.load(name="Example", requires=requires)


class IncompatibleModuleTests(TestCase):
    """The loans module, as if it was written for a later version."""

    def setUp(self):
        load = load_manifest

        def load_changed(name, directory):
            if name != "loans":
                return load(name, directory)
            with tempfile.TemporaryDirectory() as changed:
                data = {"name": "Loans", "api": 99, "uses": ["hologram"]}
                Path(changed, "module.json").write_text(json.dumps(data), encoding="utf-8")
                return load(name, changed)

        patcher = patch("modules.registry.load_manifest", load_changed)
        patcher.start()
        self.addCleanup(patcher.stop)
        admin = CustomUser.objects.create_superuser("admin", password=CREDENTIAL)
        self.client = APIClient()
        self.client.force_authenticate(user=admin)

    def enable(self, *names):
        return self.client.patch("/api/instance-settings/", {"enabled_modules": list(names)}, format="json")

    def test_it_is_not_loaded_but_listed_with_the_reason(self):
        self.assertNotIn("loans", [module.name for module in registry.get_available_modules()])
        self.assertEqual(registry.get_enabled_modules(["loans"]), ())
        self.assertEqual([warning.id for warning in check_incompatible_modules()], ["modules.W001"])
        modules = {module["name"]: module for module in self.client.get("/api/instance-settings/").data["available_modules"]}
        self.assertEqual(modules["loans"]["problem"], {"code": "needs_newer_core", "missing": []})
        self.assertIsNone(modules["metrics"]["problem"])

    def test_it_cannot_be_enabled(self):
        InstanceSettings.objects.update_or_create(pk=1, defaults={"enabled_modules": []})
        response = self.enable("loans")
        self.assertEqual((response.status_code, response.json()["code"]), (400, "module_incompatible"))
        self.assertEqual(self.enable("nothing").json()["code"], "module_unavailable")

    def test_one_that_was_enabled_before_an_update_does_not_get_in_the_way(self):
        InstanceSettings.objects.update_or_create(pk=1, defaults={"enabled_modules": ["loans"]})
        self.assertEqual(self.client.get("/api/modules/").data["modules"], [])
        self.assertEqual(self.enable("loans", "metrics").status_code, 200)
        self.assertEqual(self.client.get("/api/modules/").data["modules"], ["metrics"])
        self.assertEqual(self.enable("metrics").status_code, 200)
        self.assertEqual(self.enable("metrics", "loans").status_code, 400)
