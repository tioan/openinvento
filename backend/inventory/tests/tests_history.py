import csv
import io
import json
import zipfile
from datetime import timedelta
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory import entry_events, history
from inventory.models import (
    ArticleCategory,
    CategoryField,
    EntryHistory,
    Inventory,
    InventoryEntry,
    Piece,
    Tag,
)
from test_support import CREDENTIAL


class HistoryTestCase(TestCase):
    def setUp(self):
        self.anna = self.make_user("anna", "Anna")
        self.ben = self.make_user("ben", "Ben")
        self.stranger = self.make_user("stranger", "Stranger")
        self.inventory = self.make_inventory("Home", self.anna, self.ben)
        self.garage = self.make("Garage", "area")
        self.cellar = self.make("Cellar", "area")
        self.box = self.make("Box", "box", self.garage)
        self.screws = self.make("Screws", "article", self.box, quantity=5)
        self.client = self.client_of(self.anna)

    @staticmethod
    def make_user(username, name):
        return CustomUser.objects.create_user(username=username, name=name, password=CREDENTIAL)

    @staticmethod
    def make_inventory(name, *users):
        inventory = Inventory.objects.create(name=name)
        inventory.users.add(*users)
        return inventory

    @staticmethod
    def client_of(user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def make(self, name, entry_type, parent=None, **values):
        return InventoryEntry.objects.create(
            **{"inventory": self.inventory, "name": name, "type": entry_type, "parent": parent, **values},
        )

    def patch(self, entry, client=None, **data):
        response = (client or self.client).patch(f"/api/entries/{entry.pk}/", data, format="json")
        self.assertEqual(response.status_code, 200, response.data)

    def history(self, entry=None, client=None, **query):
        response = (client or self.client).get(f"/api/entries/{(entry or self.screws).pk}/history/", query)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def inventory_history(self, inventory=None, client=None, **query):
        inventory = inventory or self.inventory
        response = (client or self.client).get(f"/api/inventories/{inventory.pk}/history/", query)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def rows(self, **kwargs):
        return [(row["kind"].removeprefix("entry_"), row["changes"]) for row in self.history(**kwargs)["results"]]

    def configure(self, **settings):
        self.anna.is_superuser = True
        self.anna.save()
        response = self.client.patch("/api/instance-settings/", settings, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()


class RecordingTests(HistoryTestCase):
    def test_each_kind_of_change(self):
        created = self.client.post(
            "/api/entries/", {"inventory": self.inventory.pk, "name": "Nails", "type": "article", "parent": self.box.pk},
            format="json",
        ).json()
        nails = InventoryEntry.objects.get(pk=created["uuid"])
        self.patch(nails, name="Long nails", quantity=9, parent=str(self.cellar.pk))
        self.assertEqual(self.rows(entry=nails), [
            ("updated", [{"field": "name", "before": "Nails", "after": "Long nails"}]),
            ("quantity_changed", [{"field": "quantity", "before": 1, "after": 9}]),
            ("moved", [{"field": "parent", "before": "Box", "after": "Cellar"}]),
            ("created", []),
        ])
        first = self.history(nails)["results"][-1]
        self.assertEqual(
            {key: first[key] for key in ("entry_name", "entry_type", "user", "user_deleted", "source", "source_name")},
            {"entry_name": "Nails", "entry_type": "article", "user": "Anna", "user_deleted": False, "source": "app", "source_name": ""},
        )

    def test_nothing_for_the_same_values_and_for_a_change_that_is_rolled_back(self):
        self.patch(self.screws, quantity=5, name="Screws")
        with self.assertRaises(ZeroDivisionError), transaction.atomic():
            with entry_events.track_entry_changes(self.screws):
                InventoryEntry.objects.filter(pk=self.screws.pk).update(quantity=1)
            raise ZeroDivisionError
        self.assertEqual(self.rows(), [])

    def test_a_failing_history_does_not_stop_the_change(self):
        with patch.object(EntryHistory.objects, "create", side_effect=RuntimeError), self.assertLogs("inventory.entry_events"):
            self.patch(self.screws, quantity=4)
        self.screws.refresh_from_db()
        self.assertEqual((self.screws.quantity, self.rows()), (4, []))

    def test_fields_tags_category_and_photo(self):
        category = ArticleCategory.objects.create(inventory=self.inventory, name="Hardware")
        color = CategoryField.objects.create(inventory=self.inventory, label="Color")
        tag = Tag.objects.create(inventory=self.inventory, name="Metal")
        self.patch(
            self.screws, category=str(category.pk), tags=[str(tag.pk)],
            field_values_input=[{"field": str(color.pk), "value": "Red"}],
        )
        self.patch(self.screws, field_values_input=[{"field": str(color.pk), "value": "Blue"}])
        self.assertEqual(self.rows()[0], (
            "updated", [{"field": "field_value", "label": "Color", "before": "Red", "after": "Blue"}],
        ))
        [(_, changes)] = self.rows()[1:]
        self.assertCountEqual(changes, [
            {"field": "category", "before": None, "after": "Hardware"},
            {"field": "tags", "before": [], "after": ["Metal"]},
            {"field": "field_value", "label": "Color", "before": None, "after": "Red"},
        ])
        # Without the field, only its key is left.
        color.delete()
        self.assertEqual(self.rows()[0][1][0]["label"], "color")
        EntryHistory.objects.filter(kind="entry_updated").update(changes={"image": ["", "articles/secret.jpg"]})
        self.assertEqual(self.rows()[0], ("updated", [{"field": "image", "before": False, "after": True}]))

    def test_deleted_entries_stay_in_the_list_of_the_inventory(self):
        self.client.delete(f"/api/entries/{self.box.pk}/?delete_contents=true")
        self.patch(self.garage, name="Shed")
        rows = [(row["entry_name"], row["kind"], row["exists"], row["user"]) for row in self.inventory_history()["results"]]
        self.assertEqual(rows[0], ("Shed", "entry_updated", True, "Anna"))
        self.assertCountEqual(rows[1:], [
            ("Box", "entry_deleted", False, "Anna"), ("Screws", "entry_deleted", False, "Anna"),
        ])

    def test_deleting_the_inventory_deletes_its_history(self):
        self.patch(self.screws, quantity=4)
        self.assertEqual(self.client.delete(f"/api/inventories/{self.inventory.pk}/").status_code, 204)
        self.assertFalse(EntryHistory.objects.exists())


class AuthorTests(HistoryTestCase):
    def author(self, entry=None):
        row = self.history(entry)["results"][0]
        return row["user"], row["source"], row["source_name"]

    def key_client(self, user, scope="write"):
        _, secret = UserAPIKey.objects.create_key(name="ha-sync", user=user, scope=scope)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        return client

    def test_api_key(self):
        self.patch(self.screws, self.key_client(self.ben), quantity=4)
        self.assertEqual(self.author(), ("Ben", "api_key", "ha-sync"))

    def test_session_through_the_login(self):
        client = APIClient()
        client.force_login(self.ben)
        self.patch(self.screws, client, quantity=4)
        self.assertEqual(self.author(), ("Ben", "app", ""))

    def test_pieces_change_the_stock_without_the_serializer(self):
        piece = Piece.objects.create(entry=self.screws, serial_number="1")
        for move, change in (("gone", (5, 4)), ("back", (4, 5))):
            response = self.client_of(self.ben).post(f"/api/pieces/{piece.pk}/{move}/")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(self.author(), ("Ben", "app", ""))
            self.assertEqual(self.rows()[0][1], [{"field": "quantity", "before": change[0], "after": change[1]}])

    def test_contents_of_a_deleted_box_move_up(self):
        self.client.delete(f"/api/entries/{self.box.pk}/")
        self.assertEqual(self.author(), ("Anna", "app", ""))
        self.assertEqual(self.rows()[0], ("moved", [{"field": "parent", "before": "Box", "after": "Garage"}]))

    def test_import(self):
        def importer(source, inventory, credentials):
            entry_events.publish_entry_created(self.screws)
            return {}

        with patch("inventory.views.import_inventory", importer):
            self.client.post(f"/api/inventories/{self.inventory.pk}/import/", {"source": "homebox"}, format="json")
        self.assertEqual(self.author(), ("Anna", "import", ""))

    def test_without_a_request_nobody_is_named(self):
        with entry_events.track_entry_changes(self.screws):
            InventoryEntry.objects.filter(pk=self.screws.pk).update(quantity=1)
        self.assertEqual(self.author(), (None, "other", ""))
        self.assertFalse(self.history()["results"][0]["user_deleted"])

    def test_nothing_is_left_after_a_request(self):
        self.patch(self.screws, quantity=4)
        self.assertEqual(entry_events.current_author(), entry_events.Author())

    def test_a_block_inside_another_one_keeps_the_source(self):
        with entry_events.entry_changes_by(self.anna, entry_events.Source.MCP, "Laptop"), entry_events.entry_changes_by(self.ben):
            self.assertEqual(entry_events.current_author(), entry_events.Author(self.ben, "mcp", "Laptop"))

    def test_a_key_that_may_read_sees_the_history(self):
        self.patch(self.screws, quantity=4)
        client = self.key_client(self.ben, "read")
        self.assertEqual(len(self.history(client=client)["results"]), 1)
        self.assertEqual(len(self.inventory_history(client=client)["results"]), 1)


class ReadingTests(HistoryTestCase):
    def test_only_members_see_it(self):
        self.patch(self.screws, quantity=4)
        client = self.client_of(self.stranger)
        for url in (f"/api/entries/{self.screws.pk}/history/", f"/api/inventories/{self.inventory.pk}/history/"):
            self.assertEqual(client.get(url).status_code, 404)
            self.assertIn(APIClient().get(url).status_code, (401, 403))
            self.assertEqual(self.client_of(self.ben).get(url).status_code, 200)
            self.assertEqual(self.client.delete(url).status_code, 405)

    def test_who_created_it_and_who_changed_it_last(self):
        self.assertEqual((self.history()["created"], self.history()["last_change"]), (None, None))
        uuid = self.client.post(
            "/api/entries/", {"inventory": self.inventory.pk, "name": "Shed", "type": "area"}, format="json",
        ).json()["uuid"]
        shed = InventoryEntry.objects.get(pk=uuid)
        self.patch(shed, self.client_of(self.ben), name="Hut")
        found = self.history(shed, limit=1)
        self.assertEqual((found["created"]["user"], found["last_change"]["user"]), ("Anna", "Ben"))

    def test_pages(self):
        for quantity in range(6, 11):
            self.patch(self.screws, quantity=quantity)
        first = self.history(limit=2)
        self.assertEqual([row["changes"][0]["after"] for row in first["results"]], [10, 9])
        self.assertTrue(first["more"])
        rest = self.history(limit=3, before=first["results"][-1]["id"])
        self.assertEqual([row["changes"][0]["after"] for row in rest["results"]], [8, 7, 6])
        self.assertFalse(rest["more"])
        for query in ({"limit": 0}, {"limit": 101}, {"limit": "x"}, {"before": -1}, {"before": 2**63}):
            self.assertEqual(self.client.get(f"/api/entries/{self.screws.pk}/history/", query).status_code, 400, query)

    def test_filters_of_the_inventory(self):
        self.patch(self.screws, quantity=4)
        self.patch(self.box, self.client_of(self.ben), name="Crate")
        found = self.inventory_history(kind="entry_updated")
        self.assertEqual([row["entry_name"] for row in found["results"]], ["Crate"])
        self.assertEqual(found["people"], [
            {"uuid": str(self.anna.uuid), "name": "Anna"}, {"uuid": str(self.ben.uuid), "name": "Ben"},
        ])
        found = self.inventory_history(user=str(self.anna.uuid))
        self.assertEqual([row["entry_name"] for row in found["results"]], ["Screws"])
        for query in ({"kind": "x"}, {"user": "x"}):
            response = self.client.get(f"/api/inventories/{self.inventory.pk}/history/", query)
            self.assertEqual(response.status_code, 400)

    def test_the_number_of_queries_does_not_grow(self):
        color = CategoryField.objects.create(inventory=self.inventory, label="Color")
        counts = []
        for value in ("Red", "Blue", "Green", "Black"):
            self.patch(self.screws, field_values_input=[{"field": str(color.pk), "value": value}])
            self.patch(self.box, self.client_of(self.ben), name=f"{value} box")
            with CaptureQueriesContext(connection) as queries:
                self.inventory_history()
            counts.append(len(queries))
        self.assertEqual(len(set(counts)), 1, counts)


class OtherInventoryTests(HistoryTestCase):
    def test_each_side_only_sees_its_own(self):
        category = ArticleCategory.objects.create(inventory=self.inventory, name="Private category")
        self.patch(self.screws, category=str(category.pk))
        office = self.make_inventory("Office", self.anna, self.stranger)
        desk = self.make("Desk", "area", inventory=office)
        self.patch(self.screws, inventory=str(office.pk), parent=str(desk.pk), category=None, quantity=7)

        there = self.history(client=self.client_of(self.stranger))
        self.assertEqual([(row["kind"], row["changes"]) for row in there["results"]], [
            ("entry_quantity_changed", [{"field": "quantity", "before": None, "after": 7}]),
            ("entry_moved", [
                {"field": "inventory", "before": None, "after": "Office"},
                {"field": "parent", "before": None, "after": "Desk"},
            ]),
        ])
        self.assertIsNone(there["created"])
        text = json.dumps([there, self.inventory_history(office, self.client_of(self.stranger))])
        for private in ("Home", "Box", "Private category"):
            self.assertNotIn(private, text)

        here = self.inventory_history(client=self.client_of(self.ben))
        self.assertEqual(here["results"][0]["changes"], [
            {"field": "inventory", "before": "Home", "after": None}, {"field": "parent", "before": "Box", "after": None},
        ])
        self.assertFalse(here["results"][0]["exists"])
        for private in ("Office", "Desk"):
            self.assertNotIn(private, json.dumps(here))
        # Whoever is a member of both sees both.
        self.assertEqual(len(self.history()["results"]), 4)


class AccountTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        self.patch(self.screws, self.client_of(self.ben), quantity=4)

    def author(self):
        row = self.history()["results"][0]
        return row["user"], row["user_deleted"]

    def test_the_name_of_a_deleted_account_is_gone(self):
        self.ben.delete()
        self.assertEqual(self.author(), (None, True))
        self.assertEqual(self.inventory_history()["people"], [])

    def test_unless_the_instance_keeps_it(self):
        self.assertFalse(self.client.get("/api/instance-settings/").json()["history_keeps_names"])
        self.configure(history_keeps_names=True)
        self.ben.delete()
        self.assertEqual(self.author(), ("Ben", True))
        # Another setting doesn't touch the names, switching this one off removes them.
        self.configure(qr_codes_include_url=False)
        self.assertEqual(self.author(), ("Ben", True))
        self.configure(history_keeps_names=False)
        self.assertEqual(self.author(), (None, True))

    def test_whoever_leaves_the_inventory_keeps_the_name(self):
        self.inventory.users.remove(self.ben)
        self.assertEqual(self.author(), ("Ben", False))


class RetentionTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        for quantity, days in ((4, 1900), (3, 800), (2, 400), (1, 10)):
            self.patch(self.screws, quantity=quantity)
            EntryHistory.objects.filter(pk=EntryHistory.objects.first().pk).update(
                created_at=timezone.now() - timedelta(days=days),
            )

    def test_old_rows_are_deleted_as_the_settings_say(self):
        for keep, left in (("forever", 4), ("off", 4), ("5_years", 3), ("2_years", 2), ("1_year", 1)):
            self.configure(entry_history=keep)
            with patch.object(history, "_DELETE_CHUNK", 1):
                history.delete_old_history()
            self.assertEqual(EntryHistory.objects.count(), left, keep)

    def test_off_records_nothing_new(self):
        self.assertTrue(self.history()["is_recording"])
        self.configure(entry_history="off")
        self.patch(self.screws, quantity=50)
        found = self.history()
        self.assertEqual((len(found["results"]), found["is_recording"]), (4, False))

    def test_only_administrators_and_known_values(self):
        response = self.client_of(self.ben).patch("/api/instance-settings/", {"entry_history": "off"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.configure()
        response = self.client.patch("/api/instance-settings/", {"entry_history": "3_days"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(InstanceSettings.get_solo().entry_history, "forever")


class ExportTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        self.patch(self.screws, name="=Screws")
        _, self.secret = UserAPIKey.objects.create_key(name="Ben's key", user=self.ben)
        self.key = APIClient()
        self.key.credentials(HTTP_AUTHORIZATION=f"Api-Key {self.secret}")
        self.patch(self.screws, self.key, quantity=4)

    def export(self, client=None, **query):
        response = (client or self.client).get(f"/api/inventories/{self.inventory.pk}/export/", query)
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
            return list(csv.DictReader(io.StringIO(archive.read("history.csv").decode("utf-8-sig"))))

    def test_with_names(self):
        with patch("inventory.export_utils._HISTORY_CHUNK", 1):
            first, second = self.export()
        self.assertEqual((first["user"], first["entry_name"], first["kind"]), ("Anna", "'=Screws", "entry_updated"))
        self.assertEqual((second["user"], second["source"], second["source_name"]), ("Ben", "api_key", "Ben's key"))
        self.assertEqual(json.loads(second["changes"]), [{"field": "quantity", "before": 5, "after": 4}])

    def test_without_names(self):
        rows = self.export(history_names="false")
        self.assertEqual(len(rows), 2)
        self.assertNotIn("Ben", str(rows))
        self.assertNotIn("Anna", str(rows))

    def test_an_api_key_only_gets_names_if_it_asks(self):
        self.assertNotIn("user", self.export(self.key)[0])
        self.assertEqual(self.export(self.key, history_names="true")[0]["user"], "Anna")
        self.assertEqual(
            self.client.get(f"/api/inventories/{self.inventory.pk}/export/?history_names=x").status_code, 400,
        )
