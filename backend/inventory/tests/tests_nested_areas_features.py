"""Areas inside areas, seen by what works on an area and everything in it: bulk actions, deleting what is in use,
duplicating, the contents list, CSV columns, search and the move after a scan.
"""

from django.utils import timezone

from account_auth.roles import add_member
from modules.loans.models import Loan

from ..contents_list import contents
from ..entry_columns import column_values
from ..models import EntryHistory, InventoryEntry
from .tests_bulk import BulkTestCase
from .tests_deleting import DeletingTestCase


class SubAreaTestCase(BulkTestCase):
    """Garage: Shelf, Nails, Box with Screws and a sub-area Corner with a Rack, a Crate with Bolts and a Broom.
    Behind the Corner a sub-area Niche with a Lamp.
    """

    def setUp(self):
        super().setUp()
        self.corner = self.make("Corner", "area", self.garage)
        self.rack = self.make("Rack", "shelf", self.corner)
        self.crate = self.make("Crate", "box", self.corner)
        self.bolts = self.make("Bolts", "article", self.crate)
        self.broom = self.make("Broom", "article", self.corner)
        self.niche = self.make("Niche", "area", self.corner)
        self.lamp = self.make("Lamp", "article", self.niche)

    def parents(self):
        return dict(InventoryEntry.objects.values_list("name", "parent__name"))


class BulkAreaTests(SubAreaTestCase):
    def check(self, *entries, **data):
        return self.bulk("delete", *entries, check_only=True, **data)

    def delete(self, *entries, count, **data):
        return self.bulk("delete", *entries, expected_count=count, **data)

    def test_areas_move_into_areas_and_to_the_top_level(self):
        self.bulk("move", self.corner, parent=str(self.cellar.pk))
        self.assertEqual((self.parents()["Corner"], self.parents()["Niche"]), ("Cellar", "Corner"))
        self.bulk("move", self.corner, parent=None)
        self.assertIsNone(self.parents()["Corner"])
        self.bulk("move", self.cellar, self.corner, parent=str(self.garage.pk))
        self.assertEqual((self.parents()["Corner"], self.parents()["Cellar"]), ("Garage", "Garage"))

    def test_a_selected_area_stays_in_a_selected_one(self):
        self.assertEqual(
            self.bulk("move", self.corner, self.niche, self.lamp, parent=str(self.cellar.pk)),
            {"changed": 1, "unchanged": 0, "carried": 2},
        )
        self.assertEqual(self.parents()["Niche"], "Corner")

    def test_an_area_does_not_move_into_itself(self):
        for target in (self.corner, self.niche):
            with self.subTest(target=target.name):
                self.assertEqual(
                    self.refused("move", self.corner, parent=str(target.pk), code="entries_not_allowed_there"),
                    ["Corner"],
                )

    def test_the_contents_of_areas_go_unless_they_are_kept(self):
        self.assertEqual(self.check(self.corner), {
            "count": 7, "archived": 0, "nested": 6, "by_type": {"area": 2, "shelf": 1, "box": 1, "article": 3}, "uses": {},
            "can_keep_area_contents": True,
        })
        self.assertEqual(self.delete(self.corner, count=7)["moved"], 0)
        self.assertNotIn("Lamp", self.parents())

    def test_what_is_directly_in_a_kept_area_moves_up(self):
        self.assertEqual(self.check(self.corner, keep_area_contents=True)["count"], 1)
        self.assertEqual(self.delete(self.corner, count=1, keep_area_contents=True), {"changed": 1, "unchanged": 0, "moved": 4})
        parents = self.parents()
        self.assertEqual(
            {name: parents[name] for name in ("Rack", "Crate", "Broom", "Niche", "Bolts", "Lamp")},
            {"Rack": "Garage", "Crate": "Garage", "Broom": "Garage", "Niche": "Garage", "Bolts": "Crate", "Lamp": "Niche"},
        )
        moved = EntryHistory.objects.filter(kind="entry_moved")
        self.assertEqual({row.entry_name for row in moved}, {"Rack", "Crate", "Broom", "Niche"})

    def test_areas_inside_each_other_keep_their_contents_together(self):
        self.assertEqual(self.delete(self.corner, self.niche, count=2, keep_area_contents=True)["moved"], 4)
        self.assertEqual(self.parents()["Lamp"], "Garage")

    def test_the_choices_for_areas_and_boxes_are_apart(self):
        # The box goes with its article, or the area goes with everything but the box and its article.
        self.assertEqual(self.check(self.corner, self.crate, keep_area_contents=True)["count"], 3)
        self.assertEqual(self.check(self.corner, self.crate, keep_box_contents=True)["count"], 7)
        both = {"keep_area_contents": True, "keep_box_contents": True}
        self.assertEqual(self.delete(self.corner, self.crate, count=2, **both)["moved"], 4)
        self.assertEqual(self.parents()["Bolts"], "Garage")

    def test_shelves_and_boxes_cannot_move_to_the_top_level(self):
        self.assertFalse(self.check(self.garage, keep_area_contents=True)["can_keep_area_contents"])
        self.refused("delete", self.garage, expected_count=1, keep_area_contents=True, code="contents_cannot_be_kept")
        # Neither can the box, whose own contents would have to go there.
        self.make("Small", "box", self.crate)
        answer = self.check(self.cellar, self.corner, self.garage, self.crate, keep_box_contents=True)
        self.assertFalse(answer["can_keep_area_contents"])

    def test_areas_and_articles_can_move_to_the_top_level(self):
        yard = self.make("Yard", "area")
        self.make("Well", "area", yard)
        self.make("Bench", "article", yard)
        self.assertTrue(self.check(yard)["can_keep_area_contents"])
        self.delete(yard, count=1, keep_area_contents=True)
        self.assertEqual((self.parents()["Well"], self.parents()["Bench"]), (None, None))

    def test_a_selected_sub_area_with_its_area_deletes_what_is_not_kept(self):
        self.assertEqual(self.check(self.garage, self.corner)["count"], InventoryEntry.objects.count() - 1)
        self.delete(self.garage, self.corner, count=InventoryEntry.objects.count() - 1)
        self.assertEqual(set(self.parents()), {"Cellar"})

    def test_a_selection_without_areas_says_nothing_about_them(self):
        self.assertNotIn("can_keep_area_contents", self.check(self.crate, keep_box_contents=True))


