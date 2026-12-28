import json
import tempfile
from dataclasses import replace
from pathlib import Path

from django.core import checks
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from test_support import CREDENTIAL

from ..checks import check_anonymous_module_views, check_module, check_module_roles
from ..manifest import ManifestError, ModuleManifest, SettingField, load_manifest
from ..registry import get_available_modules


class ManifestTests(SimpleTestCase):
    def load(self, content):
        with tempfile.TemporaryDirectory() as directory:
            if content is not None:
                text = content if isinstance(content, str) else json.dumps(content)
                Path(directory, "module.json").write_text(text, encoding="utf-8")
            return load_manifest("example", directory)

    def assert_invalid(self, content, message):
        with self.assertRaisesRegex(ManifestError, message):
            self.load(content)

    def test_valid_manifest(self):
        manifest = self.load({"name": " Example ", "description": "Does things.", "uses": ["page", "entry-card"]})
        self.assertEqual(manifest, ModuleManifest(name="Example", description="Does things.", uses=("page", "entry-card")))

    def test_description_and_uses_are_optional(self):
        self.assertEqual(self.load({"name": "Example"}), ModuleManifest(name="Example", description="", uses=()))

    def test_invalid_manifests_name_the_module_and_the_problem(self):
        self.assert_invalid(None, r"^Module 'example': module.json is missing")
        self.assert_invalid("{not json", "can't be read")
        self.assert_invalid([], "must contain a JSON object")
        self.assert_invalid({"name": "Example", "label": "x"}, "unknown keys: label")
        self.assert_invalid({"description": "No name"}, '"name"')
        self.assert_invalid({"name": "  "}, '"name"')
        self.assert_invalid({"name": {"en": "Example"}}, '"name"')
        self.assert_invalid({"name": "Example", "description": 1}, '"description"')
        self.assert_invalid({"name": "Example", "uses": "page"}, '"uses" that is not a list')
        self.assert_invalid({"name": "Example", "uses": ["pages"]}, 'unknown "uses" values: pages')
        self.assert_invalid({"name": "Example", "uses": ["page", "page"]}, "more than once")

    def test_settings(self):
        manifest = self.load({"name": "Example", "settings": {
            "instance": [
                {"key": "days", "label": " Days ", "type": "number", "default": 7, "min": 1, "max": 90},
                {"key": "active", "label": "Active", "type": "bool"},
            ],
            "inventory": [
                {"key": "size", "label": "Size", "type": "select", "options": [{"value": "s", "label": "Small"}]},
            ],
        }})
        self.assertEqual(manifest.instance_settings, (
            SettingField(key="days", label="Days", type="number", default=7, min=1, max=90),
            SettingField(key="active", label="Active", type="bool", default=False),
        ))
        self.assertEqual(manifest.settings_for("inventory"), (
            SettingField(key="size", label="Size", type="select", options=(("s", "Small"),)),
        ))

    def test_invalid_settings_name_the_problem(self):
        def field(**changes):
            entry = {"key": "days", "label": "Days", "type": "number", **changes}
            return {"name": "Example", "settings": {"instance": [entry]}}

        self.assert_invalid({"name": "Example", "settings": []}, "not an object with instance and inventory")
        self.assert_invalid({"name": "Example", "settings": {"user": []}}, "not an object with instance and inventory")
        self.assert_invalid({"name": "Example", "settings": {"instance": {}}}, "that are not a list")
        self.assert_invalid(field(key="Days"), 'valid "key"')
        self.assert_invalid(field(label=""), '"label" for the setting \'days\'')
        self.assert_invalid(field(type="date"), "unknown type")
        self.assert_invalid(field(help="x"), "unknown keys in the setting 'days': help")
        self.assert_invalid(field(default="7"), 'wrong "default"')
        self.assert_invalid(field(default=0, min=1), 'wrong "default"')
        self.assert_invalid(field(type="secret", default="x"), 'wrong "default"')
        self.assert_invalid(field(min=5, max=1), 'wrong "min" or "max"')
        self.assert_invalid(field(type="string", max=5), 'wrong "min" or "max"')
        self.assert_invalid(field(type="select"), '"options"')
        self.assert_invalid(field(type="select", options=["s"]), '"options"')
        self.assert_invalid(field(options=[{"value": "s", "label": "Small"}]), '"options"')
        twice = field()
        twice["settings"]["instance"] *= 2
        self.assert_invalid(twice, "more than once")

    def test_every_installed_module_has_a_manifest(self):
        modules = {module.name: module.manifest for module in get_available_modules()}
        self.assertEqual(modules["loans"].uses, ("entry-card", "list-actions", "notify", "page", "public-page", "scan-actions"))
        self.assertEqual(modules["publicpage"].uses, ("entry-card", "notify", "public-page"))
        self.assertEqual(modules["metrics"].uses, ())


