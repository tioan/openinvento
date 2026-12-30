import tempfile
from io import BytesIO
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from inventory.models import EntryPhoto, InventoryEntry
from inventory.public_images import MAX_PUBLIC_IMAGE_SIZE, SMALL_IMAGE_SIZE
from modules.collections.tests.tests_public import photo_with_location
from modules.loans.models import Loan
from test_support import CREDENTIAL

from ..models import KitOffer, Offer, Sale, SalesSettings
from .tests_kits import KitTestCase


class PublicTestCase(KitTestCase):
    """The clamp costs 5 € and the kit 40 €; the saw isn't for sale on its own."""

    def setUp(self):
        super().setUp()
        cache.clear()  # throttle counters
        self.member = CustomUser.objects.create_user(username="member", password=CREDENTIAL)
        self.inventory.users.add(self.member)
        self.visitor = APIClient()
        self.offer(price="5", stock_number=2, note="Hardly used")
        self.offer_kit()

    def url(self, path=""):
        return f"/api/sales/inventories/{self.inventory.pk}/{path}"

    def as_user(self, user):
        self.client.force_authenticate(user)
        return self.client

    def publish(self):
        response = self.client.put(self.url("public/"))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["public_token"]

    def view(self, token=None):
        return self.visitor.get(f"/api/sales/public/{token or SalesSettings.objects.get().public_token}/")

    def seen(self):
        response = self.view()
        self.assertEqual(response.status_code, 200)
        return response.json()

    def names(self):
        page = self.seen()
        return [item["name"] for item in page["offers"]], [item["name"] for item in page["kits"]]


class PublicPageTests(PublicTestCase):
    def test_visitors_see_exactly_these_fields(self):
        self.client.patch(self.url(), {"description": "Pick up in the yard"}, format="json")
        self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 1, "note": "SECRET"}, format="json")
        self.publish()
        offer, kit = Offer.objects.get(), KitOffer.objects.get()
        self.assertEqual(self.seen(), {
            "description": "Pick up in the yard",
            "currency": "EUR",
            "photo_cache_days": 7,
            "counts_views": False,
            "offers": [{
                "id": str(offer.public_id), "name": "Clamp", "photos": [], "price": "5.00", "negotiable": False,
                "note": "Hardly used", "only_in_kits": False, "pieces": 7, "state": "available",
                "kits": [{"id": str(kit.public_id), "name": "Bench"}], "manufacturer": None, "category": None, "tags": [],
                "area": None,
            }],
            "kits": [{
                "id": str(kit.public_id), "name": "Bench", "price": "40.00", "negotiable": False, "note": "", "pieces": 3,
                "state": "available", "items": [
                    {"name": "Clamp", "quantity": 2, "offer": str(offer.public_id)},
                    {"name": "Saw", "quantity": 1, "offer": None},
                ],
            }],
            "collections": [],
            "requests": None,
            "areas": [],
        })
        body = self.view().content.decode()
        for secret in ("SECRET", "seller", str(self.article.pk), str(self.inventory.pk), "Workshop"):
            self.assertNotIn(secret, body)

    def test_the_answer_is_not_stored_or_indexed(self):
        self.publish()
        response = self.view()
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["X-Robots-Tag"], "noindex")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")

    def test_unknown_private_and_disabled_are_not_found(self):
        token = self.publish()
        unknown = self.view("unknown")
        self.client.delete(self.url("public/"))
        private = self.view(token)
        self.publish()
        self.assertEqual(self.view(token).status_code, 200)
        InstanceSettings.objects.update(enabled_modules=["loans"])
        self.assertEqual(self.view(token).status_code, 404)
        for response in (unknown, private):
            self.assertEqual((response.status_code, response.json()["code"]), (404, "not_found"))

    def test_only_what_can_be_bought_is_shown(self):
        self.publish()
        self.assertEqual(self.names(), (["Clamp"], ["Bench"]))
        # Only the kept pieces are left.
        self.set_quantity(2)
        self.assertEqual(self.names(), ([], []))
        self.set_quantity(10)
        self.client.delete(self.kit_url())
        self.assertEqual(self.names(), (["Clamp"], []))
        self.assertEqual(self.seen()["offers"][0]["kits"], [])
        self.sell(8)
        self.assertEqual(self.names(), ([], []))

    def test_other_kits_are_never_named(self):
        self.make_kit("Secret kit", (self.article, 1))
        self.publish()
        self.assertNotIn("Secret kit", self.view().content.decode())

    def test_an_article_that_is_only_sold_in_a_kit(self):
        self.offer(price="5", only_in_kits=True)
        self.publish()
        [offer] = self.seen()["offers"]
        self.assertEqual((offer["only_in_kits"], offer["price"], len(offer["kits"])), (True, None, 1))
        self.client.delete(self.kit_url())
        self.assertEqual(self.names(), ([], []))

    def test_an_article_in_another_inventory_is_gone(self):
        self.publish()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.assertEqual(self.names(), ([], ["Bench"]))
        self.assertNotIn("Clamp", self.view().content.decode())

    def test_states(self):
        self.publish()

        def states():
            page = self.seen()
            return page["offers"][0]["state"], page["offers"][0]["pieces"], page["kits"][0]["state"], page["kits"][0]["pieces"]

        self.assertEqual(states(), ("available", 8, "available", 3))
        loan = Loan.objects.create(entry=self.article, lent_by=self.user, quantity=10)
        self.assertEqual(states(), ("lent_out", 8, "lent_out", 3))
        loan.delete()
        held = self.hold_kit(3).json()["id"]
        self.assertEqual(states(), ("available", 2, "reserved", 3))
        self.client.delete(f"/api/sales/holds/{held}/")
        self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 8}, format="json")
        self.assertEqual(states(), ("reserved", 8, "reserved", 3))

    def test_nothing_about_kits_while_loans_are_disabled(self):
        self.publish()
        InstanceSettings.objects.update(enabled_modules=["sales"])
        self.assertEqual(self.names(), (["Clamp"], []))

    def test_the_number_of_queries_does_not_depend_on_the_offers(self):
        self.publish()
        with CaptureQueriesContext(connection) as queries:
            self.view()
        count = len(queries)
        for name in ("One", "Two"):
            self.offer(entry=InventoryEntry.objects.create(name=name, inventory=self.inventory, type="article"))
        with self.assertNumQueries(count):
            self.assertEqual(len(self.seen()["offers"]), 3)


class PhotoTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.article.image.save("photo.jpg", photo_with_location(), save=False)
        InventoryEntry.objects.filter(pk=self.article.pk).update(image=self.article.image.name)

    def test_photos_of_what_is_only_sold_in_a_kit(self):
        self.offer(price="5", only_in_kits=True)
        self.publish()
        url = self.seen()["offers"][0]["photos"][0]
        self.assertEqual(self.visitor.get(url).status_code, 200)
        # Visitors don't see the article any more without the kit.
        self.client.delete(self.kit_url())
        self.assertEqual(self.visitor.get(url).status_code, 404)

    def add_photo(self, **fields):
        return EntryPhoto.objects.create(entry=self.article, image=photo_with_location(), **fields)

    def test_further_photos_only_while_members_show_them(self):
        hidden, shown = self.add_photo(position=0), self.add_photo(position=1, is_public=True)
        self.publish()
        main, url = self.seen()["offers"][0]["photos"]

        self.assertTrue(url.endswith(f"/photos/{shown.pk}/"))
        # Neither the article nor the stored file can be found with it.
        for private in (self.article.pk, *(part for photo in (hidden, shown) for part in (photo.image.name, photo.image_small.name))):
            self.assertNotIn(str(private), str(self.seen()))
        response = self.visitor.get(url)
        self.assertEqual((response.status_code, response["Cache-Control"]), (200, "private, no-store"))
        self.assertNotIn("Content-Disposition", response)
        self.assertNotIn(b"SECRET", response.content)
        self.assertEqual(self.visitor.get(url.replace(str(shown.pk), str(hidden.pk))).status_code, 404)

        self.article.photos.update(is_public=False)
        self.assertEqual(self.seen()["offers"][0]["photos"], [main])
        self.assertEqual(self.visitor.get(url).status_code, 404)

    def test_photo_of_another_article_is_not_found(self):
        other = InventoryEntry.objects.create(name="Lamp", inventory=self.inventory, type="article")
        photo = EntryPhoto.objects.create(entry=other, image=photo_with_location(), is_public=True)
        shown = self.add_photo(is_public=True)
        self.publish()
        url = self.seen()["offers"][0]["photos"][1]

        self.assertEqual(self.visitor.get(url.replace(str(shown.pk), str(photo.pk))).status_code, 404)

    def test_further_photos_go_with_the_offer(self):
        self.add_photo(is_public=True)
        self.publish()
        url = self.seen()["offers"][0]["photos"][1]
        self.client.delete(f"/api/sales/entries/{self.article.pk}/")

        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertEqual(self.article.photos.count(), 1)

    def test_cards_get_a_small_version(self):
        self.article.image = photo_with_location()
        self.article.save()
        self.add_photo(is_public=True)
        self.publish()

        for url in self.seen()["offers"][0]["photos"]:
            sizes = []
            for query in ({}, {"small": "1"}):
                with Image.open(BytesIO(self.visitor.get(url, query).content)) as image:
                    sizes.append(max(image.size))
            self.assertLessEqual(sizes[0], MAX_PUBLIC_IMAGE_SIZE)
            self.assertLessEqual(sizes[1], SMALL_IMAGE_SIZE)

    def test_a_new_image_gets_a_new_address(self):
        self.article.image = photo_with_location()
        self.article.save()
        self.publish()
        before = self.seen()["offers"][0]["photos"]
        self.assertEqual(self.seen()["offers"][0]["photos"], before)
        self.article.image = photo_with_location()
        self.article.save()
        after = self.seen()["offers"][0]["photos"]
        self.assertNotEqual(after, before)
        self.assertNotIn(self.article.image.name.rsplit("/")[-1].split(".")[0], after[0])
        self.assertEqual(self.visitor.get(after[0]).status_code, 200)

    def test_browser_keeps_photos_only_if_the_visitor_wants_it(self):
        self.add_photo(is_public=True)
        self.publish()

        urls = self.seen()["offers"][0]["photos"]
        for url in urls:
            self.assertEqual(self.visitor.get(url, {"keep": "1"})["Cache-Control"], "private, max-age=604800")
            self.assertEqual(self.visitor.get(url, {"keep": "0"})["Cache-Control"], "private, no-store")
        self.client.delete(self.url("public/"))
        self.assertEqual(self.visitor.get(urls[0], {"keep": "1"})["Cache-Control"], "private, no-store")

    def test_no_photo_once_everything_is_kept(self):
        self.publish()
        url = self.seen()["offers"][0]["photos"][0]
        self.offer(price="5", stock_number=self.article.quantity)
        self.assertEqual(self.visitor.get(url).status_code, 404)

    def test_photos_lose_their_metadata_and_go_with_the_offer(self):
        self.publish()
        url = self.seen()["offers"][0]["photos"][0]
        response = self.visitor.get(url)
        self.assertEqual((response.status_code, response["Content-Type"]), (200, "image/jpeg"))
        self.assertNotIn(b"SECRET", response.content)
        self.assertNotIn(b"Exif", response.content)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        old = str(Offer.objects.get().public_id)
        self.assertEqual(self.visitor.get(url.replace(old, str(KitOffer.objects.get().public_id))).status_code, 404)
        self.client.delete(self.url("public/"))
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.publish()
        self.client.delete(f"/api/sales/entries/{self.article.pk}/")
        self.assertEqual(self.visitor.get(url).status_code, 404)


