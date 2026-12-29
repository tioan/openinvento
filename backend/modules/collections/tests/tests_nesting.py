from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import InventoryEntry

from ..models import Collection, CollectionEntry
from ..tree import MAX_LEVELS, CollectionTree
from .tests import CollectionTestCase
from .tests_public import PublicTestCase


class NestingTestMixin:
    def add(self, collection, *entries, **kwargs):
        for entry in entries:
            CollectionEntry.objects.create(collection=collection, entry=entry, **kwargs)

    def move(self, collection, parent, user=None):
        return self.as_user(user or self.owner).patch(
            self.url(collection), {"parent": str(parent.uuid) if parent else None}, format="json",
        )


class NestingTests(NestingTestMixin, CollectionTestCase):
    def setUp(self):
        super().setUp()
        self.tools = self.make_collection(name="Tools")
        self.power = self.make_collection(name="Power tools")

    def test_create_below_another_one(self):
        response = self.as_user(self.member).post("/api/collections/", {
            "inventory": str(self.inventory.uuid), "name": "Hand tools", "parent": str(self.tools.uuid),
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["path"], [{"uuid": str(self.tools.uuid), "name": "Tools"}])

    def test_move_and_take_out(self):
        response = self.move(self.power, self.tools)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["parent"], self.tools.uuid)
        response = self.move(self.power, None)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["parent"])
        self.assertEqual(response.data["path"], [])

    def test_parent_shows_the_entries_of_all_levels_once(self):
        saws = self.make_collection(name="Saws", parent=self.power)
        self.move(self.power, self.tools)
        saw = InventoryEntry.objects.create(name="Jigsaw", inventory=self.inventory, type="article")
        self.add(self.tools, self.drill)
        self.add(self.power, self.drill, self.box)
        self.add(saws, saw, self.box)

        data = self.as_user(self.member).get(self.url(self.tools)).data
        shown = {entry["name"]: entry["from_collection"] and entry["from_collection"]["name"] for entry in data["entries"]}
        self.assertEqual(shown, {"Bits": "Power tools", "Drill": None, "Jigsaw": "Saws"})
        self.assertEqual(len(data["entries"]), 3)
        self.assertEqual(data["entry_count"], 3)
        counts = {c["name"]: c["entry_count"] for c in self.client.get("/api/collections/").data}
        self.assertEqual(counts, {"Tools": 3, "Power tools": 3, "Saws": 2})

    def test_entries_moved_to_another_inventory_drop_out_of_the_parent(self):
        self.move(self.power, self.tools)
        self.add(self.power, self.drill)
        self.drill.inventory = self.other_inventory
        self.drill.parent = None
        self.drill.save()
        self.assertEqual(self.as_user(self.owner).get(self.url(self.tools)).data["entries"], [])

    def test_no_loops(self):
        self.move(self.power, self.tools)
        self.assert_code(self.move(self.tools, self.tools), 400, "collection_parent_loop")
        self.assert_code(self.move(self.tools, self.power), 400, "collection_parent_loop")

    def test_a_loop_in_the_data_does_not_hang(self):
        Collection.objects.filter(pk=self.tools.pk).update(parent=self.power)
        Collection.objects.filter(pk=self.power.pk).update(parent=self.tools)
        self.add(self.power, self.drill)
        data = self.as_user(self.owner).get(self.url(self.tools)).data
        self.assertEqual([entry["name"] for entry in data["entries"]], ["Drill"])
        self.assertEqual(CollectionTree([self.inventory.pk]).descendants(self.tools.pk), [self.power.pk])

    def test_at_most_five_levels_with_what_is_below(self):
        chain = [self.tools]
        for level in range(1, MAX_LEVELS):
            chain.append(self.make_collection(name=f"Level {level}", parent=chain[-1]))
        self.assert_code(self.move(self.power, chain[-1]), 400, "collection_too_deep")
        self.assertEqual(self.move(self.power, chain[-2]).status_code, 200)
        # A whole branch counts with all its levels.
        branch = self.make_collection(name="Branch")
        self.make_collection(name="Leaf", parent=branch)
        self.assert_code(self.move(branch, chain[-2]), 400, "collection_too_deep")
        self.assertEqual(self.move(branch, chain[-3]).status_code, 200)

    def test_parent_must_be_in_the_same_inventory_and_accessible(self):
        elsewhere = self.make_collection(name="Elsewhere", inventory=self.other_inventory)
        self.assert_code(self.move(self.power, elsewhere), 400, "collection_parent_wrong_inventory")
        self.assertEqual(self.move(self.power, elsewhere, self.member).status_code, 400)
        self.power.refresh_from_db()
        self.assertIsNone(self.power.parent)

    def test_moving_needs_the_right_to_edit_both(self):
        locked = self.make_collection(name="Locked", edit_mode="owner")
        self.assert_code(self.move(self.power, locked, self.member), 403, "collection_parent_read_only")
        self.assert_code(self.move(locked, self.tools, self.member), 403, "collection_read_only")
        self.assertEqual(self.move(self.power, locked).status_code, 200)

    def test_who_edits_the_parent_can_take_a_collection_out(self):
        locked = self.make_collection(name="Locked", edit_mode="owner", parent=self.tools)
        response = self.as_user(self.member).patch(self.url(locked), {"parent": None, "name": "Mine"}, format="json")
        self.assert_code(response, 403, "collection_read_only")
        self.assertEqual(self.move(locked, None, self.member).status_code, 200)
        locked.refresh_from_db()
        self.assertEqual((locked.parent, locked.name), (None, "Locked"))

    def test_other_changes_keep_the_parent(self):
        self.move(self.power, self.tools)
        response = self.as_user(self.owner).patch(self.url(self.power), {"name": "Loud tools"}, format="json")
        self.assertEqual(response.data["parent"], self.tools.uuid)

    def test_deleting_the_parent_keeps_the_collections_below(self):
        self.move(self.power, self.tools)
        self.assertEqual(self.as_user(self.owner).delete(self.url(self.tools)).status_code, 204)
        self.power.refresh_from_db()
        self.assertIsNone(self.power.parent)

    def test_the_list_takes_the_same_number_of_queries_for_more_collections(self):
        def queries():
            with CaptureQueriesContext(connection, ) as captured:
                self.as_user(self.owner).get("/api/collections/")
            return len(captured)

        self.add(self.power, self.drill)
        before = queries()
        for number in range(5):
            self.add(self.make_collection(name=f"More {number}", parent=self.power), self.box)
        self.assertEqual(queries(), before)


