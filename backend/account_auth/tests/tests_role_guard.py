"""A view that forgets to ask for the role can't change anything (see account_auth/role_views.py)."""
from django.contrib.auth.hashers import make_password
from django.db import connection, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.urls import path
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.test import APIClient
from rest_framework.views import APIView
from rest_framework.viewsets import ViewSet

from inventory.models import Inventory, Tag

from ..authentication import StandardOrAPIKeyAuthMixin
from ..models import CustomUser, InventoryRole, UserAPIKey
from ..role_views import READ_EDIT, InventoryAccessMixin, is_writing_sql
from ..roles import ROLE_NAMES, add_member


class ForgetfulView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """Finds the inventory, but nobody asks whether the user may edit it."""

    api_key_scope = "write"
    required_action = READ_EDIT

    def find(self, inventory_uuid):
        return get_object_or_404(self.get_accessible_inventories(), uuid=inventory_uuid)

    def post(self, request, inventory_uuid):
        Tag.objects.create(inventory=self.find(inventory_uuid), name="new")
        return Response(status=201)

    def patch(self, request, inventory_uuid):
        Inventory.objects.filter(pk=self.find(inventory_uuid).pk).update(name="changed")
        return Response()

    def put(self, request, inventory_uuid):
        Tag.objects.bulk_create([Tag(inventory=self.find(inventory_uuid), name=name) for name in ("one", "two")])
        return Response()

    def delete(self, request, inventory_uuid):
        with transaction.atomic():
            self.find(inventory_uuid).delete()
        return Response(status=204)


class AskingView(ForgetfulView):
    def find(self, inventory_uuid):
        return self.get_inventory(self.request, inventory_uuid)


class ForgetfulViewSet(InventoryAccessMixin, ViewSet):
    required_action = {"GET": "read", "rename": "admin"}  # noqa: RUF012

    def rename(self, request, inventory_uuid):
        # Asks, but for less than it declares.
        inventory = self.get_inventory(request, inventory_uuid, "edit")
        Inventory.objects.filter(pk=inventory.pk).update(name="changed")
        return Response()


class CatchingView(ForgetfulView):
    """Hides every error, and goes on once it has asked."""

    def post(self, request, inventory_uuid):
        try:
            super().post(request, inventory_uuid)
        except Exception as error:
            if request.query_params.get("raise"):
                raise APIException(f"Failed: {error}") from error
        inventory = self.get_inventory(request, inventory_uuid)
        try:
            Tag.objects.create(inventory=inventory, name="late")
        except Exception:
            return Response({"ok": False}, status=400)
        return Response({"ok": True})


class SilentView(InventoryAccessMixin, APIView):
    """Neither asks nor touches the database."""

    required_action = "edit"

    def get(self, request, inventory_uuid):
        return Response({"secret": 1})

    post = get


class InnerView(AskingView):
    pass


class OuterView(InventoryAccessMixin, APIView):
    """Calls another view, which asks for itself."""

    required_action = "edit"

    def post(self, request, inventory_uuid):
        if request.query_params.get("ask"):
            self.get_inventory(request, inventory_uuid)
        InnerView.as_view()(request._request, inventory_uuid=inventory_uuid)
        Tag.objects.create(inventory=Inventory.objects.get(uuid=inventory_uuid), name="outer")
        return Response()


def plain_view(request, inventory_uuid):
    Tag.objects.create(inventory=Inventory.objects.get(uuid=inventory_uuid), name="plain")
    return HttpResponse()


plain_view.login_required = False

urlpatterns = [
    path("api/forgets/<uuid:inventory_uuid>/", ForgetfulView.as_view()),
    path("api/asks/<uuid:inventory_uuid>/", AskingView.as_view()),
    path("api/set/<uuid:inventory_uuid>/", ForgetfulViewSet.as_view({"post": "rename"})),
    path("api/catches/<uuid:inventory_uuid>/", CatchingView.as_view()),
    path("api/silent/<uuid:inventory_uuid>/", SilentView.as_view()),
    path("api/outer/<uuid:inventory_uuid>/", OuterView.as_view()),
    path("api/plain/<uuid:inventory_uuid>/", plain_view),
]
handler500 = "openinvento.api_errors.handler500"


