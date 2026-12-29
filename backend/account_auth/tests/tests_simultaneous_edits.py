"""An administrator changes one thing about a user or the instance while something else about it changes."""

from django.test import TestCase
from rest_framework.test import APIClient

from test_support import ALTERNATE_CREDENTIAL, CREDENTIAL, meanwhile

from ..models import CustomUser, InstanceSettings


class SimultaneousEditTests(TestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL, name="Admin")
        self.user = CustomUser.objects.create_user(username="ben", password=CREDENTIAL, name="Ben")
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def patch(self, path, status=200, **data):
        response = self.client.patch(f"/api/{path}/", data, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def change_user(self, password=None, **values):
        """What the user or somebody else does at the same time."""
        def change():
            user = CustomUser.objects.get(pk=self.user.pk)
            for name, value in values.items():
                setattr(user, name, value)
            if password:
                user.set_password(password)
            user.save()
        return change

    def test_a_new_name_keeps_a_new_password_and_a_deactivation(self):
        CustomUser.objects.filter(pk=self.user.pk).update(require_reset=True)
        with meanwhile(self.change_user(ALTERNATE_CREDENTIAL, require_reset=False, is_active=False, is_superuser=True, is_staff=True)):
            answer = self.patch(f"users/{self.user.uuid}", name="Benjamin")
        self.assertEqual((answer["name"], answer["require_reset"], answer["is_superuser"]), ("Benjamin", False, True))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(ALTERNATE_CREDENTIAL))
        self.assertEqual(
            (self.user.name, self.user.require_reset, self.user.is_active, self.user.is_staff), ("Benjamin", False, False, True),
        )

    def test_a_new_password_keeps_a_new_name(self):
        with meanwhile(self.change_user(name="Benjamin")):
            self.patch(f"users/{self.user.uuid}", password=ALTERNATE_CREDENTIAL)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(ALTERNATE_CREDENTIAL))
        self.assertEqual((self.user.name, self.user.require_reset), ("Benjamin", True))

    def test_a_deleted_user_stays_deleted(self):
        with meanwhile(lambda: CustomUser.objects.filter(pk=self.user.pk).delete()):
            self.patch(f"users/{self.user.uuid}", status=404, name="Benjamin")
        self.assertFalse(CustomUser.objects.filter(username="ben").exists())

    def test_a_setting_of_the_instance_keeps_the_enabled_modules(self):
        InstanceSettings.get_solo()
        others = {"enabled_modules": ["loans"], "history_keeps_names": True}
        with meanwhile(lambda: InstanceSettings.objects.update(**others)):
            answer = self.patch("instance-settings", qr_codes_include_url=False)
        self.assertEqual((answer["enabled_modules"], answer["history_keeps_names"]), (["loans"], True))
        settings = InstanceSettings.get_solo()
        self.assertEqual((settings.enabled_modules, settings.qr_codes_include_url), (["loans"], False))
