"""The version check in the settings, with a stand-in for the releases on GitHub.

These tests describe what the app does today. Where that looks wrong, the test says so.
"""

import os
from unittest.mock import Mock, patch

import requests
from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from test_support import CREDENTIAL

from ..version_fetching import VersionFetcher


def release(tag, **values):
    return {
        "tag_name": tag, "name": f"Release {tag}", "body": f"What is new in {tag}", "published_at": "2026-01-01T00:00:00Z",
        "html_url": f"https://github.example/{tag}", "draft": False, "prerelease": False, **values,
    }


class VersionCheckTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL))

    def check(self, installed, releases):
        """releases is the list from GitHub, newest first, or an error."""
        answer = Mock()
        answer.json.return_value = releases
        effect = {"side_effect": releases} if isinstance(releases, Exception) else {"return_value": answer}
        with patch.dict(os.environ, {"APP_VERSION": installed}), patch("requests.get", **effect) as get:
            response = self.client.get("/api/instance-settings/version-check/")
        self.assertTrue(get.call_args.kwargs["timeout"])
        return response

    def test_the_changelog_has_every_newer_release(self):
        response = self.check("v1.1.0", [release("v1.3.0"), release("v1.2.0"), release("v1.1.0"), release("v1.0.0")])

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["newer_version_available"])
        self.assertEqual(response.data["current_version"], "v1.1.0")
        self.assertEqual(response.data["latest_release"]["tag_name"], "v1.3.0")
        self.assertEqual([item["tag_name"] for item in response.data["changelog"]], ["v1.3.0", "v1.2.0"])
        self.assertEqual(response.data["changelog"][1], {
            "tag_name": "v1.2.0", "name": "Release v1.2.0", "body": "What is new in v1.2.0",
            "published_at": "2026-01-01T00:00:00Z", "html_url": "https://github.example/v1.2.0",
        })

    def test_the_newest_version_has_nothing_to_show(self):
        for installed in ("v1.3.0", "1.3.0", " V1.3.0 "):
            with self.subTest(installed=installed):
                response = self.check(installed, [release("v1.3.0"), release("v1.2.0")])
                self.assertFalse(response.data["newer_version_available"])
                self.assertEqual(response.data["changelog"], [])

    def test_without_any_release(self):
        response = self.check("v1.0.0", [])

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["newer_version_available"])
        self.assertIsNone(response.data["latest_release"])
        self.assertEqual(response.data["changelog"], [])

    def test_a_version_that_was_never_released_counts_as_older_than_all(self):
        # Looks wrong for a version that is newer than the last release, such as one from the branch main: only equal
        # and different are told apart, so an older release is announced as an update.
        response = self.check("v2.0.0", [release("v1.3.0"), release("v1.2.0")])

        self.assertTrue(response.data["newer_version_available"])
        self.assertEqual([item["tag_name"] for item in response.data["changelog"]], ["v1.3.0", "v1.2.0"])

    def test_github_cant_be_reached(self):
        for error in (requests.ConnectionError("secret detail"), requests.Timeout()):
            with self.subTest(error=error):
                response = self.check("v1.0.0", error)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.data["code"], "release_info_unavailable")
                self.assertNotIn("secret detail", response.content.decode())

    def test_an_error_of_github(self):
        answer = requests.Response()
        answer.status_code = 403
        with patch("requests.get", return_value=answer):
            response = self.client.get("/api/instance-settings/version-check/")

        self.assertEqual(response.status_code, 503)

    def test_a_changelog_needs_the_installed_version(self):
        with patch("requests.get") as get, self.assertRaises(ValueError):
            VersionFetcher().fetch_changelog_since_version()
        get.assert_not_called()
