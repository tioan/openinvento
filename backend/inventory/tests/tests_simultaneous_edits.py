"""Two people change something at the same moment: each request only writes what it was sent."""

import tempfile
from io import BytesIO
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework.exceptions import NotFound

from modules.ai_assistant.inventory_tools import execute_inventory_tool
from test_support import meanwhile

from ..entry_events import MOVED, QUANTITY_CHANGED, UPDATED
from ..models import (
    ArticleAttachment,
    ArticleCategory,
    CategoryField,
    Inventory,
    InventoryEntry,
    Piece,
    SavedFilter,
    Tag,
)
from ..serializers import InventoryEntrySerializer
from .tests_quick_changes import QuickChangesTestCase


def picture(color):
    output = BytesIO()
    Image.new("RGB", (8, 8), color).save(output, format="PNG")
    return SimpleUploadedFile("photo.png", output.getvalue(), content_type="image/png")


class EntryEditTests(QuickChangesTestCase):
    def setUp(self):
        super().setUp()
        self.area = self.entry("Cellar", "area")
        self.shelf = self.entry("Shelf", "shelf", self.area)
        self.box = self.entry("Box", "box", self.shelf)
        self.events.clear()

    def sell(self, pieces=1, **options):
        return lambda: self.post(self.radio, "stock", {"change": -pieces, **options})

    def change(self, entry=None, **values):
        """What other code does at the same time, without an event."""
        return lambda: InventoryEntry.objects.filter(pk=(entry or self.radio).pk).update(**values)

    def stored(self, entry=None):
        return InventoryEntry.objects.get(pk=(entry or self.radio).pk)

    def happened(self):
        return [(event.kind, event.changes) for event in self.events]

    def test_an_edit_of_the_name_keeps_a_sale(self):
        with meanwhile(self.sell()):
            answer = self.patch_entry({"name": "Radio set"})
        self.assertEqual((answer["name"], answer["quantity"]), ("Radio set", 3))
        self.assert_quantity(3)
        self.assertEqual(self.happened(), [
            (QUANTITY_CHANGED, {"quantity": (4, 3)}), (UPDATED, {"name": ("Radio", "Radio set")}),
        ])

    def test_a_counted_quantity_wins_and_the_history_has_both_changes(self):
        with meanwhile(self.sell()):
            self.assertEqual(self.patch_entry({"quantity": 10})["quantity"], 10)
        self.assert_quantity(10)
        self.assertEqual(self.happened(), [
            (QUANTITY_CHANGED, {"quantity": (4, 3)}), (QUANTITY_CHANGED, {"quantity": (3, 10)}),
        ])

    def test_a_quantity_that_is_right_already_is_no_change(self):
        with meanwhile(self.sell()):
            self.patch_entry({"quantity": 3})
        self.assertEqual(self.happened(), [(QUANTITY_CHANGED, {"quantity": (4, 3)})])

    def test_all_other_fields_stay_as_somebody_else_has_set_them(self):
        others = {
            "description": "Red", "stock_tracking": True, "identifier": "NEW1", "icon": "radio", "parent": self.box,
            "category": None, "quantity": 9,
        }
        with meanwhile(self.change(**others)):
            answer = self.patch_entry({"name": "Radio set"})
        entry = self.stored()
        self.assertEqual({name: getattr(entry, name) for name in others}, others)
        self.assertEqual((answer["identifier"], answer["parent"], answer["category"]), ("NEW1", str(self.box.pk), None))
        self.assertEqual(self.happened(), [(UPDATED, {"name": ("Radio", "Radio set")})])
        self.assertGreater(entry.updated_at, self.radio.updated_at)

    def test_a_move_keeps_a_new_name(self):
        with meanwhile(self.change(name="Radio set")):
            self.assertEqual(self.patch_entry({"parent": str(self.box.pk)})["name"], "Radio set")
        self.assertEqual((self.stored().name, self.stored().parent), ("Radio set", self.box))
        self.assertEqual([event.kind for event in self.events], [MOVED])

    def test_an_edit_through_the_ai_chat_keeps_a_sale(self):
        with meanwhile(self.sell()):
            answer = execute_inventory_tool(
                self.inventory, self.user, "update_entry", {"identifier": str(self.radio.pk), "name": "Radio set"},
            )
        self.assertEqual((answer["name"], answer["quantity"]), ("Radio set", 3))
        self.assert_quantity(3)

    def test_tags_barcodes_and_field_values_that_were_not_sent_stay(self):
        tag = Tag.objects.create(inventory=self.inventory, name="Loud")
        other_field = CategoryField.objects.filter(category=self.electronics).exclude(pk=self.field.pk).first()

        def fill():
            self.patch_entry({
                "tags": [str(tag.pk)], "barcodes_input": [{"kind": "other", "value": "X1"}],
                "field_values_input": [{"field": str(other_field.pk), "value": "Sony"}],
            })

        with meanwhile(fill):
            answer = self.patch_entry({
                "name": "Radio set", "field_values_input": [{"field": str(self.field.pk), "value": "SN 1"}],
            })
        self.assertEqual([found["name"] for found in answer["tag_details"]], ["Loud"])
        self.assertEqual(answer["barcodes"], [{"kind": "other", "value": "X1"}])
        self.assertEqual(
            {found["field"]: found["value"] for found in answer["field_values"]},
            {str(other_field.pk): "Sony", str(self.field.pk): "SN 1"},
        )
        self.assertEqual(list(self.events[-1].changes["field_values"][1]), [str(other_field.pk), str(self.field.pk)])
        self.assertNotIn("tags", self.events[-1].changes)

    def test_gone_pieces_leave_a_quantity_that_was_not_sent(self):
        self.add("1", "2")
        self.events.clear()
        with meanwhile(self.sell(gone=[str(self.piece("2").pk)])):
            answer = self.patch_entry({"name": "Radio set", "gone_pieces": [str(self.piece("1").pk)]})
        self.assertEqual((answer["name"], answer["quantity"], self.in_stock()), ("Radio set", 3, []))

    def test_gone_pieces_that_are_sold_already_change_nothing(self):
        self.add("1", "2")
        gone = [str(self.piece("2").pk)]
        with meanwhile(self.sell(gone=gone)):
            answer = self.patch_entry({"name": "Radio set", "quantity": 1, "gone_pieces": gone}, status=400)
        self.assertEqual(answer["code"], "piece_already_gone")
        self.assertEqual((self.stored().name, self.stored().quantity), ("Radio", 3))
        self.assertIsNone(Piece.objects.get(serial_number="1").gone_at)

    # region Changes that don't fit any more

    def test_a_new_place_that_is_in_another_inventory_by_now(self):
        cabin = self.entry("Cabin", "area", inventory=self.other_inventory)
        with meanwhile(self.change(self.box, inventory=self.other_inventory, parent=cabin)):
            answer = self.patch_entry({"name": "Radio set", "parent": str(self.box.pk)}, status=400)
        self.assertEqual(list(answer["fields"]), ["parent"])
        self.assertEqual((self.stored().name, self.stored().parent), ("Radio", None))
        self.assertEqual(self.events, [])

    def test_a_new_place_that_is_inside_of_the_entry_by_now(self):
        other = self.entry("Other box", "box", self.shelf)
        with meanwhile(self.change(other, parent=self.box)):
            self.patch_entry({"parent": str(other.pk)}, status=400, entry=self.box)
        self.assertEqual(self.stored(self.box).parent, self.shelf)

    def test_a_new_place_that_is_deleted_by_now(self):
        with meanwhile(self.box.delete):
            answer = self.patch_entry({"parent": str(self.box.pk)}, status=400)
        self.assertEqual(list(answer["fields"]), ["parent"])

    def test_an_identifier_that_is_taken_by_now(self):
        with meanwhile(self.change(self.area, identifier="NEW1")):
            self.patch_entry({"identifier": "NEW1"}, status=400)
        self.assertEqual(self.stored().identifier, self.radio.identifier)

    def test_an_entry_that_is_in_another_inventory_by_now(self):
        with meanwhile(self.change(inventory=self.foreign_inventory, category=None)):
            answer = self.patch_entry({"name": "Radio set"}, status=409)
        self.assertEqual(answer["code"], "entry_moved_meanwhile")
        self.assertEqual((self.stored().name, self.stored().inventory), ("Radio", self.foreign_inventory))

    def test_an_entry_that_got_contents_stays_in_its_inventory(self):
        shed = self.article("Shed")
        with meanwhile(lambda: self.article("Rake", parent=shed)):
            answer = self.patch_entry({"inventory": str(self.other_inventory.pk)}, status=400, entry=shed)
        self.assertEqual(list(answer["fields"]), ["inventory"])
        self.assertEqual(self.stored(shed).inventory, self.inventory)

    def test_a_deleted_entry_is_a_404_and_stays_deleted(self):
        with meanwhile(lambda: InventoryEntry.objects.filter(pk=self.radio.pk).delete()):
            self.patch_entry({"name": "Radio set"}, status=404)
        self.assertFalse(InventoryEntry.objects.filter(pk=self.radio.pk).exists())

    def test_an_entry_deleted_right_before_it_is_saved(self):
        serializer = InventoryEntrySerializer(self.shelf, data={"name": "Rack"}, partial=True)
        serializer.is_valid(raise_exception=True)
        InventoryEntry.objects.filter(pk=self.shelf.pk).delete()
        with self.assertRaises(NotFound):
            serializer.save()
        self.assertFalse(InventoryEntry.objects.filter(name="Rack").exists())

    # endregion Changes that don't fit any more


