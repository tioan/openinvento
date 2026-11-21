from django.test import TestCase

from account_auth.models import CustomUser
from inventory.models import Inventory, InventoryEntry

from .layouts import (
    LAYOUT_AUTO,
    LAYOUT_CONTENTS,
    LAYOUT_SELF,
    build_payload,
    payload_hash,
    resolve_layout,
)


class LayoutTestCase(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username="epaper", password="password"
        )
        self.inventory = Inventory.objects.create(name="Workshop")
        self.inventory.users.add(self.user)
        self.area = InventoryEntry.objects.create(
            name="Workshop", inventory=self.inventory, type="area"
        )
        self.shelf = InventoryEntry.objects.create(
            name="R01", parent=self.area, inventory=self.inventory, type="shelf"
        )
        self.box = InventoryEntry.objects.create(
            name="B02", parent=self.shelf, inventory=self.inventory, type="box"
        )

    def article(self, name, quantity=1, parent=None, **fields):
        return InventoryEntry.objects.create(
            name=name,
            quantity=quantity,
            parent=parent or self.box,
            inventory=self.inventory,
            type="article",
            **fields,
        )


class ResolveLayoutTests(LayoutTestCase):
    def test_auto_shows_contents_when_there_are_children(self):
        self.article("Screws")
        self.assertEqual(resolve_layout(self.box, LAYOUT_AUTO), LAYOUT_CONTENTS)

    def test_auto_shows_the_entry_itself_without_children(self):
        self.assertEqual(resolve_layout(self.box, LAYOUT_AUTO), LAYOUT_SELF)

    def test_explicit_layout_wins(self):
        self.article("Screws")
        self.assertEqual(resolve_layout(self.box, LAYOUT_SELF), LAYOUT_SELF)

    def test_unknown_layout_is_rejected(self):
        with self.assertRaises(ValueError):
            resolve_layout(self.box, "fancy")


class ContentsPayloadTests(LayoutTestCase):
    def column_children(self, payload):
        (column,) = payload
        self.assertEqual(column["type"], "column")
        return column["children"]

    def test_headline_is_the_entry_name_in_red(self):
        self.article("Screws")
        headline, _ = self.column_children(build_payload(self.box))
        self.assertEqual(
            (headline["value"], headline["color"], headline["bold"]),
            ("B02", "red", True),
        )

    def test_children_become_lines_with_quantity_only_when_not_one(self):
        self.article("Zip ties", quantity=100)
        self.article("Multimeter")
        _, items = self.column_children(build_payload(self.box))
        self.assertEqual(
            [item["value"] for item in items["items"]], ["Multimeter", "100x Zip ties"]
        )

    def test_list_fits_the_space_and_counts_what_is_left_out(self):
        self.article("Screws")
        _, items = self.column_children(build_payload(self.box))
        self.assertEqual(
            (items["type"], items["grow"], items["overflow_counter"]), ("list", 1, True)
        )

    def test_only_direct_children_are_listed(self):
        self.article("Screws")
        _, items = self.column_children(build_payload(self.shelf))
        self.assertEqual([item["value"] for item in items["items"]], ["B02"])

    def test_long_names_are_clipped_and_whitespace_collapsed(self):
        self.article("A  very\nlong " + "x" * 100)
        _, items = self.column_children(build_payload(self.box))
        value = items["items"][0]["value"]
        self.assertEqual(len(value), 60)
        self.assertTrue(value.endswith("…"))
        self.assertNotIn("\n", value)

    def test_empty_box_shows_only_the_headline_and_an_empty_list(self):
        headline, items = self.column_children(build_payload(self.box, LAYOUT_CONTENTS))
        self.assertEqual(headline["value"], "B02")
        self.assertEqual(items["items"], [])


class SelfPayloadTests(LayoutTestCase):
    def test_shows_name_description_and_quantity(self):
        article = self.article("Multimeter", quantity=2, description="Fluke 87V")
        (column,) = build_payload(article)
        self.assertEqual(
            [child["value"] for child in column["children"]],
            ["Multimeter", "Fluke 87V", "2x"],
        )

    def test_optional_parts_are_left_out(self):
        article = self.article("Multimeter")
        (column,) = build_payload(article)
        self.assertEqual(
            [child["value"] for child in column["children"]], ["Multimeter"]
        )

    def test_description_is_limited_to_three_lines(self):
        article = self.article("Multimeter", description="x " * 100)
        (column,) = build_payload(article)
        self.assertEqual(column["children"][1]["clamp"], 3)


class PayloadHashTests(LayoutTestCase):
    def test_same_content_gives_the_same_hash(self):
        self.article("Screws")
        self.assertEqual(
            payload_hash(build_payload(self.box), 296, 128),
            payload_hash(build_payload(self.box), 296, 128),
        )

    def test_content_size_and_rotation_change_the_hash(self):
        self.article("Screws")
        first = payload_hash(build_payload(self.box), 296, 128)
        self.article("Nuts")
        self.assertNotEqual(first, payload_hash(build_payload(self.box), 296, 128))
        payload = build_payload(self.box)
        self.assertNotEqual(
            payload_hash(payload, 296, 128), payload_hash(payload, 400, 300)
        )
        self.assertNotEqual(
            payload_hash(payload, 296, 128), payload_hash(payload, 296, 128, rotate=180)
        )
