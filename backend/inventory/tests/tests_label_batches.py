"""Label codes that are printed before they belong to an entry (inventory/label_batches.py)."""

import io
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.contrib import admin
from django.contrib.admin.utils import get_deleted_objects
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, InventoryRole, UserAPIKey
from account_auth.roles import add_member
from modules.loans.tests.simultaneous import run_simultaneously
from modules.publicpage.models import PublicPage
from test_support import CREDENTIAL

from ..bulk_inventory import move_to_inventory
from ..label_batches import (
    MAX_BATCH,
    MAX_UNASSIGNED,
    assign_label,
    create_batch,
    find_unassigned,
    free_labels,
    unassign_label,
)
from ..label_codes import check_character, get_or_create_label, is_valid_label_code
from ..models import (
    Barcode,
    EntryHistory,
    EntryTemplate,
    Inventory,
    InventoryEntry,
    Label,
    LabelBatch,
    Tag,
)
from ..sheets import sheet_pdf
from .tests_entry_photos import photo_file

FREE = "G65JJKSJ"
TAKEN = "7GQ2MX43"
# Valid, but on no label.
UNKNOWN = "K3V9TPWJ"
INVALID = "G65JJKSK"


class LabelBatchTestCase(TestCase):
    def setUp(self):
        # Many requests come close to the rate limit.
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = CustomUser.objects.create_user(username="anna", name="Anna", password=CREDENTIAL)
        self.stranger = CustomUser.objects.create_user(username="stranger", password=CREDENTIAL)
        self.home, self.office = (Inventory.objects.create(name=name) for name in ("Home", "Office"))
        self.foreign = Inventory.objects.create(name="Foreign")
        for inventory, user in ((self.home, self.user), (self.office, self.user), (self.foreign, self.stranger)):
            add_member(inventory, user, InventoryRole.ADMIN)
        self.kitchen = self.entry("Kitchen", self.home)
        self.desk = self.entry("Desk", self.office)
        self.vault = self.entry("Vault", self.foreign)
        self.batch = LabelBatch.objects.create(inventory=self.home, created_by=self.user, count=2)
        self.label = Label.objects.create(batch=self.batch, code=FREE)
        self.client = self.client_of(self.user)

    @staticmethod
    def client_of(user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    @staticmethod
    def entry(name, inventory, type="area", **values):
        return InventoryEntry.objects.create(name=name, inventory=inventory, type=type, **values)

    def send(self, method, url, data=None, client=None, format="json"):
        return getattr(client or self.client, method)(f"/api/{url}", data, format=format)

    def create(self, client=None, **data):
        return self.send("post", "codes/batches/", {"inventory": str(self.home.pk), "count": 3, **data}, client)

    def assign(self, code=FREE, entry=None, client=None):
        entry = entry or self.kitchen
        return self.send("post", f"codes/labels/{code}/assign/", {"entry": str(entry.pk)}, client)

    def unassign(self, code=FREE, client=None, **data):
        return self.send("post", f"codes/labels/{code}/unassign/", data, client)

    def lookup(self, client=None, **data):
        return self.send("post", "codes/lookup/", data, client)

    def new_entry(self, client=None, format="json", **data):
        data = {"inventory": str(self.home.pk), "name": "Drill", "type": "article", "label_code_input": FREE, **data}
        return self.send("post", "entries/", data, client, format)

    def assert_error(self, response, status, error, /, **params):
        body = response.json()
        self.assertEqual((response.status_code, body.get("code")), (status, error), body)
        if params:
            self.assertEqual(body["params"], params)
        return body

    def assert_free(self, code=FREE):
        label = Label.objects.get(code=code)
        self.assertEqual((label.entry, label.assigned_at), (None, None))

    def changes(self, entry):
        rows = self.send("get", f"entries/{entry.pk}/history/").json()["results"]
        return [(row["kind"], row["changes"]) for row in rows]


class BatchTests(LabelBatchTestCase):
    def test_a_batch_has_valid_codes_that_belong_to_nothing(self):
        response = self.create(count=5, note=" Blue box ")
        self.assertEqual(response.status_code, 201, response.content)
        batch = LabelBatch.objects.get(pk=response.json()["uuid"])
        self.assertEqual({key: value for key, value in response.json().items() if key != "created_at"}, {
            "uuid": str(batch.pk), "inventory": str(self.home.pk), "created_by": "Anna", "count": 5, "assigned": 0,
            "unassigned": 5, "note": "Blue box",
        })
        labels = list(batch.labels.all())
        self.assertEqual(len({label.code for label in labels}), 5)
        self.assertTrue(all(is_valid_label_code(label.code) for label in labels))
        self.assertEqual({(label.entry, label.assigned_at) for label in labels}, {(None, None)})

    def test_the_list_counts_and_has_the_newest_first(self):
        new = self.create().json()
        self.assign()
        LabelBatch.objects.create(inventory=self.office, count=1)
        LabelBatch.objects.create(inventory=self.foreign, count=1)
        listed = self.send("get", f"codes/batches/?inventory={self.home.pk}").json()
        self.assertEqual(
            [(batch["uuid"], batch["assigned"], batch["unassigned"]) for batch in listed],
            [(new["uuid"], 0, 3), (str(self.batch.pk), 1, 0)],
        )
        everything = self.send("get", "codes/batches/").json()
        self.assertEqual({batch["inventory"] for batch in everything}, {str(self.home.pk), str(self.office.pk)})
        self.assertIsNone(everything[0]["created_by"])
        self.assertEqual(self.send("get", f"codes/batches/?inventory={self.foreign.pk}").json(), [])
        self.assertEqual(self.send("get", "codes/batches/?inventory=nonsense").status_code, 400)

    def test_the_list_takes_the_same_queries_for_many_batches(self):
        with CaptureQueriesContext(connection) as few:
            self.send("get", "codes/batches/")
        for _ in range(3):
            create_batch(self.home, 2, self.user)
        with self.assertNumQueries(len(few)):
            self.send("get", "codes/batches/")

    def test_a_wrong_count_note_or_inventory_creates_nothing(self):
        for name, values in (
            ("count", (0, -1, MAX_BATCH + 1, 1.5, "abc", "", True, None, [], {}, "9" * 2000)),
            ("note", ("x" * 201, [], None)),
            ("inventory", ("nonsense", 7, None, [], str(uuid.uuid4()), str(self.foreign.pk))),
        ):
            for value in values:
                with self.subTest(name=name, value=str(value)[:40]):
                    body = self.assert_error(self.create(**{name: value}), 400, "validation_error")
                    self.assertEqual(list(body["fields"]), [name])
        for data in ({"count": 1}, {"inventory": str(self.home.pk)}, [], "x"):
            with self.subTest(data=data):
                self.assertEqual(self.send("post", "codes/batches/", data).status_code, 400)
        self.assertEqual((LabelBatch.objects.count(), Label.objects.count()), (1, 1))

    def test_the_highest_count(self):
        self.assertEqual(self.create(count=MAX_BATCH).json()["unassigned"], MAX_BATCH)

    def test_an_inventory_has_a_limit_of_free_codes(self):
        with patch("inventory.label_batches.MAX_UNASSIGNED", 4):
            self.assertEqual(self.create(count=3).status_code, 201)
            self.assert_error(self.create(count=1), 400, "too_many_labels", max=4, unassigned=4)
            self.assertEqual(LabelBatch.objects.count(), 2)
            # Others don't count, and neither do codes that belong to something.
            self.assertEqual(self.create(count=4, inventory=str(self.office.pk)).status_code, 201)
            self.assign()
            self.assertEqual(self.create(count=1).status_code, 201)
        self.assertEqual(MAX_UNASSIGNED, 2000)

    def test_taken_codes_are_replaced_by_new_ones(self):
        Label.objects.create(entry=self.kitchen, code=TAKEN)
        codes = iter([FREE, UNKNOWN, TAKEN, UNKNOWN, UNKNOWN, UNKNOWN, "ABCDEFG" + check_character("ABCDEFG")])
        with patch("inventory.label_batches.generate_label_code", side_effect=lambda: next(codes)):
            batch = create_batch(self.home, 2)
        self.assertEqual(set(batch.labels.values_list("code", flat=True)), {UNKNOWN, "ABCDEFG" + check_character("ABCDEFG")})

    def test_without_a_free_code_there_is_no_batch(self):
        with patch("inventory.label_batches.generate_label_code", return_value=FREE), self.assertRaises(RuntimeError):
            create_batch(self.home, 1)
        self.assertEqual(LabelBatch.objects.count(), 1)

    def test_the_first_print_of_an_entry_skips_a_free_code(self):
        with patch("inventory.label_codes.generate_label_code", side_effect=[FREE, TAKEN]):
            self.assertEqual(get_or_create_label(self.kitchen).code, TAKEN)
        self.assert_free()

    def test_voiding_deletes_the_free_codes_and_keeps_the_others(self):
        Label.objects.create(batch=self.batch, code=TAKEN)
        self.assign(TAKEN)
        self.assertEqual(self.send("delete", f"codes/batches/{self.batch.pk}/").status_code, 204)
        self.assertFalse(LabelBatch.objects.exists())
        label = Label.objects.get()
        self.assertEqual((label.code, label.entry, label.batch), (TAKEN, self.kitchen, None))
        self.assertEqual(self.lookup(label_code=TAKEN).status_code, 200)
        self.assert_error(self.lookup(label_code=FREE), 404, "code_not_found")
        self.assert_error(self.unassign(TAKEN), 409, "label_not_from_batch")

    def test_a_batch_of_others_is_like_one_that_does_not_exist(self):
        stranger = self.client_of(self.stranger)
        answers = [
            self.send("delete", f"codes/batches/{pk}/", client=stranger) for pk in (self.batch.pk, uuid.uuid4())
        ]
        self.assertEqual([answer.status_code for answer in answers], [404, 404])
        self.assertEqual(answers[0].json(), answers[1].json())
        self.assertEqual(
            self.create(stranger).json()["fields"]["inventory"][0]["code"],
            self.create(stranger, inventory=str(uuid.uuid4())).json()["fields"]["inventory"][0]["code"],
        )
        self.assert_free()

    def test_free_labels_come_in_parts(self):
        batch = create_batch(self.home, 5)
        labels = list(batch.labels.order_by("pk"))
        self.assertEqual(free_labels(batch), (labels, None))
        first, after = free_labels(batch, limit=2)
        self.assertEqual((first, after), (labels[:2], labels[1].pk))
        # Neither one that is behind already nor one that is still to come moves the others.
        assign_label(labels[0], self.kitchen)
        assign_label(labels[2], self.entry("Garage", self.home))
        self.assertEqual(free_labels(batch, after, 2), (labels[3:], None))
        self.assertEqual(free_labels(batch, labels[4].pk, 2), ([], None))


class PrintTests(LabelBatchTestCase):
    def setUp(self):
        super().setUp()
        self.printed = create_batch(self.home, 5)
        self.labels = list(self.printed.labels.order_by("pk"))

    def file(self, status=200, client=None, batch=None, **data):
        response = self.send("post", f"codes/batches/{(batch or self.printed).pk}/sheet/", data, client)
        self.assertEqual(response.status_code, status, None if status == 200 else response.json())
        return response

    @staticmethod
    def names(response):
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            return archive.namelist()

    def test_a_sheet_has_all_free_codes(self):
        assign_label(self.labels[0], self.kitchen)
        with patch("inventory.label_batch_views.sheet_pdf", wraps=sheet_pdf) as drawn:
            response = self.file(paper="sheet", sheet={"format": "herma-4346"})
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        self.assertNotIn("X-Next-After", response)
        contents = drawn.call_args.args[0]
        self.assertEqual([content.identifier.replace("-", "") for content in contents], [x.code for x in self.labels[1:]])
        # It creates and assigns nothing.
        self.assertEqual(self.printed.labels.filter(entry=None).count(), 4)

    def test_the_code_is_written_as_the_inventory_does_unless_asked_otherwise(self):
        self.home.label_code_grouping = "2-2-2-2"
        self.home.save()
        for asked, groups in (({}, 4), ({"grouping": "4-4"}, 2)):
            with patch("inventory.label_batch_views.sheet_pdf", wraps=sheet_pdf) as drawn:
                self.file(paper="sheet", sheet={"format": "paper-a4-8"}, **asked)
            self.assertEqual(len(drawn.call_args.args[0][0].identifier.split("-")), groups)

    def test_tape_comes_in_parts(self):
        with patch("inventory.label_batch_views.MAX_LABELS", 2):
            first = self.file(paper="tape")
            self.assertEqual(int(first["X-Next-After"]), self.labels[1].pk)
            second = self.file(paper="tape", after=int(first["X-Next-After"]))
            third = self.file(paper="tape", after=int(second["X-Next-After"]))
        self.assertEqual([len(self.names(part)) for part in (first, second)], [2, 2])
        self.assertEqual(third["Content-Type"], "image/png")
        self.assertNotIn("X-Next-After", third)

    def test_refused(self):
        sheet = {"format": "herma-4346"}
        for data in (
            {}, {"paper": "stone"}, {"paper": "sheet"}, {"paper": "sheet", "sheet": {"format": "?"}},
            {"paper": "tape", "media": "?"}, {"paper": "sheet", "sheet": sheet, "grouping": "?"},
            {"paper": "tape", "after": -1}, {"paper": "tape", "after": "x"}, {"paper": "tape", "after": self.labels[-1].pk},
        ):
            with self.subTest(data):
                self.file(400, **data)
        self.assertEqual(self.send("post", f"codes/batches/{self.printed.pk}/sheet/", [1]).status_code, 400)

    def test_codes_of_others_are_not_printed(self):
        self.file(404, client=self.client_of(self.stranger), paper="tape")


class DeletingTests(LabelBatchTestCase):
    def setUp(self):
        super().setUp()
        self.label_of(self.kitchen, TAKEN)
        self.moved = self.entry("Garage", self.home)
        self.label_of(self.moved, UNKNOWN)

    def label_of(self, entry, code):
        label = Label.objects.create(batch=self.batch, code=code)
        assign_label(label, entry)
        return label

    def move(self):
        with transaction.atomic():
            move_to_inventory({self.moved.pk: self.moved}, self.office, None)

    def test_a_deleted_inventory_takes_all_codes_except_those_of_moved_entries(self):
        self.move()
        self.assertEqual(self.send("delete", f"inventories/{self.home.pk}/").status_code, 204)
        self.assertEqual(
            list(Label.objects.values_list("code", "entry", "batch")), [(UNKNOWN, self.moved.pk, None)],
        )
        self.assertFalse(LabelBatch.objects.exists())
        self.assertEqual(self.lookup(label_code=UNKNOWN).json()["matches"][0]["inventory"]["name"], "Office")

    def test_the_same_for_several_inventories_at_once(self):
        self.move()
        other = create_batch(self.foreign, 2)
        Inventory.objects.filter(pk__in=[self.home.pk, self.foreign.pk]).delete()
        self.assertEqual(list(Label.objects.values_list("code", flat=True)), [UNKNOWN])
        self.assertFalse(LabelBatch.objects.filter(pk=other.pk).exists())

    def test_the_inventory_the_entry_moved_to_can_go(self):
        self.move()
        self.assertEqual(self.send("delete", f"inventories/{self.office.pk}/").status_code, 204)
        self.assertEqual(set(self.batch.labels.values_list("code", flat=True)), {FREE, TAKEN})

    def test_a_deleted_entry_takes_its_code_along(self):
        self.assertEqual(self.send("delete", f"entries/{self.kitchen.pk}/").status_code, 204)
        self.assertFalse(Label.objects.filter(code=TAKEN).exists())
        self.assert_error(self.lookup(label_code=TAKEN), 404, "code_not_found")
        listed = self.send("get", "codes/batches/").json()[0]
        self.assertEqual((listed["count"], listed["assigned"], listed["unassigned"]), (2, 1, 1))

    def test_a_deleted_account_leaves_its_batches(self):
        self.user.delete()
        self.batch.refresh_from_db()
        self.assertIsNone(self.batch.created_by)

    def test_a_label_needs_an_entry_or_a_batch(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Label.objects.create(code="ABCDEFG" + check_character("ABCDEFG"))


class LookupTests(LabelBatchTestCase):
    def assert_unassigned(self, response):
        self.assert_error(
            response, 404, "label_unassigned", code=FREE, inventory={"uuid": str(self.home.pk), "name": "Home"},
        )

    def test_a_free_code_has_an_answer_of_its_own_however_it_was_typed(self):
        for value in (FREE, "g65j-jksj", " G6-5J JK SJ "):
            for field in ("label_code", "identifier"):
                with self.subTest(value=value, field=field):
                    self.assert_unassigned(self.lookup(**{field: value}))
        self.assert_unassigned(self.lookup(identifier=FREE, inventory=str(self.office.pk)))

    def test_whatever_else_has_the_code_is_found_first(self):
        named = self.entry("Same identifier", self.office, identifier=FREE)
        self.assertEqual(self.lookup(identifier=FREE).json()["matches"][0]["matched_by"], "identifier")
        named.delete()
        Barcode.objects.create(entry=self.desk, kind="other", value=FREE)
        self.assertEqual(self.lookup(identifier=FREE).json()["matches"][0]["matched_by"], "barcode")
        self.assert_unassigned(self.lookup(label_code=FREE))

    def test_an_address_with_an_inventory_means_an_identifier(self):
        response = self.lookup(identifier=FREE, inventory_identifier=self.home.identifier)
        self.assert_error(response, 404, "code_not_found")

    def test_strangers_get_the_answer_for_an_unknown_code(self):
        stranger = self.client_of(self.stranger)
        for field in ("label_code", "identifier"):
            answers = [self.lookup(stranger, **{field: code}) for code in (FREE, UNKNOWN, INVALID)]
            for answer in answers:
                self.assertEqual((answer.status_code, answer.json()), (404, answers[1].json()))
            self.assertEqual(answers[0].json()["code"], "code_not_found")
        self.assertIsNone(find_unassigned(FREE, Inventory.objects.filter(pk=self.foreign.pk)))

    def test_viewers_see_that_it_is_free(self):
        add_member(self.home, self.stranger, InventoryRole.VIEWER)
        self.assert_unassigned(self.lookup(self.client_of(self.stranger), label_code=FREE))

    def test_public_pages_know_no_free_code(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["publicpage"]
        settings.save()
        PublicPage.objects.create(entry=self.kitchen)
        visitor = APIClient()
        for suffix in ("", "photo/"):
            free, unknown = (visitor.get(f"/api/publicpage/label/{code}/{suffix}") for code in (FREE, UNKNOWN))
            self.assertEqual((free.status_code, free.json()), (404, unknown.json()))
            self.assertEqual(free.json()["code"], "not_found")
        self.assign()
        self.assertEqual(visitor.get(f"/api/publicpage/label/{FREE}/").status_code, 200)

    def test_the_search_finds_a_code_once_it_belongs_to_something(self):
        def found():
            return [entry["name"] for entry in self.send("get", f"search/?inventory=all&q={FREE}").json()]

        self.assertEqual(found(), [])
        self.assign()
        self.assertEqual(found(), ["Kitchen"])

    def test_the_report_only_asks_for_the_codes_of_entries(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["reports"]
        settings.save()

        def missing():
            entries = self.send("get", f"reports/incomplete/?inventory={self.home.pk}").json()
            entries = entries.get("results", entries) if isinstance(entries, dict) else entries
            return [entry["name"] for entry in entries if "label_code" in entry["missing"]]

        self.assertEqual(missing(), ["Kitchen"])
        self.assign()
        self.assertEqual(missing(), [])


class AssignTests(LabelBatchTestCase):
    def test_the_code_belongs_to_the_entry_from_then_on(self):
        response = self.assign("g65j-jksj")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), self.lookup(label_code=FREE).json()["matches"][0])
        self.assertEqual((response.json()["uuid"], response.json()["matched_by"]), (str(self.kitchen.pk), "label_code"))
        self.label.refresh_from_db()
        self.assertEqual((self.label.entry, self.label.batch), (self.kitchen, self.batch))
        self.assertIsNotNone(self.label.assigned_at)
        self.assertEqual(get_or_create_label(self.kitchen).code, FREE)

    def test_a_code_goes_to_one_entry_and_an_entry_has_one_code(self):
        self.assign()
        self.assert_error(self.assign(entry=self.entry("Garage", self.home)), 409, "label_already_used")
        Label.objects.create(batch=self.batch, code=TAKEN)
        self.assert_error(self.assign(TAKEN), 409, "entry_has_label")
        self.assert_free(TAKEN)
        self.assertEqual(Label.objects.get(entry=self.kitchen).code, FREE)

    def test_the_same_again_is_fine_because_an_answer_can_get_lost(self):
        self.assign()
        assigned_at = Label.objects.get().assigned_at
        self.assertEqual(self.assign().json()["uuid"], str(self.kitchen.pk))
        self.assertEqual(Label.objects.get().assigned_at, assigned_at)
        self.assertEqual([kind for kind, _ in self.changes(self.kitchen)].count("entry_updated"), 1)

    def test_a_code_of_a_first_print_is_used_too(self):
        Label.objects.create(entry=self.kitchen, code=TAKEN)
        self.assert_error(self.assign(TAKEN, self.entry("Garage", self.home)), 409, "label_already_used")

    def test_whoever_comes_second_changes_nothing(self):
        # Both have read that the code is free.
        garage, seen = self.entry("Garage", self.home), Label.objects.get(pk=self.label.pk)
        assign_label(self.label, self.kitchen)
        with self.assertRaises(Exception) as caught:
            assign_label(seen, garage)
        self.assertEqual(caught.exception.get_codes(), "label_already_used")
        self.assertEqual(Label.objects.get().entry, self.kitchen)
        self.assertEqual(self.changes(garage), [])

    def test_only_within_the_inventory_of_the_batch(self):
        self.assert_error(self.assign(entry=self.desk), 409, "label_batch_elsewhere")
        self.assert_free()

    def test_unknown_codes_and_those_of_others(self):
        Label.objects.create(entry=self.vault, code=TAKEN)
        Label.objects.create(batch=LabelBatch.objects.create(inventory=self.foreign, count=1), code=UNKNOWN)
        nowhere = "ABCDEFG" + check_character("ABCDEFG")
        answers = [self.assign(code) for code in (nowhere, INVALID, "nonsense", TAKEN, UNKNOWN)]
        stranger = self.client_of(self.stranger)
        answers += [self.assign(client=stranger, entry=entry) for entry in (self.vault, self.kitchen)]
        answers += [self.unassign(code) for code in (nowhere, TAKEN, UNKNOWN)] + [self.unassign(client=stranger)]
        for answer in answers:
            self.assert_error(answer, 404, "code_not_found")
            self.assertEqual(answer.json(), answers[0].json())
        self.assert_free()

    def test_a_code_whose_entry_moved_out_of_reach_is_unknown(self):
        self.assign()
        InventoryEntry.objects.filter(pk=self.kitchen.pk).update(inventory=self.foreign)
        self.assert_error(self.assign(entry=self.entry("Garage", self.home)), 404, "code_not_found")

    def test_entries_of_others_are_like_unknown_ones(self):
        url = f"codes/labels/{FREE}/assign/"
        answers = [self.send("post", url, {"entry": str(pk)}) for pk in (self.vault.pk, uuid.uuid4())]
        for answer in answers:
            self.assert_error(answer, 400, "invalid_parameter", parameter="entry")
        for data in ({}, {"entry": "nonsense"}, {"entry": None}, []):
            with self.subTest(data=data):
                self.assertEqual(self.send("post", url, data).status_code, 400)
        self.assert_free()

    def test_assigning_and_detaching_is_in_the_history(self):
        self.assign()
        self.assertEqual(self.unassign().status_code, 204)
        self.assertEqual(self.changes(self.kitchen), [
            ("entry_updated", [{"field": "label_code", "before": FREE, "after": None}]),
            ("entry_updated", [{"field": "label_code", "before": None, "after": FREE}]),
        ])
        self.assertEqual(set(EntryHistory.objects.values_list("user", flat=True)), {self.user.pk})

    def test_the_first_print_is_not_in_the_history(self):
        get_or_create_label(self.kitchen)
        self.assertEqual(self.changes(self.kitchen), [])

    def test_an_api_key_needs_write(self):
        def key(scope):
            client = APIClient()
            _, secret = UserAPIKey.objects.create_key(name=scope, user=self.user, scope=scope)
            client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
            return client

        read, write = key("read"), key("write")
        self.assertEqual(self.send("get", "codes/batches/", client=read).status_code, 200)
        for send in (
            lambda client: self.create(client), lambda client: self.assign(client=client),
            lambda client: self.unassign(client=client),
            lambda client: self.send("delete", f"codes/batches/{self.batch.pk}/", client=client),
        ):
            self.assert_error(send(read), 403, "api_key_scope_insufficient", scope="read", required="write")
            self.assertLess(send(write).status_code, 300)
        self.assertEqual(EntryHistory.objects.filter(entry_uuid=self.kitchen.pk).first().source_name, "write")


class UnassignTests(LabelBatchTestCase):
    def test_the_code_goes_back_to_its_batch(self):
        self.assign()
        self.assertEqual(self.unassign("g65j-jksj").status_code, 204)
        self.assert_free()
        self.assertEqual(Label.objects.get().batch, self.batch)
        self.assertEqual(self.assign(entry=self.entry("Garage", self.home)).status_code, 200)

    def test_one_that_is_free_stays_free(self):
        self.assertEqual(self.unassign().status_code, 204)
        self.assert_free()

    def test_only_off_the_entry_that_was_meant(self):
        garage = self.entry("Garage", self.home)
        self.assign(entry=garage)
        self.assert_error(self.unassign(entry=str(self.kitchen.pk)), 409, "label_already_used")
        self.assertEqual(Label.objects.get().entry, garage)
        self.assertEqual(self.unassign(entry="x").status_code, 400)
        self.assertEqual(self.unassign(entry=str(garage.pk)).status_code, 204)
        # Once more, because the answer can have got lost.
        self.assertEqual(self.unassign(entry=str(garage.pk)).status_code, 204)
        self.assert_free()

    def test_only_codes_from_a_batch(self):
        get_or_create_label(self.kitchen)
        code = Label.objects.get(entry=self.kitchen).code
        self.assert_error(self.unassign(code), 409, "label_not_from_batch")
        self.assertTrue(Label.objects.filter(entry=self.kitchen).exists())

    def test_not_once_the_entry_is_in_another_inventory(self):
        self.assign()
        with transaction.atomic():
            move_to_inventory({self.kitchen.pk: self.kitchen}, self.office, None)
        self.assert_error(self.unassign(), 409, "label_batch_elsewhere")
        self.assertEqual(Label.objects.get().entry, self.kitchen)
        self.assertFalse(self.send("get", f"entries/{self.kitchen.pk}/").json()["label_from_batch"])

    def test_a_label_that_somebody_else_moved_meanwhile_stays(self):
        self.assign()
        seen = Label.objects.select_related("entry__inventory", "batch").get()
        garage = self.entry("Garage", self.home)
        Label.objects.update(entry=garage)
        unassign_label(seen)
        self.assertEqual(Label.objects.get().entry, garage)


class CreateEntryTests(LabelBatchTestCase):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=self.media))

    def files(self):
        return [path for path in Path(self.media).rglob("*") if path.is_file()]

    def test_entries_of_every_type_start_with_the_code(self):
        shed = self.entry("Shed", self.home)
        for type, parent in (("article", None), ("box", shed), ("shelf", shed), ("area", None)):
            with self.subTest(type=type):
                code = create_batch(self.home, 1).labels.get().code
                response = self.new_entry(type=type, label_code_input=code.lower(), parent=parent and str(parent.pk))
                self.assertEqual(response.status_code, 201, response.content)
                self.assertEqual((response.json()["label_code"], response.json()["label_from_batch"]), (code, True))
                self.assertNotIn("label_code_input", response.json())
                entry = InventoryEntry.objects.get(pk=response.json()["uuid"])
                self.assertEqual(entry.label.code, code)
                self.assertEqual(self.changes(entry), [("entry_created", [])])

    def test_together_with_a_template(self):
        template = EntryTemplate.objects.create(
            inventory=self.home, name="Drills", type="article", entry_name="Cordless drill", description="Blue",
        )
        template.tags.add(Tag.objects.create(inventory=self.home, name="Loud"))
        data = {"inventory": str(self.home.pk), "type": "article", "template": str(template.pk), "label_code_input": FREE}
        created = self.send("post", "entries/", data).json()
        self.assertEqual(
            (created["name"], created["description"], created["label_code"], created["tag_details"][0]["name"]),
            ("Cordless drill", "Blue", FREE, "Loud"),
        )

    def test_a_code_that_cannot_be_used_leaves_nothing(self):
        Label.objects.create(entry=self.kitchen, code=TAKEN)
        entries = InventoryEntry.objects.count()
        for code, inventory, status, error in (
            (TAKEN, self.home, 409, "label_already_used"),
            (UNKNOWN, self.home, 404, "code_not_found"),
            (INVALID, self.home, 404, "code_not_found"),
            (FREE, self.office, 409, "label_batch_elsewhere"),
        ):
            with self.subTest(error=error, code=code):
                response = self.new_entry(
                    format="multipart", label_code_input=code, inventory=str(inventory.pk), image=photo_file(),
                )
                self.assert_error(response, status, error)
                self.assertEqual(InventoryEntry.objects.count(), entries)
                self.assertEqual(self.files(), [])
                self.assertFalse(EntryHistory.objects.exists())
        self.assert_free()

    def test_a_photo_stays_if_the_code_is_free(self):
        response = self.new_entry(format="multipart", image=photo_file())
        self.assertEqual(response.status_code, 201, response.content)
        # The photo and its small version.
        self.assertEqual(len(self.files()), 2)

    def test_strangers_cannot_tell_the_code_from_an_unknown_one(self):
        stranger = self.client_of(self.stranger)
        answers = [
            self.new_entry(stranger, inventory=str(self.foreign.pk), label_code_input=code) for code in (FREE, UNKNOWN)
        ]
        self.assert_error(answers[0], 404, "code_not_found")
        self.assertEqual(answers[0].json(), answers[1].json())

    def test_without_a_code(self):
        for value in ("", None):
            with self.subTest(value=value):
                response = self.new_entry(label_code_input=value)
                self.assertEqual(response.status_code, 201, response.content)
                self.assertEqual((response.json()["label_code"], response.json()["label_from_batch"]), (None, False))
        self.assert_free()

    def test_an_entry_that_exists_refuses_it(self):
        for method, data in (("patch", {}), ("put", {"inventory": str(self.home.pk), "name": "Kitchen", "type": "area"})):
            with self.subTest(method=method):
                response = self.send(method, f"entries/{self.kitchen.pk}/", {**data, "label_code_input": FREE})
                self.assertIn("label_code_input", self.assert_error(response, 400, "validation_error")["fields"])
        self.assert_free()

    def test_entries_say_whether_the_code_can_be_detached(self):
        self.assign()
        get_or_create_label(self.desk)
        listed = {entry["name"]: entry["label_from_batch"] for entry in self.send("get", "entries/").json()}
        self.assertEqual(listed, {"Kitchen": True, "Desk": False})

    def test_the_list_takes_no_query_for_each_batch(self):
        self.assign()
        with CaptureQueriesContext(connection) as one:
            self.send("get", "entries/")
        for number in range(3):
            batch = create_batch(self.home, 1)
            assign_label(batch.labels.get(), self.entry(f"Room {number}", self.home))
        with self.assertNumQueries(len(one)):
            self.send("get", "entries/")