@override_settings(ROOT_URLCONF=__name__)
class RoleGuardTests(TransactionTestCase):
    """As in production, no transaction is around the request. One could undo what the guard let through."""

    def setUp(self):
        self.inventory = Inventory.objects.create(name="Workshop")
        self.users = {name: CustomUser.objects.create_user(username=name) for name in (*ROLE_NAMES.values(), "stranger")}
        for role in InventoryRole:
            add_member(self.inventory, self.users[ROLE_NAMES[role]], role)
        self.client = self.client_of("admin")

    def client_of(self, name):
        # As in production: an error in a view becomes a response.
        client = APIClient(raise_request_exception=False)
        client.force_login(self.users[name])
        return client

    def send(self, method, view, client=None, query="", **headers):
        return getattr(client or self.client, method)(f"/api/{view}/{self.inventory.uuid}/{query}", **headers)

    def assert_nothing_saved(self):
        self.assertEqual(Inventory.objects.get(pk=self.inventory.pk).name, "Workshop")
        self.assertFalse(Tag.objects.exists())

    def assert_stopped(self, *args, **kwargs):
        """The error 500 says nothing about the reason, the log does."""
        with self.assertLogs("django.request", "ERROR") as log:
            response = self.send(*args, **kwargs)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"detail": "Internal Server Error", "code": "internal_server_error"})
        self.assertIn("without asking for the role", log.output[0])
        return log.output[0]

    def test_a_forgotten_check_saves_nothing(self):
        for method in ("post", "patch", "put", "delete"):
            with self.subTest(method=method):
                self.assertIn(f"ForgetfulView wanted to write for {method.upper()}", self.assert_stopped(method, "forgets"))
                self.assert_nothing_saved()

    def test_asking_for_less_than_declared_saves_nothing(self):
        self.assert_stopped("post", "set")
        self.assert_nothing_saved()

    def test_a_view_that_catches_the_error_still_fails(self):
        for query in ("", "?raise=1"):
            with self.subTest(query=query):
                self.assert_stopped("post", "catches", query=query)
                self.assert_nothing_saved()

    def test_an_answer_without_asking_is_an_error_too(self):
        for method in ("get", "head", "post"):
            with self.subTest(method=method), self.assertLogs("django.request", "ERROR") as log:
                response = self.send(method, "silent")
                self.assertEqual(response.status_code, 500)
                self.assertNotIn(b"secret", response.content)
                self.assertIn("SilentView answered", log.output[0])

    def test_options_describe_the_view_without_asking(self):
        self.assertEqual(self.send("options", "silent").status_code, 200)

    def test_a_view_that_asks_can_write(self):
        for name in ("editor", "admin"):
            client = self.client_of(name)
            with self.subTest(role=name):
                self.assertEqual(self.send("post", "asks", client).status_code, 201)
                self.assertEqual(self.send("put", "asks", client).status_code, 200)
                self.assertEqual(self.send("patch", "asks", client).status_code, 200)
                self.assertEqual(Tag.objects.count(), 3)
                self.assertEqual(Inventory.objects.get(pk=self.inventory.pk).name, "changed")
                Tag.objects.all().delete()
        self.assertEqual(self.send("delete", "asks").status_code, 204)
        self.assertFalse(Inventory.objects.filter(pk=self.inventory.pk).exists())

    def test_refused_roles_get_the_same_answers_as_before(self):
        for name, status in (("viewer", 403), ("borrower", 403), ("stranger", 404)):
            for method in ("post", "patch", "put", "delete"):
                with self.subTest(role=name, method=method):
                    self.assertEqual(self.send(method, "asks", self.client_of(name)).status_code, status)
        self.assert_nothing_saved()

    def test_authentication_can_write(self):
        """An API key with an old hash gets a new one when it is used."""
        for view, status in (("asks", 201), ("forgets", 500)):
            key, secret = UserAPIKey.objects.create_key(name=view, user=self.users["editor"], scope="write")
            old_hash = make_password(secret)
            UserAPIKey.objects.filter(pk=key.pk).update(hashed_key=old_hash)
            client = APIClient(raise_request_exception=False)
            with self.subTest(view=view):
                response = self.send("post", view, client, headers={"Authorization": f"Api-Key {secret}"})
                self.assertEqual(response.status_code, status)
                self.assertNotEqual(UserAPIKey.objects.get(pk=key.pk).hashed_key, old_hash)
        self.assertEqual(Tag.objects.count(), 1)

    def test_a_view_inside_of_another_asks_only_for_itself(self):
        self.assert_stopped("post", "outer")
        self.assert_nothing_saved()
        self.assertEqual(self.send("post", "outer", query="?ask=1").status_code, 200)
        self.assertEqual(Tag.objects.count(), 2)

    def test_nothing_is_left_of_the_guard_after_a_request(self):
        self.assert_stopped("post", "forgets")
        self.assertEqual(connection.execute_wrappers, [])
        self.assertEqual(self.send("post", "asks").status_code, 201)
        self.assertEqual(connection.execute_wrappers, [])
        # The question of the last request doesn't count for the next one.
        self.assert_stopped("post", "forgets")
        self.assertEqual(self.send("get", "plain").status_code, 200)


class WritingSqlTests(SimpleTestCase):
    def test_commands_that_write(self):
        for sql in (
            'INSERT INTO "a" VALUES (1)', "  \n update a SET b = 1", "DELETE FROM a", "REPLACE INTO a VALUES (1)",
            "/* why */ INSERT INTO a VALUES (1)", "-- why\n-- SELECT\nDELETE FROM a", "DROP TABLE a", "",
            "WITH b AS (SELECT 1) INSERT INTO a SELECT * FROM b", "with b as (select 1) delete from a",
            "WITH b AS (SELECT 1) REPLACE  INTO a SELECT * FROM b", "WITH /* don't */ b AS (SELECT 'x') UPDATE a SET c = 1",
        ):
            with self.subTest(sql=sql):
                self.assertTrue(is_writing_sql(sql))

    def test_commands_that_do_not_write(self):
        for sql in (
            'SELECT "a"."update" FROM "a"', "(SELECT 1) UNION (SELECT 2)", "/* DELETE */ select 1", 'SAVEPOINT "s1"',
            'RELEASE SAVEPOINT "s1"', 'ROLLBACK TO SAVEPOINT "s1"', "BEGIN IMMEDIATE", "COMMIT", "PRAGMA foreign_keys",
            "EXPLAIN QUERY PLAN SELECT 1", """WITH "delete" AS (SELECT 'insert') SELECT REPLACE(a, 'b', 'c') FROM "delete" -- update""",
        ):
            with self.subTest(sql=sql):
                self.assertFalse(is_writing_sql(sql))