class AnonymousViewCheckTests(SimpleTestCase):
    def module(self, patterns, uses=()):
        loans = next(module for module in get_available_modules() if module.name == "loans")
        return replace(
            loans,
            name="example",
            urlconf=patterns,
            manifest=ModuleManifest(name="Example", description="", uses=uses),
        )

    def check(self, patterns, uses=()):
        from modules.tests import urls_check

        module = self.module(getattr(urls_check, patterns), uses)
        return check_module(module)

    def roles(self, patterns, uses=()):
        from modules.tests import urls_check

        return check_module_roles(self.module(getattr(urls_check, patterns), uses))

    def test_views_that_say_which_role_they_need_pass(self):
        self.assertEqual(self.roles("with_roles"), [])

    def test_views_that_do_not_say_which_role_they_need_fail(self):
        # Also in a module with public pages: it says for each of them why it needs no role.
        for uses in ((), ("public-page",)):
            errors = self.roles("without_roles", uses)
            self.assertEqual({error.id for error in errors}, {"modules.E005"})
            for error, (route, reason) in zip(errors, (
                ("signed-in", "doesn't ask for the role"), ("forgotten", "doesn't say which role"),
                ("misspelled", "doesn't exist: edti"), ("declaring", "doesn't ask for the role"),
                ("plain", "doesn't ask for the role"),
            ), strict=True):
                self.assertIn(f"/api/loans/{route}/", error.msg)
                self.assertIn(reason, error.msg)

    def test_views_that_need_a_login_pass(self):
        self.assertEqual(self.check("signed_in"), [])

    def test_anonymous_view_without_public_page_fails(self):
        errors = self.check("open_view")
        self.assertEqual([error.id for error in errors], ["modules.E001"])
        self.assertEqual(errors[0].level, checks.ERROR)
        self.assertIn("/api/loans/nested/open/", errors[0].msg)
        self.assertIn("AllowAny", errors[0].msg)

    def test_read_only_anonymous_view_fails(self):
        errors = self.check("read_only")
        self.assertIn("IsAuthenticatedOrReadOnly", errors[0].msg)

    def test_plain_django_view_fails(self):
        errors = self.check("plain")
        self.assertIn("not a Django REST framework view", errors[0].msg)

    def test_permissions_given_to_as_view_count(self):
        self.assertIn("AllowAny", self.check("as_view_override")[0].msg)

    def test_combined_permissions_are_followed(self):
        self.assertIn("AllowAny", self.check("or_any")[0].msg)
        self.assertEqual(self.check("and_signed_in"), [])
        self.assertIn("can't follow", self.check("negated")[0].msg)

    def test_unknown_permission_needs_a_login_permission_next_to_it(self):
        self.assertIn("OwnPermission", self.check("own_permission")[0].msg)
        self.assertEqual(self.check("own_with_login"), [])

    def test_every_listed_permission_must_allow_the_request(self):
        self.assertEqual(self.check("listed_with_allow_any"), [])

    def test_view_without_authentication_but_with_login_permission_passes(self):
        # Nobody can open it, which is a bug, but not a public view.
        self.assertEqual(self.check("no_authentication"), [])

    def test_subclass_of_a_login_permission_counts_as_unknown(self):
        self.assertIn("LoginSubclass", self.check("login_subclass")[0].msg)

    def test_overridden_get_permissions_counts_as_anonymous(self):
        self.assertIn("get_permissions()", self.check("choosing")[0].msg)
        self.assertIn("get_permissions()", self.check("choosing_in_as_view")[0].msg)

    def test_anonymous_view_with_public_page_passes(self):
        self.assertEqual(self.check("open_view", uses=("public-page",)), [])

    def test_installed_modules_pass(self):
        self.assertEqual(check_anonymous_module_views(), [])


class ModuleListAPITests(TestCase):
    def setUp(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["publicpage"]
        settings.save()
        self.client = APIClient()
        self.admin = CustomUser.objects.create_user(username="admin", password=CREDENTIAL, is_staff=True)
        self.client.force_authenticate(user=self.admin)

    def test_instance_settings_list_modules_with_their_manifest(self):
        response = self.client.get("/api/instance-settings/")
        self.assertEqual(response.status_code, 200)
        modules = {module["name"]: module for module in response.data["available_modules"]}
        self.assertEqual(modules["publicpage"]["label"], "Public page")
        self.assertTrue(modules["publicpage"]["description"])
        self.assertEqual(modules["publicpage"]["uses"], ["entry-card", "notify", "public-page"])
        self.assertEqual(modules["loans"]["uses"], ["entry-card", "list-actions", "notify", "page", "public-page", "scan-actions"])

    def test_enabled_modules_come_with_their_uses(self):
        response = self.client.get("/api/modules/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {
            "modules": ["publicpage"],
            "uses": {"publicpage": ["entry-card", "notify", "public-page"]},
            "inventory_settings": {},
        })