class SimultaneousTests(LabelBatchTestCase):
    @staticmethod
    def outcome(response):
        return response.status_code, response.json().get("code")

    def request(self, code, entry):
        return lambda: self.outcome(self.assign(code, entry, self.client_of(self.user)))

    def test_two_entries_and_one_code(self):
        garage = self.entry("Garage", self.home)
        results, stored = run_simultaneously(
            self.request(FREE, self.kitchen), self.request(FREE, garage),
            afterwards=lambda: (
                Label.objects.get(code=FREE).entry_id,
                list(EntryHistory.objects.values_list("entry_uuid", flat=True)),
            ),
        )
        self.assertCountEqual(results, [(200, None), (409, "label_already_used")])
        winner = [self.kitchen, garage][results.index((200, None))]
        self.assertEqual(stored, (winner.pk, [winner.pk]))

    def test_two_codes_and_one_entry(self):
        Label.objects.create(batch=self.batch, code=TAKEN)
        results, stored = run_simultaneously(
            self.request(FREE, self.kitchen), self.request(TAKEN, self.kitchen),
            afterwards=lambda: list(Label.objects.filter(entry=self.kitchen).values_list("code", flat=True)),
        )
        self.assertCountEqual(results, [(200, None), (409, "entry_has_label")])
        self.assertEqual(stored, [[FREE, TAKEN][results.index((200, None))]])

    def test_voiding_and_assigning(self):
        def void():
            LabelBatch.objects.get(pk=self.batch.pk).delete()

        results, stored = run_simultaneously(
            void, self.request(FREE, self.kitchen),
            afterwards=lambda: list(Label.objects.values_list("code", "entry", "batch")),
        )
        self.assertIsNone(results[0])
        kept = [(FREE, self.kitchen.pk, None)] if results[1] == (200, None) else []
        self.assertIn(results[1], [(200, None), (404, "code_not_found")])
        self.assertEqual(stored, kept)

    def test_two_batches_at_the_limit(self):
        def create():
            return self.outcome(self.create(self.client_of(self.user), count=2))

        with patch("inventory.label_batches.MAX_UNASSIGNED", 4):
            results, stored = run_simultaneously(create, create, afterwards=Label.objects.count)
        self.assertCountEqual(results, [(201, None), (400, "too_many_labels")])
        self.assertEqual(stored, 3)


