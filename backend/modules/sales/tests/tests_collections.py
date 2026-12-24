"""The filter by public collections, its link, and the offers on the public page of a collection."""

import uuid

from account_auth.models import InstanceSettings
from inventory.models import Tag
from modules.collections.models import Collection, CollectionEntry, CollectionKit

from ..models import KitOffer, Offer
from .tests_public import PublicTestCase


class CollectionsTestCase(PublicTestCase):
    """The public collection "Hardware" has the clamp, the private one the clamp and the kit."""

    def setUp(self):
        super().setUp()
        instance = InstanceSettings.get_solo()
        instance.enabled_modules = [*instance.enabled_modules, "collections"]
        instance.save()
        owner = {"inventory": self.inventory, "owner": self.member}
        self.hardware = Collection.objects.create(name="Hardware", is_public=True, public_token="h" * 22, **owner)
        self.private = Collection.objects.create(name="Private plans", public_token="p" * 22, **owner)
        for collection in (self.hardware, self.private):
            CollectionEntry.objects.create(collection=collection, entry=self.article)
        CollectionKit.objects.create(collection=self.private, kit_id=KitOffer.objects.get().kit_id)
        self.offer_id = str(Offer.objects.get().public_id)

    def names(self):
        return [collection["name"] for collection in self.seen()["collections"]]

    def collection_page(self):
        return self.visitor.get(f"/api/collections/public/{self.hardware.public_token}/").json()


class FilterTests(CollectionsTestCase):
    def test_only_public_collections_are_named(self):
        self.publish()

        self.assertEqual(
            self.seen()["collections"], [{"id": str(self.hardware.public_id), "name": "Hardware", "items": [self.offer_id]}],
        )
        body = self.view().content.decode()
        for secret in ("Private", self.private.public_id, self.private.pk, self.hardware.pk,
                       self.private.public_token, self.hardware.public_token):
            self.assertNotIn(str(secret), body)

    def test_the_answer_is_the_same_for_any_id_in_the_address(self):
        self.publish()
        everything = self.seen()
        for value in (uuid.uuid4(), self.private.public_id, self.private.pk, "nonsense"):
            response = self.visitor.get(f"/api/sales/public/{self.page_token()}/", {"collection": value})
            self.assertEqual(response.json(), everything)

    def page_token(self):
        return self.client.get(self.url()).json()["public_token"]

    def test_unpublished_ownerless_or_without_offers(self):
        self.publish()
        self.assertEqual(self.names(), ["Hardware"])

        CollectionEntry.objects.filter(collection=self.hardware).update(hidden=True)
        self.assertEqual(self.names(), [])
        CollectionEntry.objects.filter(collection=self.hardware).update(hidden=False)

        Collection.objects.filter(pk=self.hardware.pk).update(is_public=False)
        self.assertEqual(self.names(), [])
        Collection.objects.filter(pk=self.hardware.pk).update(is_public=True)

        self.inventory.users.remove(self.member)
        self.assertEqual(self.names(), [])
        self.inventory.users.add(self.member)

        self.offer(price="5", stock_number=self.article.quantity)
        self.assertEqual(self.names(), [])

    def test_a_kit_is_found_by_its_own_place_in_the_collection(self):
        self.publish()
        kit = KitOffer.objects.get()
        CollectionKit.objects.create(collection=self.hardware, kit_id=kit.kit_id)

        self.assertEqual(self.seen()["collections"][0]["items"], [self.offer_id, str(kit.public_id)])

    def test_a_collection_above_has_the_offers_of_public_ones_below(self):
        self.publish()
        kit = KitOffer.objects.get()
        owner = {"inventory": self.inventory, "owner": self.member}
        above = Collection.objects.create(name="Above", is_public=True, public_token="a" * 22, **owner)
        Collection.objects.filter(pk__in=(self.hardware.pk, self.private.pk)).update(parent=above)

        # The kit is only in the private one.
        found = {collection["name"]: collection["items"] for collection in self.seen()["collections"]}
        self.assertEqual(found, {"Above": [self.offer_id], "Hardware": [self.offer_id]})

        Collection.objects.filter(pk=self.private.pk).update(is_public=True)
        found = {collection["name"]: collection["items"] for collection in self.seen()["collections"]}
        self.assertEqual(found["Above"], [self.offer_id, str(kit.public_id)])

    def test_an_entry_without_the_tag_of_the_rule_leaves_the_filter(self):
        self.publish()
        tag = Tag.objects.create(name="Clamps", inventory=self.inventory)
        self.article.tags.add(tag)
        self.hardware.rule_tags.add(tag)
        CollectionEntry.objects.filter(collection=self.hardware).update(manual=False)
        self.assertEqual(self.names(), ["Hardware"])
        self.article.tags.through.objects.all().delete()
        self.assertEqual(self.names(), [])

    def test_the_link_survives_a_new_name(self):
        self.publish()
        before = self.seen()["collections"][0]["id"]
        Collection.objects.filter(pk=self.hardware.pk).update(name="Tools")
        self.assertEqual(self.seen()["collections"][0], {"id": before, "name": "Tools", "items": [self.offer_id]})

    def test_members_get_the_choice_only_while_the_page_is_public(self):
        self.assertEqual(self.client.get(self.url()).json()["collections"], [])
        self.publish()
        expected = [{"id": str(self.hardware.public_id), "name": "Hardware"}]
        self.assertEqual(self.client.get(self.url()).json()["collections"], expected)

    def test_no_filter_without_the_collections_module(self):
        self.publish()
        instance = InstanceSettings.get_solo()
        instance.enabled_modules.remove("collections")
        instance.save()
        self.assertEqual(self.names(), [])


class OffersOnCollectionsTests(CollectionsTestCase):
    def setUp(self):
        super().setUp()
        Collection.objects.filter(pk=self.hardware.pk).update(show_offers=True)

    def test_nothing_while_the_sales_page_is_private(self):
        page = self.collection_page()
        self.assertIsNone(page["offers"])
        self.assertIsNone(page["entries"][0]["offer"])

    def test_price_and_the_way_to_the_sales_page(self):
        token = self.publish()
        page = self.collection_page()

        self.assertEqual(page["offers"], {
            "token": token, "currency": "EUR", "takes_requests": False, "group": str(self.hardware.public_id),
        })
        # Without the text for buyers, which the owner of the sales page wrote for that page.
        self.assertEqual(page["entries"][0]["offer"], {
            "id": self.offer_id, "price": "5.00", "negotiable": False, "pieces": 8, "state": "available",
        })

    def test_the_owner_of_the_collection_decides(self):
        token = self.publish()
        Collection.objects.filter(pk=self.hardware.pk).update(show_offers=False)
        page = self.collection_page()
        self.assertIsNone(page["offers"])
        self.assertNotIn(token, str(page))

    def test_kits_have_a_price_and_what_is_only_sold_in_them_has_none(self):
        self.publish()
        self.offer(price="5", only_in_kits=True)
        kit = KitOffer.objects.get()
        CollectionKit.objects.create(collection=self.hardware, kit_id=kit.kit_id)

        page = self.collection_page()

        self.assertIsNone(page["entries"][0]["offer"])
        self.assertEqual((page["kits"][0]["offer"]["id"], page["kits"][0]["offer"]["price"]), (str(kit.public_id), "40.00"))