class EntryImageTests(QuickChangesTestCase):
    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.media = Path(media.name)
        self.upload("red")

    def upload(self, color):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(f"/api/entries/{self.radio.pk}/", {"image": picture(color)}, format="multipart")
        self.assertEqual(response.status_code, 200, response.content)

    def color(self):
        """That of the stored image. No file may be missing or left over."""
        entry = InventoryEntry.objects.get(pk=self.radio.pk)
        self.assertTrue(entry.image_is_clean)
        names = {entry.image.name, entry.image_small.name}
        self.assertEqual({str(path.relative_to(self.media)) for path in self.media.rglob("*") if path.is_file()}, names)
        colors = set()
        for name in names:
            with Image.open(self.media / name) as image:
                colors.add(image.convert("RGB").getpixel((0, 0)))
        self.assertEqual(len(colors), 1)
        return colors.pop()

    def test_an_edit_of_the_name_keeps_a_new_image(self):
        with meanwhile(lambda: self.upload("blue")), self.captureOnCommitCallbacks(execute=True):
            answer = self.patch_entry({"name": "Radio set"})
        self.assertEqual(self.color(), (0, 0, 255))
        self.assertIn(InventoryEntry.objects.get(pk=self.radio.pk).image.name, answer["image"])

    def test_a_new_image_keeps_a_sale_and_replaces_the_one_that_is_stored_now(self):
        def others():
            self.upload("blue")
            self.post(self.radio, "stock", {"change": -1})

        with meanwhile(others):
            self.upload("lime")
        self.assertEqual(self.color(), (0, 255, 0))
        self.assert_quantity(3)


