"""Public collections on the pages of other modules, and the offers of other modules in public collections."""

from unittest.mock import patch

from modules import public_groups, public_offers
from modules.public_offers import PublicOffers

from ..groups import public_collections
from ..models import CollectionEntry, CollectionKit
from .tests_public import PublicTestCase


class PublicGroupsTests(PublicTestCase):
    def groups(self):
        return public_groups.public_groups(self.collection.inventory_id)

    def test_only_public_collections_with_an_owner_are_named(self):
        self.assertEqual(self.groups(), [])

        self.publish()
        self.make_collection(name="Private plans")
        self.assertEqual([group.name for group in self.groups()], [self.collection.name])

        self.collection.inventory.users.remove(self.owner)
        self.assertEqual(self.groups(), [])

    def test_hidden_entries_and_kits_are_left_out(self):
        self.publish()
        CollectionEntry.objects.filter(entry=self.box).update(hidden=True)
        CollectionKit.objects.create(collection=self.collection, kit_id=1)
        CollectionKit.objects.create(collection=self.collection, kit_id=2, hidden=True)

        group, = self.groups()

        self.assertEqual((group.entry_ids, group.kit_ids), ({self.drill.pk}, {1}))

    def test_the_id_survives_a_new_name_and_a_new_link_and_leads_nowhere(self):
        token = self.publish()
        group, = self.groups()
        self.assertNotIn(group.id, (token, str(self.collection.pk)))
        self.assertEqual(self.view(group.id).status_code, 404)

        client = self.as_user(self.owner)
        client.patch(self.url(self.collection), {"name": "Renamed"}, format="json")
        client.post(self.url(self.collection, "public/new-link/"))

        renamed, = self.groups()
        self.assertEqual((renamed.id, renamed.name), (group.id, "Renamed"))

    def test_nothing_while_the_module_is_disabled(self):
        self.publish()
        settings = public_groups.InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()

        self.assertEqual(self.groups(), [])

    def test_queries_do_not_grow_with_the_entries(self):
        self.publish()
        CollectionEntry.objects.filter(entry=self.box).delete()
        with self.assertNumQueries(4):
            public_collections(self.collection.inventory_id)
        CollectionEntry.objects.create(collection=self.collection, entry=self.box)
        with self.assertNumQueries(4):
            public_collections(self.collection.inventory_id)


class PublicOffersTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        self.publish()
        offers = PublicOffers(page={"currency": "EUR"}, entries={self.drill.pk: {"price": "5.00"}})
        patcher = patch.object(public_offers, "_registered", ("collections", lambda inventory_id: offers))
        patcher.start()
        self.addCleanup(patcher.stop)

    def show_offers(self, user=None, show=True):
        url = self.url(self.collection, "public/requests/")
        return self.as_user(user or self.owner).patch(url, {"show_offers": show}, format="json")

    def test_off_at_first(self):
        data = self.view().data
        self.assertIsNone(data["offers"])
        self.assertEqual([entry["offer"] for entry in data["entries"]], [None, None])

    def test_the_owner_shows_them(self):
        self.assertEqual(self.show_offers(self.member).status_code, 403)
        response = self.show_offers()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["request_settings"]["can_show_offers"])

        data = self.view().data
        self.collection.refresh_from_db()
        self.assertEqual(data["offers"], {"currency": "EUR", "group": str(self.collection.public_id)})
        self.assertEqual(
            {entry["name"]: entry["offer"] for entry in data["entries"]}, {"Drill": {"price": "5.00"}, "Bits": None},
        )

    def test_nothing_while_the_other_page_is_private(self):
        self.show_offers()
        with patch.object(public_offers, "_registered", ("collections", lambda inventory_id: None)):
            data = self.view().data
        self.assertIsNone(data["offers"])
        self.assertEqual([entry["offer"] for entry in data["entries"]], [None, None])

    def test_a_new_owner_decides_again(self):
        self.show_offers()
        self.collection.inventory.users.remove(self.owner)
        response = self.as_user(self.member).post(self.url(self.collection, "take-over/"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["request_settings"]["show_offers"])
