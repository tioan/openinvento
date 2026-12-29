"""SQLite lets one process write at a time. The others have to wait for it instead of failing, and not for long."""

import tempfile
from threading import Event
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from inventory.entry_events import track_entry_changes
from inventory.models import Inventory, InventoryEntry, strip_image_metadata
from inventory.pieces import change_stock, locked_entries
from modules.loans.tests.simultaneous import run_simultaneously
from test_support import CREDENTIAL

from .tests_entry_photos import photo_file


class SimultaneousChangesTests(TestCase):
    def test_a_change_that_reads_first_does_not_fail_when_somebody_else_writes(self):
        inventory = Inventory.objects.create(name="Workshop")
        entry = InventoryEntry.objects.create(name="Drill", type="article", quantity=3, inventory=inventory)
        has_read, has_written = Event(), Event()

        def rename():
            with track_entry_changes(entry):
                has_read.set()
                # Time for the other one to write. It can't, so this always waits until the end.
                has_written.wait(timeout=1)
                InventoryEntry.objects.filter(pk=entry.pk).update(name="Cordless drill")

        def take_one():
            has_read.wait(timeout=10)
            with locked_entries([entry.pk]) as entries:
                change_stock(entries[entry.pk], -1)
            has_written.set()

        results, stored = run_simultaneously(
            rename, take_one, afterwards=lambda: InventoryEntry.objects.values_list("name", "quantity").get(pk=entry.pk),
        )

        self.assertEqual(results, [None, None])
        self.assertEqual(stored, ("Cordless drill", 2))


class PhotosOutsideOfTransactionsTests(TransactionTestCase):
    """Scaling down a photo takes a moment, and in a transaction everybody else would have to wait for it."""

    def test_uploaded_photos_are_cleaned_once_and_before_the_transaction(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        inventory = Inventory.objects.create(name="Workshop")
        inventory.users.add(user)
        entry = InventoryEntry.objects.create(name="Drill", type="article", inventory=inventory)
        client = APIClient()
        client.force_authenticate(user)
        new = {"name": "Saw", "type": "article", "inventory": str(inventory.pk)}
        in_transaction = []

        def clean(*args):
            in_transaction.append(connection.in_atomic_block)
            return strip_image_metadata(*args)

        for name, send, url, data in (
            ("create", client.post, "/api/entries/", new),
            ("update", client.patch, f"/api/entries/{entry.pk}/", {}),
            ("further photo", client.post, f"/api/entries/{entry.pk}/photos/", {}),
        ):
            in_transaction.clear()
            with (
                self.subTest(name), override_settings(MEDIA_ROOT=media.name),
                patch("inventory.models.strip_image_metadata", side_effect=clean),
            ):
                response = send(url, {**data, "image": photo_file()}, format="multipart")

                self.assertIn(response.status_code, (200, 201), response.content)
                self.assertTrue(response.json()["image"])
                # The photo and its small version.
                self.assertEqual(in_transaction, [False, False])