class PublicNestingTests(NestingTestMixin, PublicTestCase):
    """A public collection shows visitors the collections below it that are public themselves."""

    def make_public(self, **kwargs):
        collection = self.make_collection(**kwargs)
        collection.is_public = True
        collection.public_token = f"token-of-{collection.name}"
        collection.save()
        return collection

    def setUp(self):
        super().setUp()
        self.top = self.make_public(name="Top")
        self.below = self.make_public(name="Below", parent=self.top, owner=self.member)
        self.hammer = InventoryEntry.objects.create(name="Hammer", inventory=self.inventory, type="article")
        self.add(self.below, self.hammer)

    def names(self, collection=None):
        self.client.force_authenticate(user=None)
        response = self.client.get(f"/api/collections/public/{(collection or self.top).public_token}/")
        self.assertEqual(response.status_code, 200, response.data)
        return [entry["name"] for entry in response.data["entries"]]

    def test_shows_the_entries_of_public_collections_below(self):
        self.assertEqual(self.names(), ["Hammer"])

    def test_never_shows_a_private_collection_below(self):
        Collection.objects.filter(pk=self.below.pk).update(is_public=False)
        self.assertEqual(self.names(), [])

    def test_a_private_collection_ends_the_branch(self):
        saws = self.make_public(name="Saws", parent=self.below)
        self.add(saws, self.box)
        self.assertEqual(self.names(), ["Bits", "Hammer"])
        Collection.objects.filter(pk=self.below.pk).update(is_public=False)
        self.assertEqual(self.names(), [])
        self.assertEqual(self.names(saws), ["Bits"])

    def test_a_collection_below_without_an_owner_is_private(self):
        self.inventory.users.remove(self.member)
        self.assertEqual(self.names(), [])

    def test_hidden_below_or_in_the_collection_itself(self):
        CollectionEntry.objects.filter(collection=self.below).update(hidden=True)
        self.assertEqual(self.names(), [])
        CollectionEntry.objects.filter(collection=self.below).update(hidden=False)
        self.add(self.top, self.hammer, hidden=True)
        self.assertEqual(self.names(), [])
        self.assertEqual(self.names(self.below), ["Hammer"])

    def test_images_come_through_the_link_of_the_page(self):
        self.hammer.image = self.drill.image
        self.hammer.save()
        self.client.force_authenticate(user=None)
        data = self.client.get(f"/api/collections/public/{self.top.public_token}/").data
        address = data["entries"][0]["photos"][0]
        self.assertIn(self.top.public_token, address)
        # The visitors of the page don't get to know the link of the collection below.
        self.assertNotIn(self.below.public_token, str(data))
        self.assertEqual(self.client.get(address).status_code, 200)
        Collection.objects.filter(pk=self.below.pk).update(is_public=False)
        self.assertEqual(self.client.get(address).status_code, 404)
