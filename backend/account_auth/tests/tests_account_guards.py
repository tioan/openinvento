"""Rules of accounts that hold for every way to send a request, not only for the one of the app."""

from django.test import TestCase
from rest_framework.test import APIClient

from test_support import ALTERNATE_CREDENTIAL, CREDENTIAL

from ..models import CustomUser


class NewPasswordAfterTheFirstSignInTests(TestCase):
    """An account with require_reset keeps the flag until its password is another one."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username="admin", password=CREDENTIAL, name="Admin", require_reset=True,
        )
        self.client = APIClient()
        self.client.force_login(self.user)

    def reset(self, **data):
        response = self.client.post("/api/credentials/reset/", data, format="json")
        self.user.refresh_from_db()
        return response

    def assert_still_to_do(self, response):
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("password", response.data)
        self.assertEqual(self.user.username, "admin")
        self.assertEqual(self.user.name, "Admin")
        self.assertTrue(self.user.require_reset)
        self.assertTrue(self.user.check_password(CREDENTIAL))

    def test_the_password_cant_be_left_out(self):
        self.assert_still_to_do(self.reset(username="renamed", name="Renamed"))

    def test_an_empty_password_doesnt_count(self):
        self.assert_still_to_do(self.reset(username="renamed", password=""))
        self.assert_still_to_do(self.reset(username="renamed", password=None))

    def test_the_initial_password_cant_be_kept(self):
        self.assert_still_to_do(self.reset(username="renamed", password=CREDENTIAL))

    def test_a_new_password_ends_it(self):
        response = self.reset(username="renamed", password=ALTERNATE_CREDENTIAL)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["user"]["require_reset"])
        self.assertFalse(self.user.require_reset)
        self.assertEqual(self.user.username, "renamed")
        self.assertTrue(self.user.check_password(ALTERNATE_CREDENTIAL))

    def test_afterwards_the_name_can_be_changed_without_a_password(self):
        self.reset(username="admin", password=ALTERNATE_CREDENTIAL)

        response = self.reset(username="renamed", name="Renamed")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.user.username, "renamed")
        self.assertTrue(self.user.check_password(ALTERNATE_CREDENTIAL))

    def test_an_account_without_a_password_isnt_asked_for_one(self):
        self.user.set_unusable_password()
        self.user.save()
        self.client.force_login(self.user)

        response = self.reset(username="admin", name="Renamed")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(self.user.require_reset)