# The admin is switched off, see openinvento/urls.py.
urlpatterns = [path("admin/", admin.site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class AdminTests(LabelBatchTestCase):
    def setUp(self):
        super().setUp()
        self.superuser = CustomUser.objects.create_superuser(username="root", password=CREDENTIAL)
        self.browser = self.client_class()
        self.browser.force_login(self.superuser)

    def test_labels_without_an_entry_and_batches_are_shown(self):
        self.assertEqual(str(self.label), FREE)
        for page in ("label", f"label/{self.label.pk}/change", "labelbatch", f"labelbatch/{self.batch.pk}/change"):
            with self.subTest(page=page):
                self.assertEqual(self.browser.get(f"/admin/inventory/{page}/").status_code, 200)

    def test_batches_are_read_only(self):
        url = f"/admin/inventory/labelbatch/{self.batch.pk}"
        self.assertEqual(self.browser.get("/admin/inventory/labelbatch/add/").status_code, 403)
        self.assertEqual(self.browser.post(f"{url}/change/", {"note": "New"}).status_code, 403)
        self.assertEqual(self.browser.post(f"{url}/delete/", {"post": "yes"}).status_code, 403)

    def test_an_inventory_with_a_batch_can_be_deleted_there(self):
        request = RequestFactory().post("/")
        request.user = self.superuser
        *_, needed, protected = get_deleted_objects([self.home], request, admin.site)
        self.assertEqual((needed, protected), (set(), []))


class MigrationTests(TransactionTestCase):
    before, after = "0033_entry_history_batch", "0034_label_batches"

    def migrate(self, name):
        target = [("inventory", name)]
        MigrationExecutor(connection).migrate(target)
        return MigrationExecutor(connection).loader.project_state(target).apps

    def tearDown(self):
        # Free codes have no place in the version before.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_labels_stay_forward_back_and_forward(self):
        apps = self.migrate(self.before)
        inventory = apps.get_model("inventory", "Inventory").objects.create(name="Home", identifier="HOME1")
        entry = apps.get_model("inventory", "InventoryEntry").objects.create(
            inventory=inventory, type="area", name="Kitchen", identifier="KITCHEN",
        )
        old = apps.get_model("inventory", "Label").objects.create(entry=entry, code=TAKEN)

        def stored(apps):
            return list(apps.get_model("inventory", "Label").objects.values_list("pk", "entry", "code", "created_at"))

        expected = [(old.pk, entry.pk, TAKEN, old.created_at)]
        for name in (self.after, self.before, self.after):
            with self.subTest(name=name):
                apps = self.migrate(name)
                self.assertEqual(stored(apps), expected)
        batch = apps.get_model("inventory", "LabelBatch").objects.create(inventory_id=inventory.pk, count=1)
        free = apps.get_model("inventory", "Label").objects.create(batch=batch, code=FREE)
        # Going back needs all free codes voided first.
        with self.assertRaises(IntegrityError):
            self.migrate(self.before)
        free.delete()
        self.assertEqual(stored(self.migrate(self.before)), expected)