class OtherEditTests(QuickChangesTestCase):
    def patch(self, path, status=200, **data):
        response = self.client.patch(f"/api/{path}/", data, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_the_name_of_an_inventory_leaves_the_group_it_is_bound_to(self):
        inventories = Inventory.objects.filter(pk=self.inventory.pk)
        with meanwhile(lambda: inventories.update(oidc_group="workshop", label_code_grouping="none")):
            answer = self.patch(f"inventories/{self.inventory.pk}", name="House")
        self.assertEqual((answer["name"], answer["label_code_grouping"]), ("House", "none"))
        self.assertEqual(inventories.get().oidc_group, "workshop")

    def test_a_category(self):
        with meanwhile(lambda: ArticleCategory.objects.filter(pk=self.electronics.pk).update(prefix="EL")):
            answer = self.patch(f"article-categories/{self.electronics.pk}", name="Devices")
        self.assertEqual((answer["name"], answer["prefix"]), ("Devices", "EL"))

    def test_a_deleted_category_stays_deleted(self):
        with meanwhile(lambda: ArticleCategory.objects.filter(pk=self.electronics.pk).delete()):
            self.patch(f"article-categories/{self.electronics.pk}", status=404, name="Devices")
        self.assertFalse(ArticleCategory.objects.filter(pk=self.electronics.pk).exists())

    def test_a_field(self):
        with meanwhile(lambda: CategoryField.objects.filter(pk=self.field.pk).update(options=["a"])):
            answer = self.patch(f"category-fields/{self.field.pk}", label="Number")
        self.assertEqual((answer["label"], answer["options"], answer["key"]), ("Number", ["a"], "serial_number"))

    def test_a_field_gets_another_key_in_a_category_that_has_it_already(self):
        other = ArticleCategory.objects.create(inventory=self.inventory, name="Other")
        CategoryField.objects.create(inventory=self.inventory, category=other, key="serial_number", label="Number")
        self.patch(f"category-fields/{self.field.pk}", category=str(other.pk))
        self.field.refresh_from_db()
        self.assertEqual((self.field.category, self.field.key), (other, "serial_number-1"))

    def test_a_saved_filter(self):
        saved = SavedFilter.objects.create(inventory=self.inventory, owner=self.user, name="Loud", query="a=1", is_shared=True)
        with meanwhile(lambda: SavedFilter.objects.filter(pk=saved.pk).update(is_shared=False)):
            answer = self.patch(f"saved-filters/{saved.pk}", name="Quiet")
        self.assertEqual((answer["name"], answer["is_shared"]), ("Quiet", False))

    def test_an_attachment(self):
        attachment = ArticleAttachment.objects.create(entry=self.radio, name="Plan", link="https://example.org")
        attachments = ArticleAttachment.objects.filter(pk=attachment.pk)
        with meanwhile(lambda: attachments.update(kind="manual")):
            answer = self.client.patch(f"/api/article-attachments/?id={attachment.pk}", {"name": "Manual"}, format="json").json()
        self.assertEqual((answer["name"], answer["kind"]), ("Manual", "manual"))
