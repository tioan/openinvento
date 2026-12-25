"""The HomeBox import from the request to the entries: files, links, custom fields, limits and broken answers.

HomeBox itself is a stand-in here that answers in the place of requests.Session.get; no request leaves the tests.
These tests describe what the app does today. Where that looks wrong, the test says so.
"""

import io
import json
import tempfile
from importlib import import_module
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import requests
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InventoryRole, Membership
from test_support import CREDENTIAL

from ..models import (
    ArticleAttachment,
    ArticleFieldValue,
    CategoryField,
    EntryPhoto,
    Inventory,
    InventoryEntry,
)

homebox = import_module("inventory.import.homebox")
PDF = b"%PDF-1.4\n%%EOF"


def picture(image_format="PNG", color="red"):
    file = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(file, image_format)
    return file.getvalue()


class Answer:
    """As much of a response of requests as the import reads."""

    def __init__(self, content=b"", status=200, content_type="application/json", **headers):
        self.content = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.status_code = status
        self.headers = {"Content-Type": content_type, **headers}

    def iter_content(self, chunk_size):
        yield b""
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start:start + chunk_size]

    def close(self):
        pass


class HomeboxServer:
    """A HomeBox with items on the top level. Its answers can be replaced by path in ``answers``."""

    def __init__(self):
        self.tree = []
        self.details = {}
        self.files = {}
        self.answers = {}
        self.requests = []

    def item(self, item_id, name=None, attachments=(), **details):
        self.tree.append({"id": item_id, "name": name or item_id, "type": "item", "children": []})
        self.details[item_id] = {"attachments": [
            {key: value for key, value in attachment.items() if key not in ("content", "content_type")}
            for attachment in attachments
        ], "fields": [], **details}
        for attachment in attachments:
            self.files[item_id, str(attachment["id"])] = Answer(
                attachment.get("content", PDF), content_type=attachment.get("content_type", "application/pdf"),
            )

    def get(self, url, **options):
        path = urlsplit(url).path.removeprefix("/api/v1/entities").strip("/")
        self.requests.append(path)
        answer = self.answers.get(path)
        if answer is None:
            parts = [unquote(part) for part in path.split("/")]
            if path == "tree":
                answer = Answer(self.tree)
            elif not path:
                answer = Answer({"items": [{"id": node["id"], "name": node["name"]} for node in self.tree],
                                 "total": len(self.tree)})
            elif len(parts) == 1:
                answer = Answer(self.details[parts[0]])
            else:
                answer = self.files[parts[0], parts[2]]
        if isinstance(answer, Exception):
            raise answer
        return answer


class HomeboxImportTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        cls.inventory = Inventory.objects.create(name="Home")
        cls.inventory.users.add(cls.user)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = Path(folder.name)
        settings = override_settings(MEDIA_ROOT=folder.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.homebox = HomeboxServer()
        for target, replacement in (
            ("socket.getaddrinfo", lambda *args, **options: [(2, 1, 6, "", ("93.184.216.34", 443))]),
            ("requests.Session.get", lambda session, url, **options: self.homebox.get(url, **options)),
        ):
            patcher = patch(f"inventory.import.homebox.{target}", replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def post(self, **data):
        data = {"source": "homebox", "credentials": {"base_url": "https://homebox.example", "token": "x"}, **data}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"/api/inventories/{self.inventory.pk}/import/", data, format="json")

    def run_import(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def assert_refused(self, response=None):
        response = response or self.post()
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["code"], "validation_error")
        self.assertFalse(self.inventory.entries.exists())
        return response

    def entry(self, name):
        return InventoryEntry.objects.get(inventory=self.inventory, name=name)

    def stored_files(self):
        return [path for path in self.media.rglob("*") if path.is_file()]


class RequestTests(HomeboxImportTestCase):
    def test_the_result_counts_what_was_created(self):
        self.homebox.item("a", "Drill", tags=[{"name": "Loud"}])
        self.homebox.item("b", "Saw", tags=[{"name": "Loud"}])

        self.assertEqual(self.run_import(), {"created": 2, "area": 0, "box": 0, "article": 2, "tags": 1})
        self.assertEqual(self.inventory.entries.count(), 2)

    def test_an_unknown_source_is_refused(self):
        for source in ("excel", "", None, 5):
            with self.subTest(source=source):
                self.assertIn("source", self.assert_refused(self.post(source=source)).data["fields"])
        self.assertEqual(self.homebox.requests, [])

    def test_wrong_credentials_are_refused_before_any_request(self):
        address = "https://homebox.example"
        for credentials in (
            [], "token", {}, {"base_url": address}, {"base_url": address, "token": " "}, {"base_url": address, "token": 5},
            {"base_url": 5, "token": "x"}, {"base_url": "", "token": "x"}, {"base_url": "homebox.example", "token": "x"},
            {"base_url": "ftp://homebox.example", "token": "x"}, {"base_url": "https://", "token": "x"},
            {"base_url": "https://user:secret@homebox.example", "token": "x"},
            {"base_url": f"{address}?a=b", "token": "x"}, {"base_url": f"{address}#a", "token": "x"},
        ):
            with self.subTest(credentials=credentials):
                self.assert_refused(self.post(credentials=credentials))
        self.assertEqual(self.homebox.requests, [])

    def test_the_address_may_end_in_api_or_a_slash(self):
        for address in ("https://homebox.example", "https://homebox.example/", "https://homebox.example/api"):
            with self.subTest(address=address):
                self.assertEqual(homebox._api_url(address), "https://homebox.example/api")

    def test_only_administrators_of_the_inventory_import(self):
        self.homebox.item("a", "Drill")
        Membership.objects.filter(customuser=self.user).update(role=InventoryRole.EDITOR)

        self.assertEqual(self.post().status_code, 403)

        Membership.objects.filter(customuser=self.user).delete()
        self.assertEqual(self.post().status_code, 404)
        self.assertEqual(self.homebox.requests, [])


class FileTests(HomeboxImportTestCase):
    def test_the_primary_photo_becomes_the_image(self):
        self.homebox.item("a", "Drill", [
            {"id": "1", "type": "photo", "title": "side.png", "content": picture(color="blue"), "content_type": "image/png"},
            {"id": "2", "type": "photo", "title": "front.jpg", "content": picture("JPEG"), "content_type": "image/jpeg",
             "primary": True},
        ])

        self.run_import()

        drill = self.entry("Drill")
        with Image.open(drill.image) as image:
            self.assertGreater(image.convert("RGB").getpixel((4, 4))[0], 200)
        self.assertTrue(drill.image_is_clean)
        self.assertEqual(drill.photos.count(), 1)
        self.assertFalse(drill.attachments.exists())

    def test_the_other_photos_keep_their_order_and_stay_private(self):
        self.homebox.item("a", "Drill", [
            {"id": number, "type": "photo", "title": f"{number}.png", "content": picture(), "content_type": "image/png"}
            for number in (1, 2, 3)
        ])

        self.run_import()

        self.assertFalse(self.entry("Drill").image)
        photos = EntryPhoto.objects.filter(entry=self.entry("Drill"))
        self.assertEqual([photo.position for photo in photos], [0, 1, 2])
        self.assertFalse(any(photo.is_public for photo in photos))

    def test_documents_become_attachments_with_name_and_kind(self):
        self.homebox.item("a", "Drill", [
            {"id": "1", "type": "manual", "title": "Drill manual.pdf"},
            {"id": "2", "type": "receipt", "title": "receipt.pdf"},
            {"id": "3", "type": "something new", "title": "notes.txt", "content": b"Hello", "content_type": "text/plain"},
            {"id": "4", "type": "attachment"},
        ])

        self.run_import()

        attachments = self.entry("Drill").attachments.order_by("id")
        self.assertEqual(
            [(attachment.name, attachment.kind) for attachment in attachments],
            [("Drill_manual.pdf", "manual"), ("receipt.pdf", "receipt"), ("notes.txt", "other"),
             ("attachment-4.pdf", "other")],
        )
        self.assertEqual(attachments[0].file.read(), PDF)

    def test_a_scan_that_is_no_photo_becomes_an_attachment_without_a_name(self):
        self.homebox.item("a", "Drill", [
            {"id": "1", "type": "receipt", "title": "scan.png", "content": picture(), "content_type": "image/png"},
        ])

        self.run_import()

        attachment = self.entry("Drill").attachments.get()
        self.assertEqual((attachment.name, attachment.kind), ("", "receipt"))
        self.assertTrue(attachment.is_image)

    def test_a_link_is_stored_and_never_opened(self):
        self.homebox.item("a", "Drill", [
            {"id": "1", "mimeType": "link/url", "path": "https://shop.example/drill", "title": "Shop", "type": "manual"},
            {"id": "2", "mimeType": "link/url", "path": "https://shop.example/bits"},
        ])

        self.run_import()

        self.assertEqual(
            [(attachment.link, attachment.name, attachment.kind)
             for attachment in self.entry("Drill").attachments.order_by("id")],
            [("https://shop.example/drill", "Shop", "manual"),
             ("https://shop.example/bits", "https://shop.example/bits", "other")],
        )
        self.assertEqual(self.homebox.requests, ["tree", "", "a"])

    def test_links_that_are_no_web_address_are_left_out(self):
        self.homebox.item("a", "Drill", [
            {"id": number, "mimeType": "link/url", "path": path, "title": "Link"}
            for number, path in enumerate(("javascript:alert(1)", "file:///etc/passwd", "", None), start=1)
        ])

        self.run_import()

        self.assertFalse(self.entry("Drill").attachments.exists())

    def test_files_that_cant_be_stored_are_left_out_and_the_entry_comes(self):
        self.homebox.item("a", "Drill", [
            {"id": "1", "type": "attachment", "title": "setup.exe", "content": b"MZ", "content_type": "application/octet-stream"},
            {"id": "2", "type": "attachment", "title": "fake.pdf", "content": b"<html>", "content_type": "application/pdf"},
            {"id": "3", "type": "photo", "title": "fake.png", "content": b"no image", "content_type": "image/png",
             "primary": True},
            {"id": "", "type": "attachment", "title": "no id.pdf"},
        ])

        self.run_import()

        drill = self.entry("Drill")
        self.assertFalse(drill.image)
        self.assertFalse(drill.photos.exists())
        # Only pictures are looked into, as for uploads.
        self.assertEqual([attachment.name for attachment in drill.attachments.all()], ["fake.pdf"])

    def test_a_file_that_cant_be_loaded_stops_the_import(self):
        self.homebox.item("a", "Drill", [{"id": "1", "title": "manual.pdf"}])
        for answer in (
            Answer(status=500), Answer(status=404), Answer(PDF, content_type="text/html"), requests.Timeout(),
            requests.ConnectionError(),
        ):
            with self.subTest(answer=answer):
                self.homebox.files["a", "1"] = answer
                self.assert_refused()

    def test_files_of_a_stopped_import_stay_on_the_disk(self):
        # Looks wrong: the entries are rolled back, but nothing deletes the files that were stored for them.
        self.homebox.item("a", "Drill", [{"id": "1", "type": "manual", "title": "manual.pdf"}])
        self.homebox.item("b", "Saw")
        self.homebox.answers["b"] = Answer(status=500)

        self.assert_refused()

        self.assertFalse(ArticleAttachment.objects.exists())
        self.assertEqual([path.read_bytes() for path in self.stored_files()], [PDF])


class CustomFieldTests(HomeboxImportTestCase):
    def values(self, name):
        return {
            value.field.label: (value.field.key, value.field.field_type, value.value)
            for value in ArticleFieldValue.objects.filter(entry=self.entry(name)).select_related("field")
        }

    def test_every_type(self):
        self.homebox.item("a", "Drill", fields=[
            {"name": "Colour", "type": "text", "textValue": "red"},
            {"name": "Weight", "type": "number", "numberValue": 0},
            {"name": "Lent", "type": "boolean", "booleanValue": False},
            {"name": "Checked", "type": "time", "timeValue": "2025-04-03T10:00:00Z"},
            {"name": "Odd", "type": "something new", "textValue": "x"},
        ])

        self.run_import()

        self.assertEqual(self.values("Drill"), {
            "Colour": ("colour", "text", "red"),
            "Weight": ("weight", "number", 0),
            "Lent": ("lent", "boolean", False),
            "Checked": ("checked", "date", "2025-04-03"),
            "Odd": ("odd", "text", "x"),
        })

    def test_fields_without_a_name_or_a_value(self):
        self.homebox.item("a", "Drill", fields=[
            {"name": " ", "type": "text", "textValue": "x"}, {"type": "text", "textValue": "x"},
            {"name": "Empty", "type": "number"}, {"name": "No date", "type": "time"},
        ])

        self.run_import()

        self.assertEqual(self.values("Drill"), {})
        # The fields themselves are there for the entries that have a value.
        self.assertEqual(
            CategoryField.objects.filter(inventory=self.inventory, category=None, key__in=("empty", "no-date")).count(), 2,
        )

    def test_entries_share_a_field_with_the_same_name(self):
        for item_id in ("a", "b"):
            self.homebox.item(item_id, fields=[{"name": "Colour", "type": "text", "textValue": item_id}])

        self.run_import()

        self.assertEqual(CategoryField.objects.filter(inventory=self.inventory, label="Colour").count(), 1)
        self.assertEqual(self.values("b")["Colour"][2], "b")

    def test_the_same_name_with_another_type_gets_a_field_of_its_own(self):
        for item_id, field in (
            ("a", {"type": "text", "textValue": "heavy"}), ("b", {"type": "number", "numberValue": 3}),
            ("c", {"type": "number", "numberValue": 4}),
        ):
            self.homebox.item(item_id, fields=[{"name": "Weight", **field}])

        self.run_import()

        self.assertEqual(self.values("a"), {"Weight": ("weight", "text", "heavy")})
        self.assertEqual(self.values("b"), {"Weight (number)": ("weight-number", "number", 3)})
        self.assertEqual(self.values("c"), {"Weight (number)": ("weight-number", "number", 4)})

    def test_a_key_that_is_taken_gets_a_number(self):
        CategoryField.objects.create(inventory=self.inventory, label="Taken", key="weight-number", field_type="text")
        self.homebox.item("a", fields=[{"name": "Weight", "type": "text", "textValue": "heavy"}])
        self.homebox.item("b", fields=[{"name": "Weight", "type": "number", "numberValue": 3}])

        self.run_import()

        self.assertEqual(self.values("b"), {"Weight (number)": ("weight-number-1", "number", 3)})


class LimitTests(HomeboxImportTestCase):
    def limit(self, **values):
        for name, value in values.items():
            patcher = patch.object(homebox, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def attachments(self, count):
        return [{"id": str(number), "title": f"{number}.pdf"} for number in range(1, count + 1)]

    def test_items(self):
        self.limit(MAX_IMPORT_ITEMS=2)
        for item_id in ("a", "b"):
            self.homebox.item(item_id)
        self.assertEqual(self.run_import()["created"], 2)

        self.inventory.entries.all().delete()
        self.homebox.item("c")
        self.assert_refused()

    def test_items_that_only_the_list_has(self):
        self.limit(MAX_IMPORT_ITEMS=2)
        self.homebox.answers[""] = Answer({"items": [], "total": 3})
        self.assert_refused()
        self.homebox.answers[""] = Answer({"items": [{"id": n, "name": "x"} for n in (1, 2, 3)]})
        self.assert_refused()

    def test_depth(self):
        self.limit(MAX_TREE_DEPTH=2)
        node = {"id": "c", "name": "c", "children": []}
        for item_id in ("b", "a"):
            node = {"id": item_id, "name": item_id, "children": [node]}
        self.homebox.tree = [node]
        self.assert_refused()

    def test_attachments_of_one_item(self):
        self.limit(MAX_ATTACHMENTS_PER_ITEM=2)
        self.homebox.item("a", attachments=self.attachments(3))
        self.assert_refused()

    def test_attachments_of_all_items(self):
        self.limit(MAX_TOTAL_ATTACHMENTS=3)
        self.homebox.item("a", attachments=self.attachments(2))
        self.homebox.item("b", attachments=self.attachments(2))
        self.assert_refused()

    def test_size_of_all_attachments(self):
        self.limit(MAX_TOTAL_ATTACHMENT_BYTES=len(PDF) * 2)
        self.homebox.item("a", attachments=self.attachments(2))
        self.assertEqual(self.run_import()["created"], 1)

        self.inventory.entries.all().delete()
        self.homebox.item("b", attachments=self.attachments(1))
        self.assert_refused()

    def test_size_of_all_answers(self):
        self.homebox.item("a")
        self.limit(MAX_IMPORT_RESPONSE_SIZE=len(json.dumps(self.homebox.tree)) + 5)
        self.assert_refused()

    def test_time_for_the_whole_import(self):
        self.homebox.item("a")
        self.limit(MAX_IMPORT_DURATION=-1)
        self.assert_refused()
        self.assertEqual(self.homebox.requests, [])

    def test_time_for_one_answer(self):
        self.homebox.item("a")
        self.limit(MAX_REQUEST_DURATION=-1)
        self.assert_refused()

    def test_the_next_import_starts_with_fresh_limits(self):
        self.homebox.item("a")
        with patch.object(homebox, "MAX_IMPORT_DURATION", -1):
            self.assert_refused()

        self.assertEqual(self.run_import()["created"], 1)


class BrokenAnswerTests(HomeboxImportTestCase):
    def setUp(self):
        super().setUp()
        self.homebox.item("a", "Drill")

    def assert_each_refused(self, path, contents):
        for content in contents:
            with self.subTest(content=content):
                self.homebox.answers[path] = content if isinstance(content, Exception | Answer) else Answer(content)
                self.assert_refused()

    def test_tree(self):
        self.assert_each_refused("tree", [
            b"no json", b"[NaN]", b"\xff\xfe", {"unknown": []}, 5, ["Drill"], [{"id": "a"}], [{"id": "a", "name": " "}],
            [{"name": "Drill"}], [{"id": True, "name": "Drill"}], [{"id": " ", "name": "Drill"}],
            [{"id": "a", "name": "Drill", "children": {}}], [{"id": "a", "name": "Drill", "children": [5]}],
        ])

    def test_the_tree_may_be_wrapped(self):
        for key in ("items", "entities", "children"):
            with self.subTest(key=key):
                self.inventory.entries.all().delete()
                self.homebox.answers["tree"] = Answer({key: self.homebox.tree})
                self.assertEqual(self.run_import()["created"], 1)

    def test_item_list(self):
        item = {"id": "a", "name": "Drill"}
        self.assert_each_refused("", [
            b"no json", [], {}, {"items": {}}, {"items": ["Drill"]}, {"items": [{"name": "Drill"}]}, {"items": [{"id": "a"}]},
            {"items": [{**item, "id": False}]}, {"items": [{**item, "parent": "Garage"}]},
            {"items": [{**item, "parent": {"id": True}}]}, {"items": [item], "total": "1"}, {"items": [item], "total": -1},
            {"items": [item], "total": 0}, {"items": [item] * 101},
        ])

    def test_an_item_list_that_never_ends(self):
        with patch.object(homebox, "MAX_IMPORT_ITEMS", 100):
            self.homebox.answers[""] = Answer({"items": [{"id": "a", "name": "Drill"}], "total": 100})
            self.assert_refused()
        self.assertLess(len(self.homebox.requests), 5)

    def test_details(self):
        self.assert_each_refused("a", [
            b"no json", b'{"attachments": [], "quantity": NaN}', [], {"attachments": {}}, {"attachments": ["x"]}, {"attachments": [{"title": "no id"}]},
            {"attachments": [{"id": True}]}, {"fields": "x"}, {"fields": [5]}, {"tags": {}}, {"tags": ["Loud"]},
            {"fields": [{}] * (homebox.MAX_ENTITY_METADATA + 1)},
        ])

    def test_answers_that_are_no_success(self):
        item = {"id": "a", "name": "Drill"}
        for path, content in (("tree", [item]), ("", {"items": [item]}), ("a", {"attachments": []})):
            with self.subTest(path=path):
                self.homebox.answers = {}
                self.assert_each_refused(path, [
                    *(Answer(content, status=status) for status in (302, 401, 404, 500)), requests.Timeout(),
                    requests.ConnectionError(),
                ])

    def test_headers(self):
        self.assert_each_refused("tree", [
            Answer([], content_type="text/html"),
            Answer([], **{"Content-Length": "many"}),
            Answer([], **{"Content-Length": "-1"}),
            Answer([], **{"Content-Length": str(homebox.MAX_RESPONSE_SIZE + 1)}),
        ])

    def test_other_kinds_of_json_are_fine(self):
        self.homebox.answers["tree"] = Answer(self.homebox.tree, content_type="application/hal+json; charset=utf-8")

        self.assertEqual(self.run_import()["created"], 1)

    def test_an_older_type_of_the_entity(self):
        """Other versions name the type in an object instead of "location" or "item"."""
        for entity, expected in (
            ({"type": "Location"}, "area"), ({"type": "item"}, "article"), ({"entityType": {"isLocation": True}}, "area"),
            ({"entity_type": {"is_location": True}}, "area"), ({"entityType": {"name": "Areas"}}, "area"),
            ({"entityType": "Locations"}, "area"), ({"entityType": {"name": "Tool"}}, "article"), ({}, "article"),
        ):
            with self.subTest(entity=entity):
                self.assertEqual(homebox._entity_type(entity), expected)

    def test_a_quantity_that_is_no_number_counts_as_one(self):
        for value, expected in (("many", 1), (None, 1), ("2.9", 2), (0, 1), (-3, 1), ("1e400", 1)):
            with self.subTest(value=value):
                self.inventory.entries.all().delete()
                self.homebox.details["a"]["quantity"] = value
                self.run_import()
                self.assertEqual(self.entry("Drill").quantity, expected)
