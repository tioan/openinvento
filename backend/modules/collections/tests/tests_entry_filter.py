from inventory.models import InventoryEntry, Tag

from ..models import CollectionEntry, EditMode
from .tests import CollectionTestCase


class CollectionFilterTests(CollectionTestCase):
    def setUp(self):
        super().setUp()
        self.tools = self.make_collection()
        for entry in (self.drill, self.box):
            CollectionEntry.objects.create(collection=self.tools, entry=entry)

    def search(self, user, status=200, **params):
        response = self.as_user(user).get("/api/search/", {"inventory": "all", **params})
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def names(self, user, **params):
        return [entry["name"] for entry in self.search(user, **params)]

    def choices(self, user, inventory="all"):
        response = self.as_user(user).get("/api/search/filters/", {"inventory": str(inventory)})
        [module] = response.data["modules"]
        self.assertEqual(module["name"], "collection")
        # "In no collection" comes first, if there are any.
        self.assertEqual([choice["value"] for choice in module["choices"][:1]], ["none"] if module["choices"] else [])
        return module["choices"][1:]

    def test_articles_in_no_collection(self):
        saw = InventoryEntry.objects.create(name="Saw", inventory=self.inventory, type="article")
        found = self.names(self.member, collection="none")
        self.assertIn("Saw", found)
        self.assertNotIn("Drill", found)
        CollectionEntry.objects.create(collection=self.tools, entry=saw)
        self.assertNotIn("Saw", self.names(self.member, collection="none"))
        InventoryEntry.objects.filter(pk=saw.pk).update(inventory=self.other_inventory)
        self.assertIn("Saw", self.names(self.owner, collection="none"))

    def test_find_the_entries_of_a_collection(self):
        self.assertEqual(self.names(self.member, collection=str(self.tools.pk)), ["Bits", "Drill"])
        self.assertEqual(self.names(self.member, collection=str(self.tools.pk), q="dri"), ["Drill"])
        self.assertEqual(self.names(self.member, collection=str(self.tools.pk), type="box"), ["Bits"])
        empty = self.make_collection(name="Empty")
        self.assertEqual(self.names(self.member, collection=str(empty.pk)), [])

    def test_an_entry_moved_to_another_inventory_is_not_in_it_any_more(self):
        InventoryEntry.objects.filter(pk=self.drill.pk).update(inventory=self.other_inventory, parent=None)
        self.assertEqual(self.names(self.owner, collection=str(self.tools.pk)), ["Bits"])

    def test_a_collection_has_the_entries_of_those_below_it(self):
        saw = InventoryEntry.objects.create(name="Saw", inventory=self.inventory, type="article")
        workshop = self.make_collection(name="Workshop")
        CollectionEntry.objects.create(collection=workshop, entry=saw)
        self.tools.parent = workshop
        self.tools.save()
        small = self.make_collection(name="Small tools", parent=self.tools)
        clamp = InventoryEntry.objects.create(name="Clamp", inventory=self.inventory, type="article")
        CollectionEntry.objects.create(collection=small, entry=clamp)
        self.assertEqual(self.names(self.member, collection=str(workshop.pk)), ["Bits", "Clamp", "Drill", "Saw"])
        self.assertEqual(self.names(self.member, collection=str(self.tools.pk)), ["Bits", "Clamp", "Drill"])
        self.assertEqual(self.names(self.member, collection=str(small.pk)), ["Clamp"])

    def test_an_entry_belongs_by_the_rule_as_long_as_it_has_the_tag(self):
        saw = InventoryEntry.objects.create(name="Saw", inventory=self.inventory, type="article")
        tag = Tag.objects.create(name="Loud", inventory=self.inventory)
        saw.tags.add(tag)
        self.assertIn("Saw", self.names(self.member, collection="none"))
        self.as_user(self.owner).patch(f"/api/collections/{self.tools.pk}/", {"rule_tags": [str(tag.pk)]}, format="json")
        self.assertIn("Saw", self.names(self.member, collection=str(self.tools.pk)))
        self.assertNotIn("Saw", self.names(self.member, collection="none"))
        # Without a signal, the row of the rule stays behind but doesn't count.
        InventoryEntry.tags.through.objects.filter(inventoryentry=saw).delete()
        self.assertTrue(CollectionEntry.objects.filter(entry=saw).exists())
        self.assertNotIn("Saw", self.names(self.member, collection=str(self.tools.pk)))
        self.assertIn("Saw", self.names(self.member, collection="none"))

    def test_all_members_can_choose_every_collection(self):
        mine = self.make_collection(name="adapters", edit_mode=EditMode.OWNER)
        self.assertEqual(self.choices(self.member), [
            {"value": str(mine.pk), "name": "adapters"}, {"value": str(self.tools.pk), "name": "Power tools"},
        ])

    def test_the_inventory_is_named_where_there_are_several(self):
        other = self.make_collection(inventory=self.other_inventory)
        self.assertEqual(self.choices(self.owner), [
            {"value": str(other.pk), "name": "Power tools (Elsewhere)"},
            {"value": str(self.tools.pk), "name": "Power tools (Workshop)"},
        ])
        self.assertEqual(self.choices(self.owner, self.inventory.pk), [{"value": str(self.tools.pk), "name": "Power tools"}])

    def test_collections_of_other_inventories_stay_unknown(self):
        self.assertEqual(self.choices(self.stranger), [])
        for value in (str(self.tools.pk), "x"):
            self.assertEqual(self.search(self.stranger, status=400, collection=value)["code"], "invalid_parameter")
        # Also when the user is a member there but searches another inventory.
        self.search(self.owner, status=400, inventory=str(self.other_inventory.pk), collection=str(self.tools.pk))
