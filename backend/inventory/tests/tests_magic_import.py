"""The magic import: a photo goes to the provider of the inventory, and drafts of articles come back.

These tests describe what the app does today. Where that looks wrong, the test says so.
"""

import io
import os
import uuid
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from test_support import CREDENTIAL
from third_party_providers.models import ThirdPartyProvider

from ..models import Inventory, InventoryEntry


class MagicImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        cls.inventory = Inventory.objects.create(name="Home")
        cls.other = Inventory.objects.create(name="Club")
        cls.inventory.users.add(cls.user)
        cls.other.users.add(cls.user)
        cls.provider = cls.new_provider(cls.inventory, "Vision", "the-key")

    @staticmethod
    def new_provider(inventory, name, key="", **values):
        provider = ThirdPartyProvider(**{
            "inventory": inventory, "provider": "gemini", "type": "object_detection_llm", "name": name,
            "model_name": "gemini-pro", **values,
        })
        if key:
            provider.api_key = key
        provider.save()
        return provider

    def setUp(self):
        self.client = APIClient(raise_request_exception=False)
        self.client.force_authenticate(self.user)

    def post(self, result=None, image_format="PNG", **data):
        """Answers the photo with the result, which can be an error. self.calls has what the detection got."""
        self.calls = []

        def analyze(provider, path, **options):
            with Image.open(path) as image:
                self.calls.append({"provider": provider, "path": path, "format": image.format, **options})
            if isinstance(result, Exception):
                raise result
            return result

        file = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(file, image_format)
        image = SimpleUploadedFile("photo", file.getvalue(), content_type=f"image/{image_format.lower()}")
        with patch("ai_features.object_detection.main.analyze_image_to_json_objects", analyze):
            return self.client.post("/api/entries/magic-import/", {
                "image": image, "inventory": str(self.inventory.pk), "provider": str(self.provider.pk), **data,
            }, format="multipart")

    def test_the_found_objects_come_back_as_drafts(self):
        response = self.post({"objects": [
            {"name": " Drill ", "quantity": 2, "description": "Blue", "icon": "Drill"},
            {"name": "Screws", "quantity": "50", "icon": "Wrench"},
        ]})

        self.assertEqual(response.status_code, 200, response.data)
        rest = {"area": None, "shelf": None, "box": None, "category": None, "stock_tracking": False}
        self.assertEqual(response.data["articles"], [
            {"name": "Drill", "description": "Blue", "quantity": 2, "icon": "Drill", **rest},
            {"name": "Screws", "description": "", "quantity": 50, "icon": "Wrench", **rest},
        ])
        # Only the person who sees the drafts saves them.
        self.assertFalse(InventoryEntry.objects.exists())

    def test_the_provider_gets_the_photo_its_key_and_its_model(self):
        for image_format in ("PNG", "JPEG"):
            with self.subTest(format=image_format):
                self.assertEqual(self.post({"objects": []}, image_format).status_code, 200)
                (call,) = self.calls
                self.assertEqual(
                    (call["provider"], call["format"], call["api_key"], call["model"]),
                    ("gemini", image_format, "the-key", "gemini-pro"),
                )

    def test_the_photo_doesnt_stay_on_the_disk(self):
        for result in ({"objects": []}, RuntimeError("no answer"), None):
            with self.subTest(result=result):
                self.post(result)
                self.assertFalse(os.path.exists(self.calls[0]["path"]))

    def test_what_the_model_makes_up_is_tidied(self):
        response = self.post({"objects": [
            {"name": "x" * 300, "description": "y" * 2000, "quantity": 0, "icon": "Rocket"},
            {"name": "Many", "quantity": "many", "icon": None}, {"name": "None", "quantity": None, "icon": ["Drill"]},
            {"name": "Less", "quantity": -3}, {"name": "  "}, {"quantity": 3},
        ]})

        self.assertEqual(response.status_code, 200, response.data)
        first, *others = response.data["articles"]
        self.assertEqual((len(first["name"]), len(first["description"])), (100, 750))
        self.assertEqual([article["name"] for article in others], ["Many", "None", "Less"])
        self.assertEqual({article["quantity"] for article in response.data["articles"]}, {1})
        self.assertEqual({article["icon"] for article in response.data["articles"]}, {"Package"})

    def test_a_failed_analysis_has_one_answer_without_details(self):
        for result in (
            RuntimeError("the-key was refused"), None, [], {}, {"objects": {}}, {"objects": ["Drill"]},
        ):
            with self.subTest(result=result):
                response = self.post(result)
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.data["code"], "image_analysis_failed")
                self.assertNotIn("the-key", response.content.decode())

    def test_only_a_fitting_provider_of_the_same_inventory_is_used(self):
        for provider in (
            "", "no-uuid", uuid.uuid4(), self.new_provider(self.other, "Other", "x").pk,
            self.new_provider(self.inventory, "Chat", "x", type="llm").pk,
        ):
            with self.subTest(provider=provider):
                response = self.post({"objects": []}, provider=str(provider))
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.data["code"], "provider_not_configured")
                self.assertEqual(self.calls, [])

    def test_gemini_without_a_key(self):
        provider = self.new_provider(self.inventory, "No key")

        response = self.post({"objects": []}, provider=str(provider.pk))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["code"], "provider_api_key_missing")
        self.assertEqual(self.calls, [])

    def test_ollama_needs_no_key(self):
        provider = self.new_provider(self.inventory, "Local", provider="ollama")

        self.assertEqual(self.post({"objects": []}, provider=str(provider.pk)).status_code, 200)
        self.assertEqual(self.calls[0]["provider"], "ollama")

    @override_settings(MAX_FILE_SIZE=10)
    def test_a_photo_that_is_too_large(self):
        response = self.post({"objects": []})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "file_too_large")
        self.assertEqual(self.calls, [])

    def test_a_key_from_before_a_new_secret_key_is_a_server_error(self):
        # Looks wrong: after SECRET_KEY has changed, nothing says that the key has to be entered again.
        with override_settings(SECRET_KEY="another-secret-key-of-another-instance"):
            response = self.post({"objects": []})

        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.calls, [])