class AreaInUseTests(DeletingTestCase):
    def setUp(self):
        super().setUp()
        self.corner = self.add("Corner", type="area", parent=self.area)
        self.broom = self.add("Broom", parent=self.corner)
        self.lend(self.broom)

    def bulk(self, *entries, status=200, **data):
        ids = [str(entry.pk) for entry in entries]
        response = self.client.post("/api/entries/bulk/delete/", {"entries": ids, **data}, format="json")
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def test_deleting_an_area_asks_about_what_is_lent_below_its_sub_areas(self):
        self.assert_refused(self.delete(self.area), lent=["Broom"])
        self.assertEqual(self.delete(self.area, include_busy="true").status_code, 204)
        self.assertFalse(self.exists(self.broom))

    def test_keeping_the_contents_does_not_ask_about_what_stays(self):
        self.assertEqual(self.delete(self.corner, delete_contents="false").status_code, 204)
        self.broom.refresh_from_db()
        self.assertEqual((self.broom.parent, Loan.objects.count()), (self.area, 1))
        row = EntryHistory.objects.get(kind="entry_moved", entry_uuid=self.broom.pk)
        self.assertEqual((row.entry_name, row.user), ("Broom", self.user))

    def test_keeping_the_contents_of_a_lent_area_moves_nothing_before_it_is_confirmed(self):
        self.assertEqual(self.bulk(self.corner, check_only=True, keep_area_contents=True)["uses"], {})
        self.assertEqual(self.bulk(self.corner, expected_count=1, keep_area_contents=True)["moved"], 1)
        self.broom.refresh_from_db()
        self.assertEqual(self.broom.parent, self.area)

    def test_bulk_deleting_an_area_names_what_is_lent_below_it(self):
        found = self.bulk(self.area, check_only=True)["uses"]
        self.assertEqual([entry["name"] for entry in found["lent"]["entries"]], ["Broom"])
        self.assertTrue(InventoryEntry.objects.filter(pk=self.broom.pk).exists())


