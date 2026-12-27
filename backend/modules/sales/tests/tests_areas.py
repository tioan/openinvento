"""Rooms on the public sales page, released like on collections, see dev-docs/public-rooms-and-table.md."""

from inventory.models import InventoryEntry

from ..models import SalesSettings
from .tests_public import PublicTestCase


class AreasTestCase(PublicTestCase):
    """The clamp is in a box in the Studio of the Building, the hammer in the Building itself. The saw of the kit is
    in the Cellar.
    """

    def setUp(self):
        super().setUp()
        self.building = self.entry("Building", "area")
        self.studio = self.entry("Studio", "area", self.building)
        cupboard = self.entry("Cupboard", "box", self.studio)
        self.article.parent = cupboard
        self.article.save()
        self.hammer = self.entry("Hammer", "article", self.building)
        self.offer(entry=self.hammer, price="3")
        self.cellar = self.entry("Cellar", "area")
        self.saw.parent = self.cellar
        self.saw.save()
        self.publish()

    def entry(self, name, type, parent=None):
        return InventoryEntry.objects.create(name=name, inventory=self.inventory, type=type, parent=parent)

    def release(self, *areas, status=200):
        response = self.client.patch(self.url(), {"public_areas": [str(area.pk) for area in areas]}, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def rooms(self):
        page = self.seen()
        names = {area["id"]: area["name"] for area in page["areas"]}
        return (
            {offer["name"]: names.get(offer["area"]) for offer in page["offers"]},
            {area["name"]: names.get(area["parent"]) for area in page["areas"]},
        )


class PublicAreaTests(AreasTestCase):
    def test_nothing_is_public_at_first(self):
        page = self.seen()
        self.assertEqual(page["areas"], [])
        self.assertEqual({offer["area"] for offer in page["offers"]}, {None})
        body = self.view().content.decode()
        for secret in ("Building", "Studio", "Cellar", self.building.pk, self.studio.pk, self.cellar.pk):
            self.assertNotIn(str(secret), body)

    def test_offers_show_the_nearest_released_area(self):
        self.release(self.building, self.studio)
        offers, areas = self.rooms()
        # The saw is only sold as part of the kit, so it has no offer of its own on the page.
        self.assertEqual(offers, {"Clamp": "Studio", "Hammer": "Building"})
        self.assertEqual(areas, {"Building": None, "Studio": "Building"})
        self.assertNotIn("Cellar", self.view().content.decode())

    def test_an_article_of_a_kit_shows_its_area_too(self):
        self.offer(entry=self.saw, price="7")
        self.release(self.cellar)
        offers, areas = self.rooms()
        self.assertEqual(offers["Saw"], "Cellar")
        self.assertEqual(areas, {"Cellar": None})


class AreaSettingsTests(AreasTestCase):
    def settings(self):
        return self.client.get(self.url()).json()

    def test_the_manager_sees_all_areas_with_the_offers_below(self):
        self.release(self.cellar)
        settings = self.settings()
        self.assertEqual(settings["public_areas"], [str(self.cellar.pk)])
        building = str(self.building.pk)
        self.assertEqual(settings["filter_choices"]["areas"], [
            {"uuid": building, "name": "Building", "parent": None, "count": 2},
            {"uuid": str(self.studio.pk), "name": "Studio", "parent": building, "count": 1},
            {"uuid": str(self.cellar.pk), "name": "Cellar", "parent": None, "count": 0},
        ])

    def test_only_the_owner_releases(self):
        self.as_user(self.member)
        self.release(self.studio, status=403)
        self.assertFalse(SalesSettings.objects.get().public_areas.exists())

    def test_only_areas_of_the_same_inventory(self):
        theirs = InventoryEntry.objects.create(name="Theirs", inventory=self.other_inventory, type="area")
        self.release(theirs, status=400)
        self.release(self.article, status=400)
        self.assertFalse(SalesSettings.objects.get().public_areas.exists())
