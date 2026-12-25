from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings, InventoryRole, InventoryRoleSettings
from account_auth.roles import change_role
from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    Barcode,
    CategoryField,
    EntryHistory,
    EntryPhoto,
    InventoryEntry,
    Label,
    Piece,
    Tag,
)
from modules.collections.models import Collection
from modules.loans.models import Loan
from modules.publicpage.models import PublicPage

from .tests_bulk import BulkTestCase


class BulkInventoryTestCase(BulkTestCase):
    """Home: Garage with Shelf, Nails and Box, which has the Screws. Workshop: Hall with a Rack."""

    def setUp(self):
        super().setUp()
        self.workshop = self.make_inventory("Workshop", self.anna)
        self.hall = self.make("Hall", "area", inventory=self.workshop)
        self.rack = self.make("Rack", "shelf", self.hall, inventory=self.workshop)
        # The default fields and categories are the same in both inventories and would only be in the way.
        CategoryField.objects.all().delete()
        ArticleCategory.objects.all().delete()

    def send(self, *entries, parent=None, **data):
        parent = str(parent.pk) if parent else None
        return self.bulk("inventory", *entries, **{"inventory": str(self.workshop.pk), "parent": parent, **data})

    def check(self, *entries, **data):
        return self.send(*entries, check_only=True, **data)

    def refuse(self, *entries, parent=None, status=409, **data):
        parent = str(parent.pk) if parent else None
        return self.refused(
            "inventory", *entries, status=status, **{"inventory": str(self.workshop.pk), "parent": parent, **data},
        )

    def where(self, *entries):
        found = InventoryEntry.objects.select_related("inventory", "parent").in_bulk([entry.pk for entry in entries])
        return [(found[entry.pk].inventory.name, str(found[entry.pk].parent or "")) for entry in entries]

    def in_both(self, model, **values):
        return tuple(model.objects.create(inventory=inventory, **values) for inventory in (self.inventory, self.workshop))

    def value(self, entry, field, value, **more):
        return ArticleFieldValue.objects.create(entry=entry, field=field, value=value, **more)

    def values(self, entry):
        rows = ArticleFieldValue.objects.filter(entry=entry.pk).order_by("field__key")
        return [(row.field, row.value, row.notify_on_date) for row in rows]


class PlacesTests(BulkInventoryTestCase):
    def test_the_contents_go_along(self):
        tin = self.make("Tin", "box", self.box)
        pins = self.make("Pins", "article", tin)
        # The screws are selected as well and stay in their box.
        body = self.send(self.box, self.screws, self.nails, parent=self.rack)
        self.assertEqual(body, {"changed": 5, "unchanged": 0})
        self.assertEqual(self.where(self.box, self.nails, self.screws, tin, pins, self.garage), [
            ("Workshop", "Rack"), ("Workshop", "Rack"), ("Workshop", "Box"), ("Workshop", "Box"), ("Workshop", "Tin"), ("Home", ""),
        ])

    def test_without_a_place(self):
        self.send(self.garage, self.screws)
        self.assertEqual(self.where(self.garage, self.shelf, self.screws), [
            ("Workshop", ""), ("Workshop", "Garage"), ("Workshop", "Box"),
        ])
        self.assertEqual(self.refuse_there(self.make("Crate", "box", self.cellar), parent=None), ["Crate"])

    def refuse_there(self, *entries, parent):
        return self.refuse(*entries, parent=parent, status=400, code="entries_not_allowed_there")

    def test_where_the_type_does_not_belong(self):
        self.assertEqual(self.refuse_there(self.cellar, self.shelf, self.nails, parent=self.rack), ["Cellar", "Shelf"])

    def test_the_place_has_to_be_in_the_new_inventory(self):
        self.refuse(self.nails, parent=self.cellar, status=400, code="invalid_parameter")

    def test_another_inventory_of_the_user(self):
        secret = self.make_inventory("Secret", self.stranger)
        for wrong in (self.inventory, secret):
            self.refuse(self.nails, inventory=str(wrong.pk), status=400, code="invalid_parameter")

    def test_the_check_changes_nothing(self):
        before = self.state()
        self.assertEqual(self.check(self.box, self.nails), {
            "count": 3, "nested": 1, "top_types": ["article", "box"], "new_tags": [], "lost": {"categories": [], "fields": []},
        })
        # The screws are in the box, so only the box needs a place.
        self.assertEqual(self.check(self.box, self.screws)["top_types"], ["box"])
        self.assertEqual(self.state(), before)

    def test_the_number_of_queries_is_fixed(self):
        old_tag, _ = self.in_both(Tag, name="Metal")
        old, _ = self.in_both(CategoryField, label="Colour", field_type="text")
        rare = CategoryField.objects.create(inventory=self.inventory, label="Rare", field_type="text")
        counts = []
        for number in (1, 10, 100):
            nuts = [self.make(f"Nut {n}", "article", self.box) for n in range(number)]
            for nut in nuts:
                nut.tags.add(old_tag)
                self.value(nut, old, "red")
                self.value(nut, rare, "x")
                PublicPage.objects.create(entry=nut)
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.send(*nuts, parent=self.rack, drop_unmatched=True)["changed"], number)
            counts.append(len(queries))
        self.assertEqual(counts[1], counts[2])
        self.assertLess(counts[1], 70)