class OwnerTests(PublicTestCase):
    def settings(self, user=None):
        return self.as_user(user or self.user).get(self.url()).json()

    def test_whoever_publishes_first_is_the_owner(self):
        before = self.settings(self.member)
        self.assertEqual((before["owner"], before["is_public"], before["public_token"]), (None, False, None))
        self.assertEqual(before["permissions"], {
            "is_owner": False, "can_manage": True, "can_offer": True, "can_take_over": False,
            "can_decide": False,
        })
        self.as_user(self.user)
        token = self.publish()
        self.assertEqual(self.settings()["owner"]["uuid"], str(self.user.uuid))
        seen = self.settings(self.member)
        self.assertEqual((seen["is_public"], seen["public_token"]), (True, token))
        self.assertEqual(seen["permissions"], {
            "is_owner": False, "can_manage": False, "can_offer": False, "can_take_over": False,
            "can_decide": False,
        })
        for method, path in (("patch", ""), ("put", "public/"), ("delete", "public/"), ("post", "public/new-link/"), ("post", "transfer/")):
            with self.subTest(method=method, path=path):
                self.assertError(getattr(self.client, method)(self.url(path), {}, format="json"), 403, "sales_owner_only")
        self.assertError(self.client.post(self.url("take-over/")), 409, "sales_has_owner")
        self.as_user(self.user).delete(self.url("public/"))
        self.assertIsNone(self.settings(self.member)["public_token"])

    def test_an_owner_action_needs_an_owner(self):
        self.assertError(self.client.post(self.url("public/new-link/")), 403, "sales_owner_only")

    def test_a_page_that_was_never_public_cannot_be_taken_over(self):
        self.assertError(self.client.post(self.url("take-over/"), {}, format="json"), 409, "sales_has_owner")
        self.assertIsNone(SalesSettings.objects.get().owner)

    def test_members_offer_and_sell_only_if_the_owner_allows_it(self):
        hold = self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 1}, format="json").json()["id"]
        sale = self.sell().json()["id"]
        self.publish()
        self.as_user(self.member)
        entry = f"/api/sales/entries/{self.article.pk}/"
        data = {"quantity": 1, "price": "1"}
        requests = (
            ("put", entry), ("delete", entry), ("post", f"{entry}sell/"), ("post", f"{entry}holds/"),
            ("put", self.kit_url()), ("delete", self.kit_url()), ("post", self.kit_url("sell/")),
            ("post", self.kit_url("holds/")), ("post", f"/api/sales/holds/{hold}/sell/"),
            ("delete", f"/api/sales/holds/{hold}/"), ("post", f"/api/sales/sales/{sale}/undo/"),
        )
        for method, url in requests:
            with self.subTest(method=method, url=url):
                self.assertError(getattr(self.client, method)(url, data, format="json"), 403, "sales_members_cant_offer")
        self.assertEqual(self.client.get(entry).json()["can_offer"], False)
        self.assertEqual(len(self.offers()), 1)
        self.assertEqual((Sale.objects.count(), self.quantity()), (1, 9))
        self.as_user(self.user).patch(self.url(), {"members_offer": True}, format="json")
        self.as_user(self.member)
        self.assertEqual(self.sell().status_code, 201)
        self.assertEqual(self.client.delete(f"/api/sales/holds/{hold}/").status_code, 204)
        self.assertError(self.client.patch(self.url(), {"currency": "CHF"}, format="json"), 403, "sales_owner_only")

    def test_a_new_link_replaces_the_old_one(self):
        old = self.publish()
        new = self.client.post(self.url("public/new-link/")).json()["public_token"]
        self.assertEqual((self.view(old).status_code, self.view(new).status_code), (404, 200))

    def test_passing_it_on(self):
        token = self.publish()
        response = self.client.post(self.url("transfer/"), {"owner": str(self.stranger.uuid)}, format="json")
        self.assertError(response, 400, "sales_owner_not_member")
        response = self.client.post(self.url("transfer/"), {"owner": str(self.member.uuid)}, format="json")
        self.assertEqual(response.json()["permissions"]["is_owner"], False)
        self.assertEqual((self.view(token).status_code, self.settings(self.member)["permissions"]["is_owner"]), (200, True))

    def test_without_its_owner_the_page_is_private_until_someone_takes_it_over(self):
        for keep_link in (True, False):
            with self.subTest(keep_link=keep_link):
                SalesSettings.objects.update(owner=None, public_token=None, is_public=False)
                self.inventory.users.add(self.user)
                self.as_user(self.user)
                token = self.publish()
                self.inventory.users.remove(self.user)
                self.assertEqual(self.view(token).status_code, 404)
                seen = self.settings(self.member)
                self.assertEqual((seen["owner"], seen["public_token"], seen["has_public_link"]), (None, None, True))
                self.assertEqual((seen["permissions"]["can_take_over"], seen["permissions"]["can_offer"]), (True, False))
                response = self.client.post(self.url("take-over/"), {"keep_link": keep_link}, format="json")
                self.assertEqual((response.json()["is_public"], response.json()["permissions"]["is_owner"]), (False, True))
                self.assertEqual(self.publish() == token, keep_link)

    def test_deleting_the_owners_account_does_not_open_the_page_to_all(self):
        self.publish()
        self.user.delete()
        permissions = self.settings(self.member)["permissions"]
        self.assertEqual((permissions["can_manage"], permissions["can_take_over"]), (False, True))

    def test_only_one_of_two_becomes_the_owner(self):
        SalesSettings.objects.filter(inventory=self.inventory).update(owner=None)
        sales = SalesSettings.objects.get()
        # Both have read the settings before the first one is the owner.
        self.publish()
        with mock.patch("modules.sales.views.SalesSettings.objects.get_or_create", side_effect=[(sales, False), (SalesSettings.objects.get(), False)]):
            self.assertError(self.as_user(self.member).put(self.url("public/")), 403, "sales_owner_only")
        self.assertEqual(SalesSettings.objects.get().owner, self.user)

    def test_take_over_loses_against_an_owner_who_comes_back(self):
        self.publish()
        # As if the owner had been gone when the request asked, and is back when it writes.
        with mock.patch.object(SalesSettings, "current_owner_id", return_value=None):
            response = self.as_user(self.member).post(self.url("take-over/"), {}, format="json")
        self.assertError(response, 409, "sales_has_owner")
        sales = SalesSettings.objects.get()
        self.assertEqual((sales.owner, sales.is_public), (self.user, True))

    def test_strangers_get_a_404(self):
        self.publish()
        self.as_user(self.stranger)
        for method, path in (("get", ""), ("patch", ""), ("put", "public/"), ("delete", "public/"), ("post", "public/new-link/"), ("post", "transfer/"), ("post", "take-over/")):
            with self.subTest(method=method, path=path):
                self.assertEqual(getattr(self.client, method)(self.url(path), {}, format="json").status_code, 404)

    def test_invalid_settings(self):
        for data in ({"currency": ""}, {"currency": "eur"}, {"description": "x" * 1001}, {"members_offer": "maybe"}):
            with self.subTest(data=data):
                self.assertEqual(self.client.patch(self.url(), data, format="json").status_code, 400)
        self.assertLess(SalesSettings.objects.get().updated_at, timezone.now())
