"""Signing in and out, the forced change of credentials, and what administrators change about other accounts.

These tests describe what the app does today. Where that looks wrong, the test says so.
"""

from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from inventory.models import Inventory, InventoryEntry
from test_support import (
    ALTERNATE_CREDENTIAL,
    CREDENTIAL,
    SHORT_CREDENTIAL,
    WRONG_CREDENTIAL,
)

from ..models import CustomUser, InstanceSettings, Membership, Notification, UserAPIKey


def sign_in(identifier, password=CREDENTIAL, client=None, field="identifier"):
    client = client or APIClient()
    client.response = client.post("/api/login/", {field: identifier, "password": password}, format="json")
    return client


def is_signed_in(client):
    return client.get("/api/me/").data["authenticated"]


class SignInTestCase(TestCase):
    """Counts the sign-ins of each test anew, and allows as many as the tests need."""

    rate = "100/minute"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        rates = patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"auth": self.rate})
        rates.start()
        self.addCleanup(rates.stop)


class SignInTests(SignInTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_user(
            username="anna", email="anna@example.com", password=CREDENTIAL, name="Anna",
        )

    def test_the_session_belongs_to_the_account(self):
        client = sign_in("anna")

        self.assertEqual(client.response.status_code, 200, client.response.data)
        self.assertEqual(client.response.data["user"]["username"], "anna")
        self.assertNotIn("password", client.response.data["user"])
        me = client.get("/api/me/").data
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["user"]["uuid"], str(self.user.uuid))

    def test_the_name_can_come_in_three_fields(self):
        for field in ("identifier", "username", "email"):
            with self.subTest(field=field):
                self.assertTrue(is_signed_in(sign_in("anna", field=field)))

    def test_a_wrong_password_and_an_unknown_name_get_the_same_answer(self):
        wrong_password = sign_in("anna", WRONG_CREDENTIAL)
        unknown_name = sign_in("nobody")

        for client in (wrong_password, unknown_name):
            self.assertEqual(client.response.status_code, 401)
            self.assertEqual(client.response.data["code"], "invalid_credentials")
            self.assertFalse(is_signed_in(client))
        self.assertEqual(wrong_password.response.data, unknown_name.response.data)

    def test_both_fields_are_needed(self):
        for data in ({}, {"identifier": "anna"}, {"password": CREDENTIAL}, {"identifier": "", "password": ""}):
            with self.subTest(data=data):
                response = APIClient().post("/api/login/", data, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["code"], "credentials_required")

    def test_a_deactivated_account_cant_sign_in(self):
        CustomUser.objects.filter(pk=self.user.pk).update(is_active=False)

        client = sign_in("anna")

        self.assertEqual(client.response.status_code, 401)
        self.assertEqual(client.response.data["code"], "invalid_credentials")
        self.assertFalse(is_signed_in(client))

    def test_deactivating_an_account_ends_its_session(self):
        client = sign_in("anna")
        CustomUser.objects.filter(pk=self.user.pk).update(is_active=False)

        self.assertFalse(is_signed_in(client))

    def test_a_number_as_the_name_is_a_server_error(self):
        # Looks wrong: an answer with 400 or 401 would fit.
        client = APIClient(raise_request_exception=False)

        response = client.post("/api/login/", {"identifier": 5, "password": CREDENTIAL}, format="json")

        self.assertEqual(response.status_code, 500)
        self.assertFalse(is_signed_in(client))