class RolesTests(BulkInventoryTestCase):
    def test_deleting_here_and_editing_there(self):
        change_role(self.inventory, self.anna, InventoryRole.EDITOR)
        InventoryRoleSettings.objects.update_or_create(inventory=self.inventory, defaults={"editors_delete": False})
        self.assertEqual(self.refuse(self.nails, parent=self.hall, status=403, code="role_insufficient"), [])
        change_role(self.inventory, self.anna, InventoryRole.ADMIN)
        change_role(self.workshop, self.anna, InventoryRole.VIEWER)
        self.refuse(self.nails, parent=self.hall, status=403, code="role_insufficient")
        self.refuse(self.nails, check_only=True, status=403, code="role_insufficient")
        change_role(self.workshop, self.anna, InventoryRole.EDITOR)
        self.assertEqual(self.send(self.nails, parent=self.hall)["changed"], 1)


class MatchingTests(BulkInventoryTestCase):
    def lost(self, *entries, **data):
        """What the check says is lost. Without a confirmation nothing may move."""
        lost = self.check(*entries, **data)["lost"]
        if lost["categories"] or lost["fields"]:
            body = self.send(*entries, parent=self.hall, status=409, **data)
            self.assertEqual((body["code"], body["params"]["lost"]), ("entries_would_lose_values", lost))
            self.assertEqual({name for name, _ in self.where(*entries)}, {"Home"})
        return [(item["name"], item["count"]) for item in (*lost["categories"], *lost["fields"])]

    def test_a_category_of_the_same_name(self):
        tools, new_tools = self.in_both(ArticleCategory, name="Tools")
        InventoryEntry.objects.filter(pk__in=(self.box.pk, self.screws.pk)).update(category=tools, icon="Hammer")
        self.assertEqual(self.lost(self.box), [])
        self.send(self.box, parent=self.hall)
        moved = InventoryEntry.objects.get(pk=self.screws.pk)
        self.assertEqual((moved.category, moved.icon), (new_tools, "Hammer"))

    def test_capitals_and_spaces_do_not_matter(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="tools ")
        new_tools = ArticleCategory.objects.create(inventory=self.workshop, name="Tools")
        metal = Tag.objects.create(inventory=self.inventory, name="metal")
        new_metal = Tag.objects.create(inventory=self.workshop, name="Metal")
        InventoryEntry.objects.filter(pk=self.nails.pk).update(category=tools)
        self.nails.tags.add(metal)
        self.assertEqual(self.check(self.nails)["new_tags"], [])
        self.send(self.nails, parent=self.hall)
        self.assertEqual(InventoryEntry.objects.get(pk=self.nails.pk).category, new_tools)
        self.assertEqual(list(self.nails.tags.all()), [new_metal])

    def test_a_category_that_is_missing_there(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        InventoryEntry.objects.filter(pk__in=(self.box.pk, self.screws.pk, self.nails.pk)).update(category=tools)
        self.assertEqual(self.lost(self.box, self.nails), [("Tools", 3)])
        self.send(self.box, self.nails, parent=self.hall, drop_unmatched=True)
        self.assertIsNone(InventoryEntry.objects.get(pk=self.screws.pk).category)
        # Only Admins create categories, so nobody gets a new one this way.
        self.assertFalse(ArticleCategory.objects.filter(inventory=self.workshop).exists())

    def test_missing_tags_are_created(self):
        metal, new_metal = self.in_both(Tag, name="Metal")
        old = Tag.objects.create(inventory=self.inventory, name="Old", color="#112233")
        self.screws.tags.add(metal, old)
        self.nails.tags.add(old)
        self.assertEqual(self.check(self.box, self.nails)["new_tags"], ["Old"])
        self.assertEqual(Tag.objects.filter(inventory=self.workshop).count(), 1)
        self.send(self.box, self.nails, parent=self.hall)
        new_old = Tag.objects.get(inventory=self.workshop, name="Old")
        self.assertEqual(new_old.color, "#112233")
        self.assertEqual(set(self.screws.tags.all()), {new_metal, new_old})
        self.assertEqual(list(self.nails.tags.all()), [new_old])
        self.assertEqual(Tag.objects.filter(inventory=self.inventory).count(), 2)

    def test_fields_of_the_same_key_and_type(self):
        colour, new_colour = self.in_both(CategoryField, label="Colour", field_type="text")
        until, new_until = self.in_both(CategoryField, label="Until", field_type="date")
        self.value(self.screws, colour, "blue")
        self.value(self.nails, until, "2027-05-01", notify_on_date=True)
        self.assertEqual(self.lost(self.box, self.nails), [])
        self.send(self.box, self.nails, parent=self.hall)
        self.assertEqual(self.values(self.screws), [(new_colour, "blue", False)])
        self.assertEqual(self.values(self.nails), [(new_until, "2027-05-01", True)])

    def test_fields_that_do_not_fit(self):
        missing = CategoryField.objects.create(inventory=self.inventory, label="Missing", field_type="text")
        number = CategoryField.objects.create(inventory=self.inventory, label="Size", field_type="number")
        CategoryField.objects.create(inventory=self.workshop, label="Size", field_type="text")
        options = CategoryField.objects.create(
            inventory=self.inventory, label="Fit", field_type="select", options=["S", "M"],
        )
        new_options = CategoryField.objects.create(
            inventory=self.workshop, label="Fit", field_type="select", options=["S"],
        )
        self.value(self.screws, missing, "x")
        self.value(self.screws, number, 0)
        self.value(self.screws, options, "M")
        self.value(self.nails, options, "S")
        self.assertEqual(self.lost(self.box, self.nails), [("Fit", 1), ("Missing", 1), ("Size", 1)])
        self.send(self.box, self.nails, parent=self.hall, drop_unmatched=True)
        self.assertEqual(self.values(self.screws), [])
        self.assertEqual(self.values(self.nails), [(new_options, "S", False)])

    def test_an_empty_value_is_no_loss(self):
        missing = CategoryField.objects.create(inventory=self.inventory, label="Missing", field_type="text")
        self.value(self.nails, missing, "")
        self.value(self.screws, missing, None)
        self.assertEqual(self.lost(self.box, self.nails), [])
        self.send(self.box, self.nails, parent=self.hall)
        self.assertEqual(self.values(self.nails), [])

    def test_a_field_of_a_category_and_a_general_one_stand_in_for_each_other(self):
        tools, new_tools = self.in_both(ArticleCategory, name="Tools")
        InventoryEntry.objects.filter(pk=self.nails.pk).update(category=tools)
        power = CategoryField.objects.create(inventory=self.inventory, label="Power", field_type="number", category=tools)
        new_power = CategoryField.objects.create(inventory=self.workshop, label="Power", field_type="number")
        colour = CategoryField.objects.create(inventory=self.inventory, label="Colour", field_type="text")
        new_colour = CategoryField.objects.create(
            inventory=self.workshop, label="Colour", field_type="text", category=new_tools,
        )
        self.value(self.nails, power, 5)
        self.value(self.nails, colour, "red")
        # Without the category, nobody would see the field there.
        self.value(self.screws, colour, "red")
        self.assertEqual(self.lost(self.nails), [])
        self.assertEqual(self.lost(self.screws), [("Colour", 1)])
        self.send(self.nails, parent=self.hall)
        self.assertEqual(self.values(self.nails), [(new_colour, "red", False), (new_power, 5, False)])

    def test_two_values_never_go_into_one_field(self):
        tools, _ = self.in_both(ArticleCategory, name="Tools")
        InventoryEntry.objects.filter(pk=self.nails.pk).update(category=tools)
        own = CategoryField.objects.create(inventory=self.inventory, label="Colour", field_type="text", category=tools)
        general, new_general = self.in_both(CategoryField, label="Colour", field_type="text")
        self.value(self.nails, own, "red")
        self.value(self.nails, general, "blue")
        self.assertEqual(self.lost(self.nails), [("Colour", 1)])
        self.send(self.nails, parent=self.hall, drop_unmatched=True)
        self.assertEqual(self.values(self.nails), [(new_general, "blue", False)])

    def test_a_value_of_a_category_the_entry_is_not_in(self):
        """Such a value is kept but not shown, so it must not appear in a general field."""
        tools, new_tools = self.in_both(ArticleCategory, name="Tools")
        power = CategoryField.objects.create(inventory=self.inventory, label="Power", field_type="number", category=tools)
        CategoryField.objects.create(inventory=self.workshop, label="Power", field_type="number")
        self.value(self.nails, power, 5)
        self.assertEqual(self.lost(self.nails), [("Power", 1)])
        new_power = CategoryField.objects.create(
            inventory=self.workshop, label="Power", field_type="number", category=new_tools,
        )
        self.assertEqual(self.lost(self.nails), [])
        self.send(self.nails, parent=self.hall)
        self.assertEqual(self.values(self.nails), [(new_power, 5, False)])


class TakenAlongTests(BulkInventoryTestCase):
    def test_everything_else_stays_with_the_entry(self):
        before = InventoryEntry.objects.get(pk=self.screws.pk)
        Label.objects.create(entry=self.screws, code="ABCD2345")
        Barcode.objects.create(entry=self.screws, value="4006381333931")
        Piece.objects.create(entry=self.screws, serial_number="SN 1")
        EntryPhoto.objects.bulk_create([EntryPhoto(entry=self.screws, image="photos/x.png", image_small="photos/y.png")])
        self.send(self.box, parent=self.hall)
        after = InventoryEntry.objects.get(pk=self.screws.pk)
        for name in ("identifier", "name", "quantity", "description", "stock_tracking", "created_at"):
            self.assertEqual(getattr(after, name), getattr(before, name), name)
        self.assertEqual((after.label.code, after.barcodes.count(), after.pieces.count(), after.photos.count()), ("ABCD2345", 1, 1, 1))

    def test_an_identifier_that_is_taken_there(self):
        InventoryEntry.objects.filter(pk=self.screws.pk).update(identifier="SAME")
        self.make("Bolts", "article", inventory=self.workshop, identifier="SAME")
        for data in ({"check_only": True}, {}):
            body = self.send(self.box, self.nails, parent=self.hall, status=409, **data)
            self.assertEqual((body["code"], body["params"]), ("entries_identifier_taken", {
                "count": 1, "entries": [{"uuid": str(self.screws.pk), "name": "Screws"}],
                # What has to leave the selection, so that the screws stay.
                "uuids": [str(self.box.pk)],
            }))
        self.assertEqual({name for name, _ in self.where(self.box, self.nails, self.screws)}, {"Home"})

    def test_a_public_contact_page_is_switched_off(self):
        PublicPage.objects.create(entry=self.screws)
        PublicPage.objects.create(entry=self.garage)
        self.send(self.box, parent=self.hall)
        self.assertEqual([page.entry for page in PublicPage.objects.all()], [self.garage])

    def test_a_move_within_the_inventory_keeps_the_public_page(self):
        PublicPage.objects.create(entry=self.screws)
        self.bulk("move", self.screws, parent=str(self.cellar.pk))
        self.assertTrue(PublicPage.objects.exists())

    def test_collections(self):
        metal, new_metal = self.in_both(Tag, name="Metal")
        old, new = (Collection.objects.create(inventory=inventory, name="By tag") for inventory in (self.inventory, self.workshop))
        old.rule_tags.add(metal)
        new.rule_tags.add(new_metal)
        self.screws.tags.add(metal)
        self.assertEqual(old.items.current().count(), 1)
        self.send(self.box, parent=self.hall)
        self.assertEqual([collection.items.current().count() for collection in (old, new)], [0, 1])


class InUseTests(BulkInventoryTestCase):
    def setUp(self):
        super().setUp()
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["loans"]
        settings.save()

    def test_what_is_lent_never_moves(self):
        Loan.objects.create(entry=self.screws, lent_by=self.anna, quantity=1)
        for data in ({"check_only": True}, {}, {"drop_unmatched": True}):
            body = self.send(self.box, self.screws, self.nails, parent=self.hall, status=409, **data)
            self.assertEqual(body["code"], "entry_in_use_cant_move")
            self.assertEqual(body["params"]["uses"]["lent"]["entries"], [{"uuid": str(self.screws.pk), "name": "Screws"}])
            self.assertEqual(set(body["params"]["uuids"]), {str(self.box.pk), str(self.screws.pk)})
        self.assertEqual({name for name, _ in self.where(self.box, self.nails, self.screws)}, {"Home"})

    def test_what_came_back_does(self):
        Loan.objects.create(entry=self.screws, lent_by=self.anna, quantity=1, returned_at=timezone.now())
        self.send(self.box, parent=self.hall)
        self.assertEqual(self.where(self.screws), [("Workshop", "Box")])


class InventoryHistoryTests(BulkInventoryTestCase):
    def test_each_inventory_only_hears_its_own_part(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Secret tools")
        InventoryEntry.objects.filter(pk=self.screws.pk).update(category=tools)
        self.send(self.box, parent=self.hall, drop_unmatched=True)
        left = EntryHistory.objects.filter(inventory=self.inventory, kind="entry_moved", entry_name="Screws").get()
        self.assertEqual((left.changes["inventory"][0]["name"], left.changes["inventory"][1]), ("Home", None))
        arrived = EntryHistory.objects.filter(inventory=self.workshop, batch__isnull=False)
        self.assertEqual({(row.entry_name, row.kind) for row in arrived}, {("Box", "entry_moved"), ("Screws", "entry_moved")})
        self.assertNotIn("Secret tools", str([row.changes for row in arrived]))
        self.assertEqual(len({row.batch for row in EntryHistory.objects.exclude(batch=None)}), 1)