class AreaWideFeatureTests(SubAreaTestCase):
    def test_a_copy_of_an_area_takes_its_sub_areas_along(self):
        url = f"/api/entries/{self.corner.pk}/duplicate/"
        preview = self.client.post(url, {"check_only": True, "contents": "containers"}, format="json").data
        # Niche, Rack and Crate; with the articles also Broom, Bolts and Lamp.
        self.assertEqual(preview["contents"], {"containers": 3, "all": 6})
        response = self.client.post(url, {"contents": "containers"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        copy = InventoryEntry.objects.get(pk=response.data["uuid"])
        self.assertEqual(copy.parent, self.garage)
        self.assertEqual(
            {(entry.name, entry.type) for entry in copy.children.all()},
            {("Niche", "area"), ("Rack", "shelf"), ("Crate", "box")},
        )

    def test_the_list_of_contents_has_the_sub_areas_with_theirs(self):
        rows = [(level, entry.name) for level, entry in contents(self.garage)]
        self.assertEqual(rows, [
            (0, "Nails"), (0, "Shelf"), (0, "Box"), (1, "Screws"), (0, "Corner"),
            (1, "Broom"), (1, "Rack"), (1, "Crate"), (2, "Bolts"), (1, "Niche"), (2, "Lamp"),
        ])
        direct = [entry.name for _, entry in contents(self.garage, first_level_only=True)]
        self.assertEqual(direct, ["Nails", "Shelf", "Box", "Corner"])

    def test_the_location_column_has_the_whole_path(self):
        entries = InventoryEntry.objects.filter(inventory=self.inventory)
        location = column_values(entries, ["location"])["location"]
        self.assertEqual((location[self.niche.pk], location[self.lamp.pk]), (
            "Garage / Corner", "Garage / Corner / Niche",
        ))

    def search(self, **query):
        response = self.client.get("/api/search/", {"inventory": str(self.inventory.pk), **query})
        self.assertEqual(response.status_code, 200, response.content)
        return {entry["name"] for entry in response.json()}

    def test_the_search_finds_what_is_in_sub_areas(self):
        within = self.search(within=str(self.corner.pk))
        self.assertEqual(within, {"Corner", "Rack", "Crate", "Bolts", "Broom", "Niche", "Lamp"})
        self.assertIn("Lamp", self.search(within=str(self.garage.pk)))
        # Directly in an area, also one inside another.
        self.assertEqual(self.search(place="direct"), {"Nails", "Broom", "Lamp"})

    def test_the_search_filter_gets_the_parents_of_the_areas(self):
        response = self.client.get("/api/search/filters/", {"inventory": str(self.inventory.pk)})
        self.assertEqual(response.status_code, 200, response.content)
        areas = {area["name"]: area["parent"] for area in response.json()["areas"]}
        self.assertEqual(areas["Niche"], str(self.corner.pk))
        self.assertIsNone(areas["Garage"])

    def test_the_move_after_a_scan(self):
        def move(entry, parent, status=200):
            data = {"parent": parent and str(parent.pk)}
            response = self.client.post(f"/api/entries/{entry.pk}/move/", data, format="json")
            self.assertEqual(response.status_code, status, response.data)
            return response.json()

        self.assertEqual(move(self.corner, self.cellar)["previous_parent"], str(self.garage.pk))
        self.assertEqual(move(self.corner, self.niche, status=400)["code"], "parent_not_allowed")
        self.assertEqual(self.parents()["Corner"], "Cellar")
        move(self.corner, None)
        self.assertIsNone(self.parents()["Corner"])

    def test_sub_areas_move_to_another_inventory_with_their_contents(self):
        other = self.make_inventory("Other", self.anna)
        add_member(other, self.anna, "admin")
        before = timezone.now()
        response = self.client.post("/api/entries/bulk/inventory/", {
            "entries": [str(self.corner.pk)], "inventory": str(other.pk), "parent": None,
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        moved = InventoryEntry.objects.filter(inventory=other)
        self.assertEqual({entry.name for entry in moved}, {"Corner", "Rack", "Crate", "Bolts", "Broom", "Niche", "Lamp"})
        self.assertIsNone(moved.get(name="Corner").parent)
        self.assertEqual(moved.get(name="Niche").parent.name, "Corner")
        self.assertTrue(all(entry.updated_at >= before for entry in moved))
