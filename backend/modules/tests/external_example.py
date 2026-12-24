"""A small external module for tests, as a ZIP file in memory."""

import io
import json
import os
import subprocess  # nosec B404
import sys
import zipfile
from pathlib import Path

from modules.contract import API_VERSION

NAME = "example_ext"
BACKEND = Path(__file__).resolve().parents[2]

MODELS = '''from django.db import models


class Note(models.Model):
    entry = models.ForeignKey("inventory.InventoryEntry", on_delete=models.{on_delete}, null=True, related_name="+")
    text = models.CharField(max_length=100)
'''
MIGRATION = '''import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [("inventory", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Note",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("text", models.CharField(max_length=100)),
                ("entry", models.ForeignKey(null=True, on_delete=django.db.models.deletion.{on_delete}, related_name="+", to="inventory.inventoryentry")),
            ],
        ),
    ]
'''
URLS = '''from django.urls import path
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Note


class CountView(APIView):
    permission_classes = (IsAuthenticated,)
    without_role = "only counts"

    def get(self, request):
        return Response({"notes": Note.objects.count()})


urlpatterns = [path("count/", CountView.as_view())]
'''


def module_files(on_delete="DB_CASCADE", migration_on_delete=None, name=NAME, **manifest):
    manifest = {
        "name": "Example", "description": "Counts notes.", "uses": ["page"],
        "version": "1.0.0", "api": API_VERSION, "license": "MIT", **manifest,
    }
    return {
        "module.json": json.dumps({key: value for key, value in manifest.items() if value is not None}),
        "__init__.py": "",
        "apps.py": f'from django.apps import AppConfig\n\n\nclass ExampleConfig(AppConfig):\n    name = "modules.{name}"\n',
        "models.py": MODELS.format(on_delete=on_delete),
        "urls.py": URLS,
        "migrations/__init__.py": "",
        "migrations/0001_initial.py": MIGRATION.format(on_delete=migration_on_delete or on_delete),
    }


def zip_file(files, folder=NAME):
    """A ZIP file with these files below one folder. A key that is a ZipInfo is used as it is."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path, content in files.items():
            archive.writestr(path if isinstance(path, zipfile.ZipInfo) else f"{folder}/{path}", content)
    data.seek(0)
    return data


def manage(data_directory, *arguments, **environment):
    """Run manage.py in a process of its own, because modules are loaded at the start. Returns (code, output, log)."""
    inherited = {key: value for key, value in os.environ.items() if key not in ("DATABASE_PATH", "DEBUG", "CACHE_DIR")}
    result = subprocess.run(  # nosec B603
        [sys.executable, "manage.py", *arguments], cwd=BACKEND, capture_output=True, text=True, timeout=120, check=False,
        env=inherited | {
            "SECRET_KEY": "only-for-this-test-process", "OPENINVENTO_MODULES": "loans",  # nosec B105
            "DATA_DIRECTORY": str(data_directory), "PYTHONDONTWRITEBYTECODE": "1", **environment,
        },
    )
    return result.returncode, result.stdout, result.stderr
