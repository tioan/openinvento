"""A backup is only worth something if a new instance runs with it: unpack it, start, sign in, open a photo."""

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from inventory.models import ArticleAttachment, Inventory, InventoryEntry
from inventory.tests.tests_public_images import encode
from test_support import CREDENTIAL, WRONG_CREDENTIAL
from third_party_providers.models import ThirdPartyProvider

# Runs in a process of its own, with nothing but the unpacked folder and the same SECRET_KEY.
VISIT = """
import json, os, sys
import django
django.setup()
from django.test import Client
from third_party_providers.models import ThirdPartyProvider

plan = json.loads(sys.argv[1])
client = Client()
refused = client.post("/api/login/", {"identifier": "admin", "password": plan["wrong"]}, content_type="application/json")
signed_in = client.post("/api/login/", {"identifier": "admin", "password": plan["password"]}, content_type="application/json")
print("RESULT " + json.dumps({
    "refused": refused.status_code,
    "signed_in": signed_in.status_code,
    "entries": [entry["name"] for entry in client.get("/api/entries/").json()],
    "files": {path: b"".join(client.get("/media/" + path).streaming_content).hex() for path in plan["files"]},
    "without_session": Client().get("/media/" + plan["files"][0]).status_code,
    "key": ThirdPartyProvider.objects.get().api_key,
}))
"""


class RestoreTests(TransactionTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "data"
        self.restored = Path(folder.name) / "restored"
        self.data.mkdir()
        directories = override_settings(DATA_DIR=self.data, MEDIA_ROOT=self.data / "media")
        directories.enable()
        self.addCleanup(directories.disable)
        self.admin = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL, name="Admin")

    def fill(self):
        from PIL import Image

        inventory = Inventory.objects.create(name="Home")
        inventory.users.add(self.admin)
        photo = SimpleUploadedFile("photo.jpg", encode(Image.new("RGB", (20, 20), "red"), "JPEG"))
        drill = InventoryEntry.objects.create(inventory=inventory, type="article", name="Drill", image=photo)
        manual = ArticleAttachment.objects.create(
            entry=drill, name="Manual", file=SimpleUploadedFile("manual.pdf", b"%PDF-1.4\n%%EOF"),
        )
        provider = ThirdPartyProvider(inventory=inventory, provider="gemini", type="llm", name="Gemini", model_name="m")
        provider.api_key = "key-of-the-provider"
        provider.save()
        return {name: (self.data / "media" / name).read_bytes() for name in (drill.image.name, manual.file.name)}

    def run_restored(self, *arguments):
        environment = {
            key: value for key, value in os.environ.items()
            if key not in ("DATABASE_PATH", "CACHE_DIR", "MEDIA_ROOT", "APP_URL", "APP_URLS", "ALLOWED_HOSTS")
        }
        result = subprocess.run(
            [sys.executable, *arguments], cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=300, check=False,
            env={
                **environment, "DATA_DIRECTORY": str(self.restored), "SECRET_KEY": settings.SECRET_KEY,
                "DJANGO_SETTINGS_MODULE": "openinvento.settings", "INIT_ADMIN_USERNAME": "somebody",
                "INIT_ADMIN_PASSWORD": WRONG_CREDENTIAL,
            },
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_an_empty_folder_becomes_the_same_instance(self):
        files = self.fill()
        client = APIClient()
        client.force_login(self.admin)
        archive = self.data.parent / "backup.zip"
        archive.write_bytes(b"".join(client.get("/api/instance-settings/backup/").streaming_content))
        with zipfile.ZipFile(archive) as backup:
            self.assertIsNone(backup.testzip())
            backup.extractall(self.restored)

        # What docker/entrypoint.sh does before it starts the server.
        self.run_restored("manage.py", "migrate", "--noinput")
        self.assertIn("Users already exist", self.run_restored("manage.py", "create_initial_admin"))
        output = self.run_restored("-c", VISIT, json.dumps(
            {"password": CREDENTIAL, "wrong": WRONG_CREDENTIAL, "files": list(files)},
        ))

        result = json.loads(output.partition("RESULT ")[2].splitlines()[0])
        self.assertEqual(result["refused"], 401)
        self.assertEqual(result["signed_in"], 200)
        self.assertEqual(result["entries"], ["Drill"])
        self.assertEqual(result["files"], {name: content.hex() for name, content in files.items()})
        self.assertNotEqual(result["without_session"], 200)
        self.assertEqual(result["key"], "key-of-the-provider")
