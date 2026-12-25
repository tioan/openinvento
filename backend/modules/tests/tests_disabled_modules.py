"""Every address of every module is hidden while the module is disabled, also from administrators."""

import re
import uuid

from django.test import TestCase
from django.urls import URLPattern, get_resolver, resolve
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from modules.registry import get_available_modules
from test_support import CREDENTIAL

HIDDEN = {"detail": "Not found."}
VALUES = {"uuid": str(uuid.UUID(int=1)), "int": "1", "str": "x", "slug": "x", "path": "x"}


def with_values(route):
    """A route from path(), or the expression of a route that a router of REST framework made."""
    route = re.sub(r"\(\?P<\w+>([^)]*)\)", lambda match: VALUES["int" if match[1] == r"\d+" else "uuid"], route)
    route = route.removeprefix("^").removesuffix("$").replace("\\", "")
    return re.sub(r"<(?:(\w+):)?\w+>", lambda match: VALUES[match[1] or "str"], route)


def addresses(resolver=None, prefix=""):
    """The addresses of all routes, with a value for each parameter."""
    for pattern in (resolver or get_resolver()).url_patterns:
        if "format" in str(pattern.pattern):  # The same address again, with a suffix such as .json.
            continue
        route = prefix + with_values(str(pattern.pattern))
        if isinstance(pattern, URLPattern):
            yield f"/{route}"
        else:
            yield from addresses(pattern, route)


class DisabledModuleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL)
        everything = list(addresses())
        cls.modules = {
            module.name: [address for address in everything if address.startswith(f"/api/{module.url_prefix}")]
            for module in get_available_modules() if module.url_prefix
        }

    def setUp(self):
        self.client = APIClient(raise_request_exception=False)
        self.client.force_authenticate(self.user)

    def enable(self, *names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(names)
        settings.save()

    def is_hidden(self, address):
        response = self.client.get(address)
        return response.status_code == 404 and response["Content-Type"] == "application/json" and response.json() == HIDDEN

    def test_there_are_modules_with_routes(self):
        self.assertGreater(len(self.modules), 2)
        for name, routes in self.modules.items():
            with self.subTest(module=name):
                self.assertTrue(routes)
                for address in routes:
                    resolve(address)

    def test_routes_are_hidden_while_the_module_is_disabled(self):
        for name, routes in self.modules.items():
            # All others are enabled, so this one can't be hidden by accident.
            self.enable(*(other for other in self.modules if other != name))
            for address in routes:
                with self.subTest(module=name, address=address):
                    self.assertTrue(self.is_hidden(address))

    def test_routes_are_there_once_the_module_is_enabled(self):
        for name, routes in self.modules.items():
            self.enable(name)
            with self.subTest(module=name):
                self.assertFalse(all(self.is_hidden(address) for address in routes))