class SignInWithEmailTests(SignInTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_user(username="anna", email="anna@example.com", password=CREDENTIAL)

    def allow(self):
        settings = InstanceSettings.get_solo()
        settings.allow_email_login = True
        settings.save()

    def test_it_is_refused_unless_the_instance_allows_it(self):
        client = sign_in("anna@example.com")

        self.assertEqual(client.response.status_code, 403)
        self.assertEqual(client.response.data["code"], "email_login_disabled")
        self.assertFalse(is_signed_in(client))

    def test_the_address_finds_the_account_in_any_case(self):
        self.allow()
        for address in ("anna@example.com", "Anna@Example.COM"):
            with self.subTest(address=address):
                client = sign_in(address)
                self.assertEqual(client.response.status_code, 200, client.response.data)
                self.assertEqual(client.response.data["user"]["username"], "anna")
                self.assertTrue(is_signed_in(client))

    def test_the_username_still_works(self):
        self.allow()
        self.assertTrue(is_signed_in(sign_in("anna")))

    def test_an_unknown_address_and_a_wrong_password_get_the_same_answer(self):
        self.allow()
        wrong_password = sign_in("anna@example.com", WRONG_CREDENTIAL)
        unknown_address = sign_in("nobody@example.com")

        self.assertEqual(wrong_password.response.status_code, 401)
        self.assertEqual(unknown_address.response.status_code, 401)
        self.assertEqual(wrong_password.response.data, unknown_address.response.data)


class SignInLimitTests(SignInTestCase):
    rate = "3/minute"

    def setUp(self):
        super().setUp()
        CustomUser.objects.create_user(username="anna", password=CREDENTIAL)

    def test_after_too_many_attempts_the_right_password_is_refused_too(self):
        for _ in range(3):
            self.assertEqual(sign_in("anna", WRONG_CREDENTIAL).response.status_code, 401)

        client = sign_in("anna")

        self.assertEqual(client.response.status_code, 429)
        self.assertIn("Retry-After", client.response)
        self.assertFalse(is_signed_in(client))


class SignOutAndCsrfTests(SignInTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_user(username="anna", password=CREDENTIAL)

    def test_signing_out_ends_the_session(self):
        client = sign_in("anna")
        old_session = client.cookies["sessionid"].value

        response = client.post("/api/logout/")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(is_signed_in(client))
        self.assertEqual(client.get("/api/sidebar/").status_code, 403)
        # Somebody who has kept the cookie gets nowhere with it.
        thief = APIClient()
        thief.cookies["sessionid"] = old_session
        self.assertFalse(is_signed_in(thief))

    def test_it_leaves_other_sessions_alone(self):
        phone, computer = sign_in("anna"), sign_in("anna")

        phone.post("/api/logout/")

        self.assertFalse(is_signed_in(phone))
        self.assertTrue(is_signed_in(computer))

    def test_signing_out_without_a_session_is_refused(self):
        self.assertEqual(APIClient().post("/api/logout/").status_code, 403)

    def test_a_session_needs_the_csrf_token_to_change_something(self):
        client = sign_in("anna", client=APIClient(enforce_csrf_checks=True))
        self.assertEqual(client.response.status_code, 200)

        refused = client.post("/api/logout/")
        self.assertEqual(refused.status_code, 403)
        self.assertTrue(is_signed_in(client))

        self.assertEqual(client.get("/api/csrf/").status_code, 200)
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post("/api/logout/", HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertFalse(is_signed_in(client))

    def test_the_csrf_cookie_needs_no_session(self):
        client = APIClient()

        response = client.get("/api/csrf/")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(client.cookies["csrftoken"].value)


class CredentialResetTests(SignInTestCase):
    """The page after the first sign-in, and the own account in the settings, which uses the same address."""

    def setUp(self):
        super().setUp()
        self.user = CustomUser.objects.create_user(
            username="admin", password=CREDENTIAL, name="Admin", require_reset=True,
        )
        self.client = sign_in("admin")

    def reset(self, **data):
        response = self.client.post("/api/credentials/reset/", data, format="json")
        self.user.refresh_from_db()
        return response

    def assert_unchanged(self, response, field):
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(list(response.data), [field])
        self.assertEqual(self.user.username, "admin")
        self.assertTrue(self.user.require_reset)
        self.assertTrue(self.user.check_password(CREDENTIAL))

    def test_the_new_name_and_password_replace_the_old_ones(self):
        self.assertTrue(self.client.response.data["user"]["require_reset"])

        response = self.reset(username="anna", password=ALTERNATE_CREDENTIAL)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["user"]["username"], "anna")
        self.assertFalse(response.data["user"]["require_reset"])
        self.assertEqual(self.user.name, "Admin")
        self.assertTrue(is_signed_in(sign_in("anna", ALTERNATE_CREDENTIAL)))
        self.assertFalse(is_signed_in(sign_in("anna", CREDENTIAL)))
        self.assertFalse(is_signed_in(sign_in("admin", ALTERNATE_CREDENTIAL)))

    def test_only_this_session_goes_on(self):
        other = sign_in("admin")

        self.reset(username="admin", password=ALTERNATE_CREDENTIAL)

        self.assertTrue(is_signed_in(self.client))
        self.assertFalse(is_signed_in(other))

    def test_api_keys_go_on(self):
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)

        self.reset(username="admin", password=ALTERNATE_CREDENTIAL)

        with_key = APIClient()
        with_key.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertTrue(is_signed_in(with_key))

    def test_a_weak_password_is_refused(self):
        for password in (SHORT_CREDENTIAL, "password", "1234567890"):
            with self.subTest(password=password):
                self.assert_unchanged(self.reset(username="admin", password=password), "password")

    def test_a_taken_name_is_refused(self):
        CustomUser.objects.create_user(username="anna", password=CREDENTIAL)

        self.assert_unchanged(self.reset(username="anna", password=ALTERNATE_CREDENTIAL), "username")

    def test_the_name_is_needed(self):
        self.assert_unchanged(self.reset(password=ALTERNATE_CREDENTIAL), "username")

    def test_a_name_that_only_differs_in_case_is_accepted(self):
        # Looks wrong: the user management refuses "Anna" next to "anna".
        CustomUser.objects.create_user(username="anna", password=CREDENTIAL)

        response = self.reset(username="Anna", password=ALTERNATE_CREDENTIAL)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(CustomUser.objects.filter(username__iexact="anna").count(), 2)

    def test_it_needs_a_session(self):
        response = APIClient().post(
            "/api/credentials/reset/", {"username": "anna", "password": ALTERNATE_CREDENTIAL}, format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_nothing_but_the_account_of_the_session_changes(self):
        other = CustomUser.objects.create_user(username="other", password=CREDENTIAL, require_reset=True)

        self.reset(username="admin", password=ALTERNATE_CREDENTIAL, uuid=str(other.uuid), is_superuser=True)

        other.refresh_from_db()
        self.assertTrue(other.require_reset)
        self.assertTrue(other.check_password(CREDENTIAL))
        self.assertFalse(self.user.is_superuser)


class AdministratorChangesAccountsTests(SignInTestCase):
    def setUp(self):
        super().setUp()
        self.admin = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL, name="Admin")
        self.user = CustomUser.objects.create_user(
            username="anna", email="anna@example.com", password=CREDENTIAL, name="Anna",
        )
        self.client = APIClient()
        self.client.force_login(self.admin)

    def allow_email(self):
        settings = InstanceSettings.get_solo()
        settings.allow_email_login = True
        settings.save()

    def change(self, user, **data):
        response = self.client.patch(f"/api/users/{user.uuid}/", data, format="json")
        user.refresh_from_db()
        return response

    def test_a_new_password_has_to_be_replaced_by_its_owner(self):
        session = sign_in("anna")

        response = self.change(self.user, password=ALTERNATE_CREDENTIAL)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("password", response.data)
        self.assertTrue(response.data["require_reset"])
        self.assertTrue(self.user.require_reset)
        self.assertFalse(is_signed_in(session))
        self.assertFalse(is_signed_in(sign_in("anna", CREDENTIAL)))
        self.assertTrue(sign_in("anna", ALTERNATE_CREDENTIAL).response.data["user"]["require_reset"])

    def test_other_changes_ask_for_no_new_password(self):
        session = sign_in("anna")

        response = self.change(self.user, name="Anna B.", username="anna-b")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((self.user.name, self.user.username), ("Anna B.", "anna-b"))
        self.assertFalse(self.user.require_reset)
        self.assertTrue(is_signed_in(session))

    def test_a_weak_password_is_refused(self):
        self.assertEqual(self.change(self.user, password="password").status_code, 400)
        self.assertTrue(self.user.check_password(CREDENTIAL))
        self.assertFalse(self.user.require_reset)

    def test_the_flag_itself_cant_be_set(self):
        self.assertEqual(self.change(self.user, require_reset=True).status_code, 200)
        self.assertFalse(self.user.require_reset)

    def test_making_somebody_an_administrator_opens_the_admin_portal_too(self):
        self.change(self.user, is_superuser=True)
        self.assertTrue(self.user.is_superuser)
        self.assertTrue(self.user.is_staff)

        self.change(self.user, is_superuser=False)
        self.assertFalse(self.user.is_superuser)
        self.assertFalse(self.user.is_staff)

    def test_the_last_administrator_stays_one(self):
        # Only two administrators who act at the same time get here: the second request still has the old account.
        self.client.logout()
        self.client.force_authenticate(user=self.admin)
        CustomUser.objects.filter(pk=self.admin.pk).update(is_superuser=False)
        CustomUser.objects.filter(pk=self.user.pk).update(is_superuser=True)

        demoted = self.change(self.user, is_superuser=False)
        deleted = self.client.delete(f"/api/users/{self.user.uuid}/")

        for response in (demoted, deleted):
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.data["code"], "last_admin_required")
        self.assertTrue(CustomUser.objects.get(pk=self.user.pk).is_superuser)

    def test_names_are_unique_in_any_case(self):
        response = self.change(self.admin, username="ANNA")

        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.data)
        self.assertEqual(self.change(self.user, username="Anna").status_code, 200)

        created = self.client.post("/api/users/", {"username": "aNNa", "password": CREDENTIAL}, format="json")
        self.assertEqual(created.status_code, 400)
        self.assertIn("username", created.data)

    def test_addresses_are_unique_in_any_case(self):
        self.allow_email()

        response = self.change(self.admin, email="Anna@Example.com")
        created = self.client.post(
            "/api/users/", {"username": "new", "password": CREDENTIAL, "email": "ANNA@example.com"}, format="json",
        )

        for refused in (response, created):
            self.assertEqual(refused.status_code, 400)
            self.assertIn("email", refused.data)
        self.assertFalse(CustomUser.objects.filter(username="new").exists())
        self.assertEqual(self.change(self.user, email="anna@example.com", name="Same").status_code, 200)

    def test_several_accounts_can_be_without_an_address(self):
        self.allow_email()

        self.assertEqual(self.change(self.user, email="").status_code, 200)
        self.assertIsNone(self.user.email)
        self.assertEqual(self.change(self.admin, email="").status_code, 200)
        self.assertIsNone(self.admin.email)

    def test_an_unknown_account_is_not_found(self):
        address = "/api/users/00000000-0000-0000-0000-000000000000/"
        self.assertEqual(self.client.patch(address, {"name": "X"}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(address).status_code, 404)


class DeletedAccountTests(SignInTestCase):
    """What stays when an administrator deletes an account."""

    def setUp(self):
        super().setUp()
        self.admin = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL, name="Admin")
        self.client = APIClient()
        self.client.force_login(self.admin)
        response = self.client.post("/api/users/", {"username": "anna", "password": CREDENTIAL}, format="json")
        self.user = CustomUser.objects.get(uuid=response.data["uuid"])
        self.own = self.user.inventories.get()
        self.entry = InventoryEntry.objects.create(name="Shelf", type="area", inventory=self.own)
        self.shared = Inventory.objects.create(name="Shared")
        self.shared.users.add(self.user, self.admin)

    def test_access_ends_at_once(self):
        session = sign_in("anna")
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
        with_key = APIClient()
        with_key.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        Notification.objects.create(user=self.user, kind="info", title="Hello")
        self.assertTrue(is_signed_in(session))
        self.assertTrue(is_signed_in(with_key))

        response = self.client.delete(f"/api/users/{self.user.uuid}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(is_signed_in(session))
        self.assertEqual(with_key.get("/api/me/").status_code, 401)
        self.assertEqual(sign_in("anna").response.status_code, 401)
        self.assertFalse(UserAPIKey.objects.exists())
        self.assertFalse(Notification.objects.exists())

    def test_the_inventories_stay_also_one_without_members(self):
        self.client.delete(f"/api/users/{self.user.uuid}/")

        self.assertTrue(InventoryEntry.objects.filter(pk=self.entry.pk, inventory=self.own).exists())
        self.assertFalse(Membership.objects.filter(inventory=self.own).exists())
        self.assertEqual(list(self.shared.users.all()), [self.admin])
