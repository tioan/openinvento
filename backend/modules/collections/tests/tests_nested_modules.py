"""Nesting and rules together with what other modules add: kits, requests, offers, filters and photos."""

from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import EntryPhoto, InventoryEntry, Tag
from modules import public_offers
from modules.public_offers import PublicOffers

from ..groups import public_collections
from ..models import Collection, CollectionEntry, CollectionKit
from .tests_kits import CollectionKitTestCase
from .tests_public import NOT_FOUND_BODY, photo

BELOW_TOKEN = "token-of-the-collection-below"


class NestedModulesTestCase(CollectionKitTestCase):
    """The collection has drills, a box and the site kit. The one below it has a hammer with photos and the hammer kit.

    Both are public. The one below has another owner and takes no requests itself.
    """

    def setUp(self):
        super().setUp()
        self.below = self.make_collection(
            name="Below", parent=self.collection, owner=self.member, is_public=True, public_token=BELOW_TOKEN)
        self.hammer = InventoryEntry.objects.create(
            name="Hammer", inventory=self.inventory, type="article", identifier="HAMMER1", quantity=1, image=photo())
        self.further = EntryPhoto.objects.create(entry=self.hammer, image=photo(), is_public=True)
        self.hammer_item = CollectionEntry.objects.create(collection=self.below, entry=self.hammer)
        self.hammer_kit = self.make_kit("Hammer kit", (self.hammer, 1))
        self.hammer_kit_item = CollectionKit.objects.create(collection=self.below, kit_id=self.hammer_kit.pk)

    def public_url(self, path="", collection=None):
        return f"/api/collections/public/{(collection or self.collection).public_token}/{path}"

    def shown(self, collection=None):
        """The names of the entries and of the kits that visitors see."""
        response = self.visitor.get(self.public_url(collection=collection))
        self.assertEqual(response.status_code, 200, response.content)
        if collection is None:
            self.assertNotIn(BELOW_TOKEN, response.content.decode())
        data = response.json()
        return [entry["name"] for entry in data["entries"]], [kit["name"] for kit in data["kits"]]

    def wanted_below(self, start=2, end=4):
        days = {"starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat(), "quantity": 1}
        return ({**days, "entry": str(self.hammer_item.public_id)}, {**days, "kit": str(self.hammer_kit_item.public_id)})

    def addresses_below(self):
        """Everything of the entry and the kit below that has an address of its own on the page."""
        entry, kit = f"entries/{self.hammer_item.public_id}/", f"kits/{self.hammer_kit_item.public_id}/"
        return {
            "entry": [self.public_url(entry + path) for path in ("image/", f"photos/{self.further.pk}/", "busy/")],
            "kit": [self.public_url(f"{kit}busy/")],
        }

    def assert_gone(self, *kinds):
        for kind in kinds:
            for url in self.addresses_below()[kind]:
                response = self.visitor.get(url)
                self.assertEqual(response.status_code, 404, url)
                self.assertEqual(response.json(), NOT_FOUND_BODY)
            wanted = self.wanted_below()[0 if kind == "entry" else 1]
            self.assert_code(self.ask_for(wanted), 400, "collection_entry_not_found")

    def groups(self):
        return {group.name: group for group in public_collections(self.inventory.pk)}


class KitsOfMembersTests(NestedModulesTestCase):
    def kits(self, collection=None):
        data = self.as_user(self.member).get(self.url(collection or self.collection)).data
        return {kit["name"]: kit["from_collection"] and kit["from_collection"]["name"] for kit in data["kits"]}

    def test_the_collection_above_names_where_a_kit_comes_from(self):
        lowest = self.make_collection(name="Lowest", parent=self.below)
        CollectionKit.objects.create(collection=lowest, kit_id=self.make_kit("Box kit", (self.box, 1)).pk)

        self.assertEqual(self.kits(), {"Box kit": "Lowest", "Hammer kit": "Below", "Site kit": None})
        self.assertEqual(self.kits(self.below), {"Box kit": "Lowest", "Hammer kit": None})

    def test_each_kit_once_and_the_own_one_first(self):
        CollectionKit.objects.create(collection=self.below, kit_id=self.kit.pk, hidden=True)
        data = self.as_user(self.owner).get(self.url(self.collection)).data
        self.assertEqual(
            [(kit["name"], kit["from_collection"] is None, kit["hidden"]) for kit in data["kits"]],
            [("Hammer kit", False, False), ("Site kit", True, False)],
        )

    def test_members_also_see_private_and_hidden_ones(self):
        Collection.objects.filter(pk=self.below.pk).update(is_public=False)
        CollectionKit.objects.filter(pk=self.hammer_kit_item.pk).update(hidden=True)
        self.assertEqual(self.kits(), {"Hammer kit": "Below", "Site kit": None})

    def test_a_kit_from_below_is_only_removed_and_hidden_there(self):
        url = self.kits_url(f"{self.hammer_kit.pk}/")
        self.assertEqual(self.as_user(self.owner).delete(url).status_code, 404)
        self.assertEqual(self.as_user(self.owner).patch(url, {"hidden": True}, format="json").status_code, 404)
        # It can be added here too, and then belongs to both.
        response = self.as_user(self.owner).post(self.kits_url(), {"kits": [self.hammer_kit.pk]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.kits(), {"Hammer kit": None, "Site kit": None})
        self.assertEqual(self.as_user(self.owner).delete(url).status_code, 204)
        self.assertEqual(self.kits(), {"Hammer kit": "Below", "Site kit": None})


class VisitorsTests(NestedModulesTestCase):
    def test_entries_and_kits_of_a_public_collection_below(self):
        self.assertEqual(self.shown(), (["Bits", "Drill", "Hammer"], ["Hammer kit", "Site kit"]))
        kit = next(kit for kit in self.view().json()["kits"] if kit["name"] == "Hammer kit")
        # The kit names its entry by the id it has on this page.
        self.assertEqual(kit["items"], [{"name": "Hammer", "quantity": 1, "entry": str(self.hammer_item.public_id)}])

    def test_a_private_one_ends_its_branch(self):
        lowest = self.make_collection(name="Lowest", parent=self.below, is_public=True, public_token="token-lowest")
        lamp_kit = self.make_kit("Lamp kit", (self.lamp, 1))
        CollectionEntry.objects.create(collection=lowest, entry=self.lamp)
        CollectionKit.objects.create(collection=lowest, kit_id=lamp_kit.pk)
        self.set_requests(period_info="calendar")
        self.assertEqual(self.shown(), (["Bits", "Drill", "Hammer", "Lamp"], ["Hammer kit", "Lamp kit", "Site kit"]))
        self.assertEqual(self.groups()["Below"].kit_ids, {self.hammer_kit.pk, lamp_kit.pk})

        Collection.objects.filter(pk=self.below.pk).update(is_public=False)

        self.assertEqual(self.shown(), (["Bits", "Drill"], ["Site kit"]))
        self.assert_gone("entry", "kit")
        groups = self.groups()
        self.assertEqual(set(groups), {self.collection.name, "Lowest"})
        self.assertEqual(groups[self.collection.name].entry_ids, {self.drill.pk, self.box.pk})
        self.assertEqual(groups[self.collection.name].kit_ids, {self.kit.pk})
        self.assertEqual(self.shown(lowest), (["Lamp"], ["Lamp kit"]))

    def test_one_without_an_owner_counts_as_private(self):
        self.inventory.users.remove(self.member)
        self.assertEqual(self.shown(), (["Bits", "Drill"], ["Site kit"]))
        self.assertEqual(set(self.groups()), {self.collection.name})

    def test_what_is_hidden_below_stays_hidden(self):
        self.set_requests(period_info="calendar")
        CollectionEntry.objects.filter(pk=self.hammer_item.pk).update(hidden=True)
        CollectionKit.objects.filter(pk=self.hammer_kit_item.pk).update(hidden=True)
        self.assertEqual(self.shown(), (["Bits", "Drill"], ["Site kit"]))
        self.assert_gone("entry", "kit")
        self.assertEqual(self.groups()[self.collection.name].kit_ids, {self.kit.pk})

    def test_what_is_hidden_above_does_not_come_back_from_below(self):
        CollectionEntry.objects.create(collection=self.collection, entry=self.hammer, hidden=True)
        CollectionKit.objects.create(collection=self.collection, kit_id=self.hammer_kit.pk, hidden=True)
        self.set_requests(period_info="calendar")
        self.assertEqual(self.shown(), (["Bits", "Drill"], ["Site kit"]))
        self.assert_gone("entry", "kit")
        self.assertEqual(self.shown(self.below), (["Hammer"], ["Hammer kit"]))
        groups = self.groups()
        self.assertNotIn(self.hammer.pk, groups[self.collection.name].entry_ids)
        self.assertEqual(groups["Below"].entry_ids, {self.hammer.pk})

    def test_photos_have_the_link_of_the_page(self):
        entry = next(entry for entry in self.view().json()["entries"] if entry["name"] == "Hammer")
        self.assertEqual(entry["photos"], self.addresses_below()["entry"][:2])
        for url in entry["photos"]:
            for query in ("", "?small=1"):
                self.assertEqual(self.visitor.get(url + query).status_code, 200, url + query)

    def test_queries_do_not_grow_with_the_collections_below(self):
        def queries():
            with CaptureQueriesContext(connection) as captured:
                self.shown()
                self.groups()
            return len(captured)

        before = queries()
        for number in range(4):
            more = self.make_collection(
                name=f"More {number}", parent=self.below, is_public=True, public_token=f"token-more-{number}")
            CollectionEntry.objects.create(collection=more, entry=self.lamp)
            CollectionKit.objects.create(collection=more, kit_id=self.kit.pk)
        self.assertEqual(queries(), before)


class RequestsBelowTests(NestedModulesTestCase):
    def test_one_request_for_an_entry_and_a_kit_from_below(self):
        entry, kit = self.wanted_below()
        kit = {**kit, "starts_on": self.day(8).isoformat(), "ends_on": self.day(9).isoformat()}
        response = self.ask_for(entry, kit, self.wanted(self.drill))
        self.assertEqual(response.status_code, 201, response.data)

        loan_request = self.collection.loan_requests.get()
        self.assertEqual([item.entry_name for item in loan_request.items.all()], ["Hammer", "Hammer kit", "Drill"])
        self.assertFalse(self.below.loan_requests.exists())
        self.assertNotIn(BELOW_TOKEN, response.content.decode() + self.status(response.data["token"]).content.decode())

        accepted = self.as_user(self.owner).post(self.url(self.collection, f"requests/{loan_request.pk}/accept/"), {}, format="json")
        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertEqual({item["state"] for item in accepted.data["items"]}, {"accepted"})

    def test_a_request_for_one_entry_from_below(self):
        response = self.visitor.post(
            self.public_url(f"entries/{self.hammer_item.public_id}/requests/"), self.form(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.collection.loan_requests.get().items.get().entry, self.hammer)

    def test_the_settings_of_the_page_count(self):
        # The one below takes no requests itself.
        url = self.public_url(f"entries/{self.hammer_item.public_id}/requests/", self.below)
        self.assertEqual(self.visitor.post(url, self.form(), format="json").status_code, 404)
        self.set_requests(requests_enabled=False)
        Collection.objects.filter(pk=self.below.pk).update(requests_enabled=True)
        url = self.public_url(f"entries/{self.hammer_item.public_id}/requests/")
        self.assertEqual(self.visitor.post(url, self.form(), format="json").status_code, 404)

    def test_taken_days(self):
        self.set_requests(period_info="calendar")
        self.reserve(self.hammer, 2, 3)
        taken = [{"starts_on": self.day(2).isoformat(), "ends_on": self.day(3).isoformat()}]
        addresses = self.addresses_below()
        for url in (addresses["entry"][-1], *addresses["kit"]):
            self.assertEqual(self.visitor.get(url).json(), taken, url)
        for wanted in self.wanted_below():
            response = self.ask_for(wanted)
            self.assert_code(response, 409, "collection_request_period_taken")
            self.assertNotIn(BELOW_TOKEN, response.content.decode())


class OffersAndFiltersBelowTests(NestedModulesTestCase):
    def test_offers(self):
        offers = PublicOffers(
            page={"currency": "EUR"}, entries={self.hammer.pk: {"price": "5.00"}}, kits={self.hammer_kit.pk: {"price": "9.00"}})
        self.set_requests(show_offers=True)
        with patch.object(public_offers, "_registered", ("collections", lambda inventory_id: offers)):
            data = self.view().json()
        # The group on the page that sells is the opened collection, not the one below.
        self.assertEqual(data["offers"], {"currency": "EUR", "group": str(self.collection.public_id)})
        self.assertEqual({entry["name"]: entry["offer"] for entry in data["entries"]}["Hammer"], {"price": "5.00"})
        self.assertEqual({kit["name"]: kit["offer"] for kit in data["kits"]}["Hammer kit"], {"price": "9.00"})

    def test_filters_for_other_pages(self):
        group = self.groups()[self.collection.name]
        self.assertEqual(group.entry_ids, {self.drill.pk, self.box.pk, self.hammer.pk})
        self.assertEqual(group.kit_ids, {self.kit.pk, self.hammer_kit.pk})

    def test_released_tags(self):
        heavy = Tag.objects.create(name="Heavy", inventory=self.inventory)
        secret = Tag.objects.create(name="SECRET", inventory=self.inventory)
        self.hammer.tags.set([heavy, secret])
        # Released below, but not on this page.
        self.below.public_tags.add(secret)

        settings = self.as_user(self.owner).get(self.url(self.collection)).data["filter_settings"]
        self.assertEqual({tag["name"]: tag["count"] for tag in settings["choices"]["tags"]}, {"Heavy": 1, "SECRET": 1})
        response = self.as_user(self.owner).patch(
            self.url(self.collection, "public/filters/"), {"public_tags": [str(heavy.pk)]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)

        page = self.view()
        self.assertNotIn("SECRET", page.content.decode())
        entry = next(entry for entry in page.json()["entries"] if entry["name"] == "Hammer")
        self.assertEqual([tag["name"] if isinstance(tag, dict) else tag for tag in entry["tags"]], ["Heavy"])


class RemovedRuleTagTests(NestedModulesTestCase):
    """The hammer is only in the collection below by its tag."""

    def setUp(self):
        super().setUp()
        self.tag = Tag.objects.create(name="Workshop day", inventory=self.inventory)
        self.hammer.tags.add(self.tag)
        self.hammer_item.delete()
        response = self.as_user(self.member).patch(self.url(self.below), {"rule_tags": [str(self.tag.pk)]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.hammer_item = self.below.items.get(entry=self.hammer)
        self.assertFalse(self.hammer_item.manual)
        self.set_requests(period_info="calendar")

    def members_see(self):
        client = self.as_user(self.owner)
        found = {name: {entry["name"] for entry in client.get(self.url(collection)).data["entries"]}
                 for name, collection in (("page", self.collection), ("below", self.below))}
        listed = client.get(f"/api/collections/?entry={self.hammer.pk}").data
        return {name for name, names in found.items() if "Hammer" in names}, {c["name"] for c in listed if c["has_entry"]}

    def assert_there(self):
        self.assertIn("Hammer", self.shown()[0])
        self.assertEqual(self.members_see(), ({"page", "below"}, {"Below"}))
        for url in self.addresses_below()["entry"]:
            self.assertEqual(self.visitor.get(url).status_code, 200, url)
        self.assertTrue(all(self.hammer.pk in group.entry_ids for group in self.groups().values()))

    def assert_disappeared(self):
        self.assertNotIn("Hammer", self.shown()[0])
        self.assertNotIn("Hammer", self.shown(self.below)[0])
        self.assertEqual(self.members_see(), (set(), set()))
        self.assert_gone("entry")
        self.assertFalse(any(self.hammer.pk in group.entry_ids for group in self.groups().values()))
        settings = self.as_user(self.owner).get(self.url(self.collection)).data["filter_settings"]
        self.assertEqual(settings["choices"]["tags"], [])
        # The kit still names it, but no longer leads to it.
        kit = next(kit for kit in self.view().json()["kits"] if kit["name"] == "Hammer kit")
        self.assertEqual(kit["items"], [{"name": "Hammer", "quantity": 1, "entry": None}])

    def test_removed_from_the_entry(self):
        self.assert_there()
        self.hammer.tags.remove(self.tag)
        self.assert_disappeared()

    def test_removed_without_a_signal(self):
        """The row stays behind then, but counts nowhere."""
        InventoryEntry.tags.through.objects.filter(tag=self.tag).delete()
        self.assertTrue(CollectionEntry.objects.filter(pk=self.hammer_item.pk).exists())
        self.assert_disappeared()

    def test_taken_out_of_the_rule(self):
        self.as_user(self.member).patch(self.url(self.below), {"rule_tags": []}, format="json")
        self.hammer.tags.clear()
        self.assert_disappeared()
