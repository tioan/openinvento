from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import InventoryEntry, Tag

from ..models import Collection, CollectionEntry
from .tests import CollectionTestCase


class RuleTests(CollectionTestCase):
    def setUp(self):
        super().setUp()
        self.camping = Tag.objects.create(name="Camping", inventory=self.inventory)
        self.sharp = Tag.objects.create(name="Sharp", inventory=self.inventory)
        self.collection = self.make_collection(name="Trips")

    def set_rule(self, *tags, collection=None, user=None):
        return self.as_user(user or self.owner).patch(
            self.url(collection or self.collection), {"rule_tags": [str(tag.uuid) for tag in tags]}, format="json",
        )

    def tag(self, entry, *tags):
        """The way the web app sets tags."""
        response = self.as_user(self.member).patch(
            f"/api/entries/{entry.uuid}/", {"tags": [str(tag.uuid) for tag in tags]}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def entries(self, collection=None):
        data = self.as_user(self.member).get(self.url(collection or self.collection)).data
        return {entry["name"]: (entry["manual"], entry["through_tags"]) for entry in data["entries"]}

    def names(self, collection=None):
        return sorted(self.entries(collection))

    def make_public(self, **changes):
        Collection.objects.filter(pk=self.collection.pk).update(is_public=True, public_token="token-of-trips", **changes)

    def visitor_sees(self):
        self.client.force_authenticate(user=None)
        data = self.client.get("/api/collections/public/token-of-trips/").data
        return [entry["name"] for entry in data["entries"]]

    def test_saving_the_rule_brings_in_what_has_one_of_the_tags(self):
        self.drill.tags.add(self.camping)
        self.box.tags.add(self.sharp, self.camping)
        response = self.set_rule(self.camping, self.sharp, user=self.member)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual({tag["name"] for tag in response.data["rule_tag_details"]}, {"Camping", "Sharp"})
        self.assertEqual(self.entries(), {"Bits": (False, ["Camping", "Sharp"]), "Drill": (False, ["Camping"])})
        self.assertEqual(self.client.get("/api/collections/").data[0]["entry_count"], 2)

    def test_create_with_a_rule(self):
        self.drill.tags.add(self.camping)
        response = self.as_user(self.member).post("/api/collections/", {
            "inventory": str(self.inventory.uuid), "name": "New", "rule_tags": [str(self.camping.uuid)],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual([entry["name"] for entry in response.data["entries"]], ["Drill"])

    def test_setting_and_removing_a_tag(self):
        self.set_rule(self.camping)
        self.tag(self.drill, self.camping)
        self.assertEqual(self.names(), ["Drill"])
        self.tag(self.drill, self.sharp)
        self.assertEqual(self.names(), [])
        self.assertFalse(CollectionEntry.objects.exists())

    def test_a_copy_of_an_article_comes_in_by_the_rule_only(self):
        by_hand = self.make_collection(name="By hand")
        self.as_user(self.owner).post(self.url(by_hand, "entries/"), {"entries": [str(self.drill.uuid)]}, format="json")
        self.set_rule(self.camping)
        self.tag(self.drill, self.camping)
        response = self.client.post(f"/api/entries/{self.drill.uuid}/duplicate/", {"name": "Drill 2"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.names(), ["Drill", "Drill 2"])
        self.assertEqual(self.names(by_hand), ["Drill"])

    def test_tags_changed_from_the_side_of_the_tag(self):
        self.set_rule(self.camping)
        self.camping.entries.add(self.drill, self.box)
        self.assertEqual(self.names(), ["Bits", "Drill"])
        self.camping.entries.remove(self.box)
        self.assertEqual(self.names(), ["Drill"])
        self.camping.entries.clear()
        self.assertEqual(self.names(), [])
        self.camping.entries.add(self.drill)
        self.drill.tags.clear()
        self.assertEqual(self.names(), [])

    def test_only_articles_and_boxes(self):
        self.shelf.tags.add(self.camping)
        self.set_rule(self.camping)
        self.area.tags.add(self.camping)
        self.assertFalse(CollectionEntry.objects.exists())

    def test_a_row_without_its_tag_does_not_count(self):
        """Also when the tag went away without a signal."""
        self.set_rule(self.camping)
        self.drill.tags.add(self.camping)
        self.make_public()
        InventoryEntry.tags.through.objects.all().delete()
        self.assertTrue(CollectionEntry.objects.exists())
        self.assertEqual(self.names(), [])
        self.assertEqual(self.visitor_sees(), [])

    def test_deleting_the_tag(self):
        self.set_rule(self.camping, self.sharp)
        self.drill.tags.add(self.camping)
        self.box.tags.add(self.camping, self.sharp)
        self.camping.delete()
        self.assertEqual(self.names(), ["Bits"])
        self.assertEqual(CollectionEntry.objects.count(), 1)

    def test_taking_a_tag_out_of_the_rule(self):
        self.drill.tags.add(self.camping)
        self.box.tags.add(self.sharp)
        self.set_rule(self.camping, self.sharp)
        self.set_rule(self.sharp)
        self.assertEqual(self.names(), ["Bits"])
        self.set_rule()
        self.assertEqual(self.names(), [])

    def test_other_changes_keep_the_rule(self):
        self.set_rule(self.camping)
        response = self.as_user(self.owner).patch(self.url(self.collection), {"name": "Tours"}, format="json")
        self.assertEqual(response.data["rule_tags"], [self.camping.pk])

    def test_an_entry_added_by_hand_stays_without_the_tag(self):
        self.set_rule(self.camping)
        self.drill.tags.add(self.camping)
        self.as_user(self.member).post(self.url(self.collection, "entries/"), {"entries": [str(self.drill.uuid)]}, format="json")
        self.assertEqual(self.entries(), {"Drill": (True, ["Camping"])})
        self.tag(self.drill)
        self.assertEqual(self.entries(), {"Drill": (True, [])})

    def test_removing(self):
        self.set_rule(self.camping)
        self.drill.tags.add(self.camping)
        CollectionEntry.objects.create(collection=self.collection, entry=self.box)
        address = self.url(self.collection, f"entries/{self.drill.uuid}/")
        # Only there by the rule.
        self.assert_code(self.as_user(self.member).delete(address), 409, "collection_entry_by_rule")
        # Added by hand as well: stays by the rule.
        CollectionEntry.objects.filter(entry=self.drill).update(manual=True)
        self.assertEqual(self.client.delete(address).status_code, 204)
        self.assertEqual(self.entries(), {"Bits": (True, []), "Drill": (False, ["Camping"])})
        self.assertEqual(self.client.delete(self.url(self.collection, f"entries/{self.box.uuid}/")).status_code, 204)
        self.assertEqual(self.names(), ["Drill"])
        self.assertEqual(self.client.delete(self.url(self.collection, f"entries/{self.box.uuid}/")).status_code, 404)

    def test_shared_mode_publishes_at_once(self):
        self.make_public()
        self.set_rule(self.camping)
        self.tag(self.drill, self.camping)
        self.assertEqual(self.visitor_sees(), ["Drill"])

    def test_owner_mode_hides_until_the_owner_shows_it(self):
        self.box.tags.add(self.camping)
        self.make_public(edit_mode="owner")
        self.set_rule(self.camping)
        # The owner saw this one when saving the rule.
        self.assertEqual(self.visitor_sees(), ["Bits"])
        self.tag(self.drill, self.camping)
        self.assertEqual(self.names(), ["Bits", "Drill"])
        self.assertEqual(self.visitor_sees(), ["Bits"])
        response = self.as_user(self.owner).patch(
            self.url(self.collection, f"entries/{self.drill.uuid}/"), {"hidden": False}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.visitor_sees(), ["Bits", "Drill"])

    def test_owner_mode_hides_again_after_the_tag_was_gone(self):
        self.drill.tags.add(self.camping)
        self.make_public(edit_mode="owner")
        self.set_rule(self.camping)
        # Taken away without a signal, so the old, visible row is still there.
        InventoryEntry.tags.through.objects.all().delete()
        self.tag(self.drill, self.camping)
        self.assertEqual(self.names(), ["Drill"])
        self.assertEqual(self.visitor_sees(), [])

    def test_a_hidden_entry_stays_hidden_in_the_collection_above(self):
        above = self.make_collection(name="Above", is_public=True, public_token="token-of-above")
        self.make_public(edit_mode="owner", parent=above)
        self.set_rule(self.camping)
        self.tag(self.drill, self.camping)
        self.assertEqual(self.names(above), ["Drill"])
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get("/api/collections/public/token-of-above/").data["entries"], [])

    def test_who_may_change_the_rule(self):
        self.make_public(edit_mode="owner")
        self.assert_code(self.set_rule(self.camping, user=self.member), 403, "collection_read_only")
        self.assertEqual(self.set_rule(self.camping, user=self.stranger).status_code, 404)

    def test_tags_of_other_inventories(self):
        foreign = Tag.objects.create(name="Foreign", inventory=self.other_inventory)
        self.assert_code(self.set_rule(foreign), 400, "collection_tag_wrong_inventory")
        self.assertEqual(self.set_rule(foreign, user=self.member).status_code, 400)
        response = self.as_user(self.owner).post("/api/collections/", {
            "inventory": str(self.inventory.uuid), "name": "New", "rule_tags": [str(foreign.uuid)],
        }, format="json")
        self.assert_code(response, 400, "collection_tag_wrong_inventory")

    def test_an_entry_in_another_inventory_never_matches(self):
        self.set_rule(self.camping)
        self.drill.tags.add(self.camping)
        self.drill.inventory = self.other_inventory
        self.drill.parent = None
        self.drill.save()
        self.assertEqual(self.names(), [])
        self.foreign.tags.add(self.camping)
        self.assertEqual(self.names(), [])

    def test_an_entry_that_comes_back_with_its_tag_matches_again(self):
        """Moved on its own, an entry keeps its tags. Its old row is gone, so it comes in like a newly tagged one."""
        self.set_rule(self.camping)
        self.drill.tags.add(self.camping)
        CollectionEntry.objects.filter(entry=self.drill).update(hidden=True)
        client = self.as_user(self.owner)
        entry_url = f"/api/entries/{self.drill.uuid}/"
        moved = client.patch(entry_url, {"inventory": str(self.other_inventory.uuid), "parent": None}, format="json")
        self.assertEqual(moved.status_code, 200, moved.data)
        self.assertFalse(CollectionEntry.objects.filter(entry=self.drill).exists())
        back = client.patch(entry_url, {"inventory": str(self.inventory.uuid)}, format="json")
        self.assertEqual(back.status_code, 200, back.data)
        self.assertEqual(self.entries(), {"Drill": (False, ["Camping"])})
        self.assertFalse(CollectionEntry.objects.get(entry=self.drill).hidden)

    def test_the_list_for_an_entry(self):
        by_hand = self.make_collection(name="By hand")
        CollectionEntry.objects.create(collection=by_hand, entry=self.drill)
        self.make_collection(name="Without")
        self.set_rule(self.camping)
        self.drill.tags.add(self.camping)

        def shown():
            data = self.as_user(self.member).get(f"/api/collections/?entry={self.drill.uuid}").data
            return {c["name"]: (c["has_entry"], c["has_entry_by_rule"]) for c in data}

        self.assertEqual(shown(), {"By hand": (True, False), "Trips": (True, True), "Without": (False, False)})
        InventoryEntry.tags.through.objects.all().delete()
        self.assertEqual(shown()["Trips"], (False, False))

    def test_the_number_of_queries_does_not_grow(self):
        def queries(address):
            with CaptureQueriesContext(connection) as captured:
                self.as_user(self.owner).get(address)
            return len(captured)

        self.set_rule(self.camping)
        self.drill.tags.add(self.camping)
        before = queries("/api/collections/"), queries(self.url(self.collection))
        for number in range(4):
            self.set_rule(self.camping, self.sharp, collection=self.make_collection(name=f"More {number}"))
            InventoryEntry.objects.create(name=f"Tent {number}", inventory=self.inventory, type="article").tags.add(self.camping)
        self.assertEqual((queries("/api/collections/"), queries(self.url(self.collection))), before)

    def test_tagging_many_entries_at_once_follows_the_rule(self):
        self.set_rule(self.camping)
        tent, stove = (InventoryEntry.objects.create(name=name, inventory=self.inventory, type="article") for name in ("Tent", "Stove"))
        data = {"entries": [str(tent.pk), str(stove.pk)]}
        client = self.as_user(self.member)
        for changes, names in (({"add": [str(self.camping.pk)]}, ["Stove", "Tent"]), ({"remove": [str(self.camping.pk)]}, [])):
            response = client.post("/api/entries/bulk/tags/", {**data, **changes}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(self.names(), names)

    def test_taking_out_many_entries_at_once(self):
        tent, stove, lamp = (
            InventoryEntry.objects.create(name=name, inventory=self.inventory, type="article") for name in ("Tent", "Stove", "Lamp")
        )
        ids = {"entries": [str(entry.pk) for entry in (tent, stove, lamp)]}
        client = self.as_user(self.owner)
        client.post(self.url(self.collection, "entries/"), {"entries": ids["entries"][:2]}, format="json")
        response = client.post(self.url(self.collection, "entries/remove/"), ids, format="json")
        self.assertEqual((response.status_code, response.data), (200, {"changed": 2, "unchanged": 1}))
        self.assertEqual(self.names(), [])

        # One that is there by the rule keeps all of them there.
        client.post(self.url(self.collection, "entries/"), {"entries": ids["entries"][:1]}, format="json")
        self.set_rule(self.camping)
        stove.tags.add(self.camping)
        response = self.as_user(self.owner).post(self.url(self.collection, "entries/remove/"), ids, format="json")
        self.assert_code(response, 409, "collection_entries_by_rule")
        self.assertEqual(response.data["params"]["entries"], [{"uuid": str(stove.pk), "name": "Stove"}])
        self.assertEqual(self.names(), ["Stove", "Tent"])
