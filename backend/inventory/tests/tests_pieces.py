import csv
import io
import zipfile
from contextlib import contextmanager
from unittest.mock import patch
from uuid import uuid4

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from modules.publicpage.models import PublicPage
from openinvento.api_errors import ApiException
from test_support import CREDENTIAL

from ..export_utils import generate_inventory_csv_export
from ..models import (
    ArticleCategory,
    ArticleFieldValue,
    Barcode,
    CategoryField,
    Inventory,
    InventoryEntry,
    Piece,
)
from ..pieces import change_stock, locked_entries


class PiecesTestCase(TestCase):
    def setUp(self):
        # The rate limit counts in the cache, together with all other tests of the process.
        cache.clear()
        self.user = CustomUser.objects.create_user(username="member", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")
        self.other_inventory = Inventory.objects.create(name="Workshop")
        self.foreign_inventory = Inventory.objects.create(name="Not mine")
        self.user.inventories.add(self.inventory, self.other_inventory)
        self.electronics = ArticleCategory.objects.get(inventory=self.inventory, name="electronics")
        self.field = CategoryField.objects.get(category=self.electronics, key="serial_number")
        self.radio = self.article("Radio", quantity=4, category=self.electronics)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def article(self, name, inventory=None, **values):
        return InventoryEntry.objects.create(name=name, type="article", inventory=inventory or self.inventory, **values)

    def set_field(self, value, entry=None, field=None):
        return ArticleFieldValue.objects.create(entry=entry or self.radio, field=field or self.field, value=value)

    def add(self, *numbers, entry=None, status=201, **options):
        pieces = [number if isinstance(number, dict) else {"serial_number": number} for number in numbers]
        entry = entry or self.radio
        response = self.client.post(f"/api/entries/{entry.pk}/pieces/", {"pieces": pieces, **options}, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def piece(self, number, entry=None):
        return Piece.objects.get(serial_number=number, entry=entry or self.radio)

    def move(self, number, action, status=200, **options):
        response = self.client.post(f"/api/pieces/{self.piece(number).pk}/{action}/", options, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def patch_entry(self, data, status=200, entry=None):
        response = self.client.patch(f"/api/entries/{(entry or self.radio).pk}/", data, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def assert_quantity(self, quantity, entry=None):
        entry = entry or self.radio
        entry.refresh_from_db()
        self.assertEqual(entry.quantity, quantity)

    def in_stock(self):
        return sorted(self.radio.pieces.filter(gone_at=None).values_list("serial_number", flat=True))


class RecordingTests(PiecesTestCase):
    def test_several_at_once_without_changing_the_stock(self):
        state = self.add("SN-1", {"serial_number": "  SN-2 ", "note": "scratched"}, {"note": "number not readable"})
        self.assertEqual(state["quantity"], 4)
        self.assertEqual([piece["serial_number"] for piece in state["pieces"]], ["SN-1", "SN-2", ""])
        self.assertEqual([piece["note"] for piece in state["pieces"]], ["", "scratched", "number not readable"])
        self.assertEqual(self.client.get(f"/api/entries/{self.radio.pk}/pieces/").json(), state)
        self.assert_quantity(4)

    def test_a_piece_needs_a_number_or_a_note(self):
        self.assertEqual(self.add({"serial_number": " ", "note": ""}, status=400)["code"], "piece_incomplete")
        self.assertEqual(self.add(status=400)["code"], "parameter_required")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Piece.objects.create(entry=self.radio)

    def test_a_number_that_is_too_long_is_refused(self):
        self.assertEqual(self.add("1" * 101, status=400)["code"], "validation_error")

    def test_the_same_number_twice_ignores_capitals_and_spaces(self):
        self.assertEqual(self.add("abc", "ABC ", status=400)["code"], "serial_number_exists")
        self.assertFalse(Piece.objects.exists())
        self.add("abc")
        error = self.add("SN-2", "ABC", status=400)
        self.assertEqual(error["code"], "serial_number_exists")
        self.assertEqual(
            error["params"], {"serial_number": "ABC", "piece": str(self.piece("abc").pk), "gone": False}
        )
        self.assertEqual(self.radio.pieces.count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Piece.objects.create(entry=self.radio, serial_number="ABC")

    def test_capitals_beyond_ascii(self):
        self.add("SÄ-1")
        self.assertEqual(self.add("sä-1", status=400)["code"], "serial_number_exists")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Piece.objects.create(entry=self.radio, serial_number="sä-1")
        lamp = self.article("Lamp")
        self.assertEqual([entry["name"] for entry in self.add("sä-1", entry=lamp)["pieces"][0]["other_entries"]],
                         ["Radio"])
        response = self.client.patch(f"/api/pieces/{self.piece('SÄ-1').pk}/", {"serial_number": "SÖ-1"}, format="json")
        self.assertEqual(response.json()["pieces"][0]["other_entries"], [])

    def test_the_number_of_a_gone_piece_is_still_taken(self):
        self.add("SN-1")
        self.move("SN-1", "gone")
        self.assertTrue(self.add("sn-1", status=400)["params"]["gone"])

    def test_several_pieces_without_a_number(self):
        self.add({"note": "red"}, {"note": "red"})
        self.assertEqual(self.radio.pieces.count(), 2)

    def test_the_same_number_in_another_article_is_a_hint(self):
        twin = self.article("Radio, second box")
        self.add("sn-1", entry=twin)
        elsewhere = self.article("Radio in the workshop", inventory=self.other_inventory)
        self.add("SN-1", entry=elsewhere)
        pieces = self.add("SN-1", "SN-2")["pieces"]
        self.assertEqual(pieces[0]["other_entries"], [{"uuid": str(twin.pk), "name": "Radio, second box", "type": "article"}])
        self.assertEqual(pieces[1]["other_entries"], [])

    def test_the_same_number_in_the_field_of_another_article_is_a_hint(self):
        lamp = self.article("Lamp", category=self.electronics)
        self.set_field("sn-1", entry=lamp)
        self.set_field("SN-2", entry=self.article("Without the category"))
        state = self.add("SN-1", "SN-2")
        self.assertEqual([piece["other_entries"] for piece in state["pieces"]],
                         [[{"uuid": str(lamp.pk), "name": "Lamp", "type": "article"}], []])

    def test_the_same_number_in_the_field_of_a_box_is_a_hint(self):
        area = InventoryEntry.objects.create(inventory=self.inventory, name="Cellar", type="area")
        box = InventoryEntry.objects.create(inventory=self.inventory, name="Toolbox", type="box", parent=area)
        field = CategoryField.objects.create(
            inventory=self.inventory, key="serial_number", label="Serial number", field_type="text",
        )
        ArticleFieldValue.objects.create(entry=box, field=field, value="SN-1")
        self.assertEqual(self.add("SN-1")["pieces"][0]["other_entries"],
                         [{"uuid": str(box.pk), "name": "Toolbox", "type": "box"}])

    def test_more_pieces_than_stock_need_an_answer(self):
        error = self.add("1", "2", "3", "4", "5", status=400)
        self.assertEqual(error["code"], "more_pieces_than_stock")
        self.assertEqual(error["params"], {"quantity": 4, "recorded": 0})
        self.assertFalse(self.radio.pieces.exists())
        self.assertEqual(self.add("1", "2", "3", "4", "5", raise_stock=True)["quantity"], 5)
        self.assert_quantity(5)

    def test_raising_the_stock_only_covers_the_added_pieces(self):
        self.add("1", "2", "3", "4")
        self.patch_entry({"quantity": 2})
        # Four recorded, two in stock: which two are gone is still open, so only the new piece counts.
        self.assertEqual(self.add("5", raise_stock=True)["quantity"], 3)

    def test_raising_an_empty_or_negative_stock(self):
        for quantity in (0, -2):
            with self.subTest(quantity=quantity):
                entry = self.article("Empty", quantity=quantity)
                self.add("1", entry=entry, status=400)
                self.assertEqual(self.add("1", entry=entry, raise_stock=True)["quantity"], 1)

    def test_only_articles_have_pieces(self):
        area = InventoryEntry.objects.create(name="Cellar", type="area", inventory=self.inventory)
        self.add("1", entry=area, status=404)
        self.assertEqual(self.client.get(f"/api/entries/{area.pk}/pieces/").status_code, 404)

    def test_editing_a_piece(self):
        self.add("SN-1", "SN-2")
        url = f"/api/pieces/{self.piece('SN-1').pk}/"
        # Only the capitals change: the piece isn't in its own way.
        state = self.client.patch(url, {"serial_number": "sn-1", "note": " blue "}, format="json").json()
        self.assertEqual((state["pieces"][0]["serial_number"], state["pieces"][0]["note"]), ("sn-1", "blue"))
        taken = self.client.patch(url, {"serial_number": "sn-2"}, format="json")
        self.assertEqual((taken.status_code, taken.json()["code"]), (400, "serial_number_exists"))
        self.assertEqual(self.client.patch(url, {"serial_number": ""}, format="json").status_code, 200)
        empty = self.client.patch(url, {"note": ""}, format="json")
        self.assertEqual((empty.status_code, empty.json()["code"]), (400, "piece_incomplete"))

    def test_deleting_a_piece_keeps_the_stock(self):
        self.add("SN-1")
        self.assertEqual(self.client.delete(f"/api/pieces/{self.piece('SN-1').pk}/").status_code, 204)
        self.assertFalse(Piece.objects.exists())
        self.assert_quantity(4)


class CategoryFieldTests(PiecesTestCase):
    """An article has its serial numbers in the category field or in pieces, never in both."""

    def test_the_first_pieces_take_over_the_value(self):
        self.set_field(" SN-1 ")
        url = f"/api/entries/{self.radio.pk}/pieces/"
        self.assertEqual(self.client.get(url).json()["field_serial_number"], "SN-1")
        self.assertEqual(self.add("SN-2", status=400)["code"], "serial_number_in_field")
        self.assertTrue(self.radio.field_values.exists())
        state = self.add("SN-2", take_field=True)
        self.assertEqual([piece["serial_number"] for piece in state["pieces"]], ["SN-1", "SN-2"])
        self.assertIsNone(state["field_serial_number"])
        self.assertFalse(self.radio.field_values.exists())

    def test_a_value_that_is_scanned_again_is_one_piece(self):
        self.set_field("SN-1")
        self.add({"serial_number": "sn-1", "note": "left"}, take_field=True)
        self.assertEqual(self.radio.pieces.get().note, "left")

    def test_only_the_value(self):
        self.set_field("SN-1")
        self.add(take_field=True)
        self.assertEqual(self.radio.pieces.get().serial_number, "SN-1")

    def test_nothing_is_moved_if_the_request_fails(self):
        self.set_field("SN-1")
        self.add("1", "2", "3", "4", take_field=True, status=400)
        self.assertEqual(self.radio.field_values.get().value, "SN-1")
        self.assertFalse(self.radio.pieces.exists())

    def test_a_value_that_is_too_long_for_a_piece(self):
        self.set_field("1" * 101)
        self.assertEqual(self.add("SN-2", take_field=True, status=400)["code"], "serial_number_too_long")

    def test_empty_values_and_values_of_other_categories_do_not_count(self):
        self.set_field("")
        books = ArticleCategory.objects.get(inventory=self.inventory, name="books")
        leftover = CategoryField.objects.create(
            inventory=self.inventory, category=books, key="serial_number", label="Serial number"
        )
        self.set_field("OLD", field=leftover)
        self.assertEqual(len(self.add("SN-1")["pieces"]), 1)
        # The article page sends every stored value again, also those it doesn't show.
        self.patch_entry({"field_values_input": [{"field": str(leftover.pk), "value": "OLD"}]})

    def test_a_value_that_comes_back_with_its_category_is_not_hidden(self):
        self.set_field("OLD")
        self.patch_entry({"category": None})
        self.assertIsNone(self.add("NEW", take_field=True)["field_serial_number"])
        self.patch_entry({"category": str(self.electronics.pk)})
        response = self.client.post("/api/codes/lookup/", {"identifier": "old"}, format="json")
        self.assertEqual([match["name"] for match in response.json()["matches"]], ["Radio"])
        # Only the first pieces take a value over, so the next one doesn't bring a piece nobody asked for.
        state = self.add("NEXT", take_field=True)
        self.assertEqual(state["field_serial_number"], "OLD")
        self.assertEqual(len(state["pieces"]), 2)
        self.patch_entry({"field_values_input": [{"field": str(self.field.pk), "value": ""}]})
        self.assertIsNone(self.client.get(f"/api/entries/{self.radio.pk}/pieces/").json()["field_serial_number"])

    def test_the_field_refuses_a_value_next_to_pieces(self):
        value = [{"field": str(self.field.pk), "value": "SN-9"}]
        self.patch_entry({"field_values_input": value})
        self.add(take_field=True)
        self.assertEqual(self.patch_entry({"field_values_input": value}, status=400)["code"], "serial_number_in_pieces")
        self.patch_entry({"field_values_input": [{"field": str(self.field.pk), "value": ""}]})
        # Without pieces, the field works as before.
        self.radio.pieces.all().delete()
        self.patch_entry({"field_values_input": value})
        self.assertEqual(self.radio.field_values.get().value, "SN-9")


class StockTests(PiecesTestCase):
    def setUp(self):
        super().setUp()
        self.add("1", "2", "3")

    def test_gone_and_back(self):
        state = self.move("1", "gone")
        self.assertEqual(state["quantity"], 3)
        self.assertIsNotNone(state["pieces"][0]["gone_at"])
        self.assertEqual(self.in_stock(), ["2", "3"])
        state = self.move("1", "back")
        self.assertEqual(state["quantity"], 4)
        self.assertIsNone(state["pieces"][0]["gone_at"])

    def test_gone_and_back_without_changing_the_stock(self):
        self.assertEqual(self.move("1", "gone", change_stock=False)["quantity"], 4)
        self.assertEqual(self.move("1", "back", change_stock=False)["quantity"], 4)
        self.assertEqual(self.move("1", "gone", change_stock="maybe", status=400)["code"], "invalid_parameter")

    def test_back_without_room_in_the_stock(self):
        self.move("1", "gone")
        self.patch_entry({"quantity": 2})
        self.assertEqual(self.move("1", "back", status=400, change_stock=False)["code"], "more_pieces_than_stock")
        self.assertEqual(self.in_stock(), ["2", "3"])

    def test_twice_changes_the_stock_once(self):
        self.move("1", "gone")
        self.assertEqual(self.move("1", "gone", status=400)["code"], "piece_already_gone")
        self.assert_quantity(3)
        self.move("1", "back")
        self.assertEqual(self.move("1", "back", status=400)["code"], "piece_already_in_stock")
        self.assert_quantity(4)

    def test_a_body_that_is_not_an_object(self):
        for body in ([], [1], "x"):
            with self.subTest(body=body):
                response = self.client.post(f"/api/pieces/{self.piece('1').pk}/gone/", body, format="json")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post(f"/api/pieces/{self.piece('1').pk}/gone/").json()["quantity"], 3)

    def test_the_stock_never_falls_below_zero(self):
        for quantity in (0, -2):
            with self.subTest(quantity=quantity):
                InventoryEntry.objects.filter(pk=self.radio.pk).update(quantity=quantity)
                self.radio.pieces.update(gone_at=None)
                self.assertEqual(self.move("1", "gone")["quantity"], quantity)
                self.assertEqual(self.move("1", "back")["quantity"], 1)

    def test_lowering_the_quantity_together_with_the_pieces(self):
        gone = [str(self.piece("1").pk), str(self.piece("3").pk)]
        answer = self.patch_entry({"quantity": 1, "gone_pieces": gone, "name": "Radio set"})
        self.assertEqual((answer["quantity"], answer["name"]), (1, "Radio set"))
        self.assertNotIn("gone_pieces", answer)
        self.assertEqual(self.in_stock(), ["2"])

    def test_gone_pieces_as_the_article_page_sends_them(self):
        response = self.client.patch(
            f"/api/entries/{self.radio.pk}/",
            {"quantity": "3", "gone_pieces": f'["{self.piece("2").pk}"]'},
            format="multipart",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.in_stock(), ["1", "3"])

    def test_gone_pieces_without_a_quantity_keep_the_stock(self):
        self.assertEqual(self.patch_entry({"gone_pieces": [str(self.piece("1").pk)]})["quantity"], 4)

    def test_wrong_gone_pieces_change_nothing(self):
        other = self.article("Lamp")
        self.add("L-1", entry=other)
        first = str(self.piece("1").pk)
        for gone in ([first, str(self.piece("L-1", other).pk)], [str(uuid4())], ["nonsense"], first):
            with self.subTest(gone=gone):
                self.patch_entry({"quantity": 1, "gone_pieces": gone}, status=400)
        self.assert_quantity(4)
        self.assertEqual(self.in_stock(), ["1", "2", "3"])
        self.move("1", "gone")
        self.assertEqual(self.patch_entry({"quantity": 1, "gone_pieces": [first]}, status=400)["code"], "piece_already_gone")
        self.assert_quantity(3)

    def test_an_error_after_the_pieces_brings_them_back(self):
        self.patch_entry(
            {"quantity": 1, "gone_pieces": [str(self.piece("1").pk)], "identifier": self.article("Lamp").identifier},
            status=400,
        )
        self.assertEqual(self.in_stock(), ["1", "2", "3"])

    def test_a_new_article_has_no_gone_pieces(self):
        response = self.client.post(
            "/api/entries/",
            {"name": "New", "type": "article", "inventory": str(self.inventory.pk), "gone_pieces": []},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_a_client_that_does_not_know_pieces(self):
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        for quantity in (1, 0, -2):
            with self.subTest(quantity=quantity):
                response = client.patch(f"/api/entries/{self.radio.pk}/", {"quantity": quantity}, format="json")
                self.assertEqual(response.status_code, 200, response.content)
                state = client.get(f"/api/entries/{self.radio.pk}/pieces/").json()
                self.assertEqual(state["quantity"], quantity)
                self.assertEqual([piece["gone_at"] for piece in state["pieces"]], [None, None, None])

    def test_the_core_function_for_modules(self):
        ids = [self.piece(number).pk for number in ("1", "2")]
        with locked_entries([self.radio.pk]) as entries:
            change_stock(entries[self.radio.pk], -3, gone=ids)
            self.assertEqual(entries[self.radio.pk].quantity, 1)
        self.assert_quantity(1)
        self.assertEqual(self.in_stock(), ["3"])
        with locked_entries([self.radio.pk]) as entries:
            change_stock(entries[self.radio.pk], 3, back=ids)
        self.assert_quantity(4)
        with self.assertRaises(ApiException), locked_entries([self.radio.pk]) as entries:
            change_stock(entries[self.radio.pk], -1, gone=ids[:1], back=ids[1:])
        self.assert_quantity(4)
        self.assertEqual(self.in_stock(), ["1", "2", "3"])

    def test_moving_and_deleting_the_article(self):
        self.patch_entry({"inventory": str(self.other_inventory.pk), "category": None})
        self.assertEqual(self.radio.pieces.count(), 3)
        lookup = self.client.post("/api/codes/lookup/", {"identifier": "2"}, format="json").json()
        self.assertEqual(lookup["matches"][0]["inventory"]["name"], "Workshop")
        self.assertEqual(self.client.delete(f"/api/entries/{self.radio.pk}/?permanently=true").status_code, 204)
        self.assertFalse(Piece.objects.exists())

    def test_deleting_a_box_with_its_contents_and_the_inventory(self):
        area = InventoryEntry.objects.create(name="Cellar", type="area", inventory=self.inventory)
        box = InventoryEntry.objects.create(name="Box", type="box", parent=area, inventory=self.inventory)
        self.add("B-1", entry=self.article("Boxed", parent=box))
        self.assertEqual(self.client.delete(f"/api/entries/{box.pk}/?delete_contents=true&permanently=true").status_code, 204)
        self.assertEqual(Piece.objects.count(), 3)
        self.inventory.delete()
        self.assertFalse(Piece.objects.exists())


class AccessTests(PiecesTestCase):
    def setUp(self):
        super().setUp()
        self.foreign = self.article("Theirs", inventory=self.foreign_inventory)
        self.foreign_piece = Piece.objects.create(entry=self.foreign, serial_number="SECRET-1")

    def test_pieces_of_foreign_inventories_do_not_exist(self):
        piece = f"/api/pieces/{self.foreign_piece.pk}/"
        for method, url in (
            ("get", f"/api/entries/{self.foreign.pk}/pieces/"),
            ("post", f"/api/entries/{self.foreign.pk}/pieces/"),
            ("patch", piece),
            ("delete", piece),
            ("post", f"{piece}gone/"),
            ("post", f"{piece}back/"),
        ):
            with self.subTest(method=method, url=url):
                self.assertEqual(getattr(self.client, method)(url, format="json").status_code, 404)
        self.assertEqual(self.client.post("/api/codes/lookup/", {"identifier": "SECRET-1"}, format="json").status_code, 404)
        for inventory in (self.inventory, self.foreign_inventory):
            found = self.client.get("/api/search/", {"q": "SECRET", "inventory": str(inventory.pk)})
            self.assertEqual(found.json(), [])

    def test_an_article_that_is_moved_away_in_the_same_moment(self):
        piece = Piece.objects.create(entry=self.radio, serial_number="MOVED")

        @contextmanager
        def moved_first(entry_ids):
            InventoryEntry.objects.filter(pk__in=entry_ids).update(inventory=self.foreign_inventory)
            with locked_entries(entry_ids) as entries:
                yield entries

        with patch("inventory.views.locked_entries", moved_first):
            response = self.client.post(f"/api/pieces/{piece.pk}/gone/")
        self.assertEqual(response.status_code, 404)
        piece.refresh_from_db()
        self.assertIsNone(piece.gone_at)

    def test_a_login_or_an_api_key_is_needed(self):
        url = f"/api/entries/{self.radio.pk}/pieces/"
        client = APIClient()
        self.assertEqual(client.get(url).status_code, 401)
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertEqual(client.post(url, {"pieces": [{"serial_number": "1"}]}, format="json").status_code, 201)
        self.assertEqual(client.post(f"/api/pieces/{self.piece('1').pk}/gone/").status_code, 200)

    def test_public_pages_never_show_a_serial_number(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["publicpage"]
        settings.save()
        self.add("PRIVATE-1")
        lamp = self.article("Lamp", category=self.electronics)
        self.set_field("PRIVATE-2", entry=lamp)
        for entry in (self.radio, lamp):
            PublicPage.objects.create(entry=entry, show_photo=True)
            response = APIClient().get(f"/api/publicpage/scan/{self.inventory.identifier}/{entry.identifier}/")
            self.assertEqual(response.status_code, 200, response.content)
            self.assertNotIn("PRIVATE", response.content.decode())


class FindingTests(PiecesTestCase):
    def search(self, text, inventory=None):
        response = self.client.get("/api/search/", {"q": text, "inventory": str((inventory or self.inventory).pk)})
        self.assertEqual(response.status_code, 200, response.content)
        return {entry["name"]: entry["serial_numbers"] for entry in response.json()}

    def scan(self, code, status=200, **data):
        response = self.client.post("/api/codes/lookup/", {"identifier": code, **data}, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return [(m["name"], m["matched_by"], m.get("serial_number")) for m in response.json().get("matches", [])]

    def test_search_finds_pieces_and_the_field(self):
        self.add("ABC-123", "ABC-456", "XYZ")
        self.move("ABC-456", "gone")
        self.set_field("7abc-9", entry=self.article("Lamp", category=self.electronics))
        self.article("Abc book")
        self.assertEqual(self.search("abc"), {
            "Radio": [
                {"serial_number": "ABC-123", "piece": str(self.piece("ABC-123").pk), "gone": False},
                {"serial_number": "ABC-456", "piece": str(self.piece("ABC-456").pk), "gone": True},
            ],
            "Lamp": [{"serial_number": "7abc-9", "piece": None, "gone": False}],
            "Abc book": [],
        })
        self.assertEqual(self.search("radio"), {"Radio": []})
        self.assertEqual(self.search("abc", self.other_inventory), {})
        # Several words, a number without its hyphen, and a number that isn't the one that was looked for.
        found = [match["serial_number"] for match in self.search("radio abc123")["Radio"]]
        self.assertEqual(found, ["ABC-123"])
        self.assertEqual(self.search("radio nothing"), {})

    def test_all_inventories_and_pages_have_the_numbers_too(self):
        self.add("ABC-123")
        self.add("ABC-9", entry=self.article("Amplifier", inventory=self.other_inventory))
        response = self.client.get("/api/search/", {"q": "abc", "inventory": "all", "limit": 10})
        found = {entry["name"]: [m["serial_number"] for m in entry["serial_numbers"]] for entry in response.json()["results"]}
        self.assertEqual(found, {"Radio": ["ABC-123"], "Amplifier": ["ABC-9"]})
        response = self.client.get("/api/search/", {"inventory": str(self.inventory.pk), "limit": 10})
        self.assertEqual([entry["serial_numbers"] for entry in response.json()["results"]], [[]])

    def test_scan_finds_pieces_and_the_field(self):
        self.add("ABC-123")
        self.move("ABC-123", "gone")
        match = {"serial_number": "ABC-123", "piece": str(self.piece("ABC-123").pk), "gone": True}
        self.assertEqual(self.scan(" abc-123 "), [("Radio", "serial_number", match)])
        self.scan("ABC-12", status=404)
        self.set_field(" SN-7 ", entry=self.article("Lamp", category=self.electronics))
        in_field = {"serial_number": "SN-7", "piece": None, "gone": False}
        self.assertEqual(self.scan("sn-7"), [("Lamp", "serial_number", in_field)])
        self.scan("SN", status=404)

    def test_values_in_the_field_can_be_anything(self):
        lamp = self.article("Lamp", category=self.electronics)
        for value, code in ((12345, "12345"), ('a"b\\c', 'A"B\\C'), ("größe-1", "größe-1"), ("GRÖSSE-Ä", "grösse-ä"), ("Ä", "ä"), ("50%_x", "50%_x")):
            with self.subTest(value=value):
                row = self.set_field(value, entry=lamp)
                self.assertEqual([name for name, _, _ in self.scan(code)], ["Lamp"])
                self.assertIn("Lamp", self.search(code))
                row.delete()
        for value, code in ((True, "true"), (["SN-1"], "SN-1"), (None, "null"), ("SN-1", "_N-1")):
            with self.subTest(value=value):
                row = self.set_field(value, entry=lamp)
                self.scan(code, status=404)
                row.delete()

    def test_a_field_of_another_category_or_name_does_not_count(self):
        lamp = self.article("Lamp")
        self.set_field("SN-1", entry=lamp)
        manufacturer = CategoryField.objects.get(inventory=self.inventory, key="manufacturer")
        self.set_field("SN-1", entry=lamp, field=manufacturer)
        self.scan("SN-1", status=404)
        # The manufacturer is found as a text, not as a serial number.
        self.assertEqual(self.search("SN-1"), {"Lamp": []})

    def test_a_number_on_several_articles(self):
        self.add("SN-1")
        self.add("sn-1", entry=self.article("Amplifier", inventory=self.other_inventory))
        self.assertEqual([name for name, _, _ in self.scan("SN-1")], ["Amplifier", "Radio"])
        self.assertEqual(
            [name for name, _, _ in self.scan("SN-1", inventory=str(self.inventory.pk))], ["Radio", "Amplifier"]
        )

    def test_a_number_that_is_a_barcode_too(self):
        book = self.article("Book")
        Barcode.objects.create(entry=book, kind="ean", value="4006381333931")
        self.add("4006381333931")
        self.assertEqual(
            [(name, kind) for name, kind, _ in self.scan("4006381333931")],
            [("Book", "barcode"), ("Radio", "serial_number")],
        )

    def test_identifiers_win(self):
        self.article("Shelf light", identifier="SN-1")
        self.add("SN-1")
        self.assertEqual(self.scan("SN-1"), [("Shelf light", "identifier", None)])
        self.scan("SN-1", status=404, inventory_identifier=self.other_inventory.identifier)

    def test_lists_do_not_contain_the_pieces(self):
        self.add("SN-1")
        response = self.client.get("/api/entries/", {"inventory": str(self.inventory.pk)})
        self.assertIn("Radio", response.content.decode())
        self.assertNotIn("SN-1", response.content.decode())


class ExportTests(PiecesTestCase):
    def test_pieces_csv(self):
        self.add("SN-1", {"note": "blue"})
        self.move("SN-1", "gone")
        self.add("X", entry=self.article("Elsewhere", inventory=self.other_inventory))
        with generate_inventory_csv_export(self.inventory) as archive_file, zipfile.ZipFile(archive_file) as archive:
            rows = list(csv.DictReader(io.StringIO(archive.read("pieces.csv").decode("utf-8-sig"))))
            entries = list(csv.DictReader(io.StringIO(archive.read("entries.csv").decode("utf-8-sig"))))
        self.assertEqual([(row["serial_number"], row["note"], bool(row["gone_at"])) for row in rows],
                         [("SN-1", "", True), ("", "blue", False)])
        self.assertEqual({row["entry"] for row in rows}, {str(self.radio.pk)})
        self.assertNotIn("gone_pieces", entries[0])
