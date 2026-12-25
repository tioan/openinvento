from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory.models import Inventory, InventoryEntry
from modules.availability import Availability

from .. import checking
from ..models import Line, Stocktake


class StocktakeTestCase(TestCase):
    """A basement with a shelf, a box on it and a box in that box, an attic, and an article in no place."""

    modules = ("stocktake",)

    def setUp(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(self.modules)
        settings.save()
        self.inventory = Inventory.objects.create(name="Workshop")
        self.other_inventory = Inventory.objects.create(name="Elsewhere")
        self.anna, self.ben = (self.new_user(name, self.inventory) for name in ("anna", "ben"))
        self.stranger = self.new_user("stranger", self.other_inventory)
        self.basement = self.entry("Basement", "area")
        self.shelf = self.entry("Shelf", "shelf", self.basement)
        self.box = self.entry("Box", "box", self.shelf)
        self.inner = self.entry("Inner box", "box", self.box)
        self.screw = self.entry("Screw", parent=self.inner, quantity=8)
        self.drill = self.entry("Drill", parent=self.shelf)
        self.attic = self.entry("Attic", "area")
        self.lamp = self.entry("Lamp", parent=self.attic)
        self.loose = self.entry("Loose")

    @staticmethod
    def new_user(name, *inventories):
        user = CustomUser.objects.create_user(username=name)
        user.inventories.add(*inventories)
        return user

    def entry(self, name, type_="article", parent=None, inventory=None, **fields):
        return InventoryEntry.objects.create(
            name=name, type=type_, parent=parent, inventory=inventory or self.inventory, **fields,
        )

    def call(self, method, path="", data=None, user=None, status=200, client=None):
        if client is None:
            client = APIClient()
            client.force_authenticate(user or self.anna)
        response = getattr(client, method)(f"/api/stocktake/stocktakes/{path}", data, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json() if response.content else None

    def key(self, scope, user=None):
        _, secret = UserAPIKey.objects.create_key(name=scope, user=user or self.anna, scope=scope)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        return client

    def start(self, place=None, user=None, status=201, **data):
        data = {"inventory": str(self.inventory.pk), "place": place and str(place.pk), **data}
        answer = self.call("post", data=data, user=user, status=status)
        self.stocktake = answer.get("uuid")
        return answer

    def act(self, action, data=None, user=None, status=200, client=None):
        return self.call("post", f"{self.stocktake}/{action}/", data or {}, user, status, client)

    def found(self, *entries, seen_in=None, how="scan", user=None, status=200):
        data = {"entries": [str(entry.pk) for entry in entries], "seen_in": seen_in and str(seen_in.pk), "how": how}
        return self.act("found", data, user, status)

    def lines(self, since=None):
        return self.call("get", f"{self.stocktake}/lines/" + (f"?since={since.replace('+', '%2B')}" if since else ""))

    def line(self, entry):
        return next((line for line in self.lines()["lines"] if line["entry"] == str(entry.pk)), None)

    def names(self, **wanted):
        return sorted(
            line["name"] for line in self.lines()["lines"] if all(line[key] == value for key, value in wanted.items())
        )


class StartTests(StocktakeTestCase):
    def test_a_place_with_everything_in_it(self):
        answer = self.start(self.shelf)
        self.assertEqual((answer["name"], answer["scope"], answer["place_name"]), ("Shelf", "place", "Shelf"))
        self.assertEqual(answer["counts"], {"expected": 4, "found": 0, "unexpected": 0, "missing": 4, "lost": 0})
        # Neither the place itself nor anything around it.
        self.assertEqual(self.names(state="open"), ["Box", "Drill", "Inner box", "Screw"])
        self.assertEqual(self.line(self.screw)["expected_path"], ["Basement", "Shelf", "Box", "Inner box"])

    def test_the_whole_inventory_includes_what_is_nowhere_but_no_areas_and_shelves(self):
        self.entry("Theirs", inventory=self.other_inventory)
        self.assertEqual(self.start(name=" Year 2026 ")["name"], "Year 2026")
        self.assertEqual(self.names(), ["Box", "Drill", "Inner box", "Lamp", "Loose", "Screw"])

    def test_an_article_without_stock_is_not_expected(self):
        self.entry("Empty", parent=self.shelf, quantity=0)
        self.assertEqual(self.start(self.shelf)["counts"]["expected"], 4)

    def test_places_that_are_refused(self):
        theirs = self.entry("Theirs", "area", inventory=self.other_inventory)
        for place in (theirs, self.drill):
            self.start(place, status=400)
        self.call("post", data={"inventory": str(self.inventory.pk), "place": str(uuid4())}, status=400)
        self.call("post", data={"inventory": str(self.inventory.pk), "place": "x"}, status=400)

    def test_another_one_for_the_same_or_an_overlapping_place(self):
        first = self.start(self.shelf)
        for place in (self.shelf, self.box, self.basement, None):
            with self.subTest(place):
                answer = self.start(place, status=409)
                self.assertEqual(answer["code"], "stocktake_overlaps")
                self.assertEqual(answer["params"], {"stocktakes": [{"uuid": first["uuid"], "name": "Shelf"}]})
        self.start(self.attic)
        self.start(self.box, anyway=True)
        self.assertEqual(Stocktake.objects.count(), 3)

    def test_a_finished_one_is_not_in_the_way(self):
        self.start(self.shelf)
        self.act("finish")
        self.start(self.shelf)


class AccessTests(StocktakeTestCase):
    def test_strangers_find_nothing(self):
        self.start(self.shelf)
        self.call("post", data={"inventory": str(self.inventory.pk)}, user=self.stranger, status=404)
        for method, path in (
            ("get", ""), ("patch", ""), ("delete", ""), ("get", "lines/"), ("post", "found/"), ("post", "not-found/"),
            ("post", "finish/"),
        ):
            with self.subTest(f"{method} {path}"):
                self.call(method, f"{self.stocktake}/{path}", {}, user=self.stranger, status=404)
        self.assertEqual(self.call("get", f"?inventory={self.inventory.pk}", user=self.stranger), [])

    def test_nobody_without_signing_in(self):
        self.start(self.shelf)
        self.call("get", f"{self.stocktake}/", client=APIClient(), status=401)

    def test_scopes_of_api_keys(self):
        self.start(self.shelf)
        reader, writer = self.key("read"), self.key("write")
        self.call("get", f"{self.stocktake}/lines/", client=reader)
        data = {"entries": [str(self.drill.pk)]}
        self.act("found", data, client=reader, status=403)
        self.act("found", data, client=writer)
        self.assertEqual(self.line(self.drill)["found_by"]["name"], "anna")

    def test_a_disabled_module_keeps_the_data(self):
        self.start(self.shelf)
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.call("get", f"{self.stocktake}/", status=404)
        settings.enabled_modules = ["stocktake"]
        settings.save()
        self.found(self.drill)


class FoundTests(StocktakeTestCase):
    def test_a_second_person_sees_who_was_first(self):
        self.start(self.shelf)
        first = self.found(self.drill, seen_in=self.shelf)["results"][0]
        self.assertEqual((first["already"], first["elsewhere"], first["line"]["state"]), (False, False, "found"))
        second = self.found(self.drill, user=self.ben)["results"][0]
        self.assertTrue(second["already"])
        self.assertEqual(second["line"]["found_by"]["name"], "anna")
        self.assertEqual(second["line"]["found_at"], first["line"]["found_at"])

    def test_anywhere_inside_of_the_current_place_is_right(self):
        self.start(self.basement)
        self.assertFalse(self.found(self.screw, seen_in=self.shelf)["results"][0]["elsewhere"])
        self.assertFalse(self.found(self.box, seen_in=self.box)["results"][0]["elsewhere"])
        self.assertTrue(self.found(self.drill, seen_in=self.box)["results"][0]["elsewhere"])
        self.assertEqual(self.names(elsewhere=True), ["Drill"])

    def test_the_answer_compares_with_the_place_of_the_second_scan(self):
        self.start(self.basement)
        self.found(self.drill, how="place")
        again = self.found(self.drill, seen_in=self.box)["results"][0]
        self.assertEqual((again["already"], again["elsewhere"]), (True, True))
        self.assertEqual(self.line(self.drill)["seen_in"], None)

    def test_something_that_is_not_on_the_list(self):
        self.start(self.shelf)
        result = self.found(self.lamp, seen_in=self.shelf)["results"][0]
        self.assertEqual((result["line"]["expected"], result["elsewhere"]), (False, True))
        self.assertEqual(result["line"]["now"]["path"], ["Attic"])
        counts = self.lines()["stocktake"]["counts"]
        self.assertEqual(counts, {"expected": 4, "found": 0, "unexpected": 1, "missing": 4, "lost": 0})

    def test_several_at_once_leave_out_what_is_gone(self):
        self.start(self.shelf)
        results = self.found(self.box, self.inner, self.screw, self.shelf, how="place")["results"]
        self.assertEqual([result["line"]["name"] for result in results], ["Box", "Inner box", "Screw"])
        self.assertEqual(self.names(found_how="place"), ["Box", "Inner box", "Screw"])

    def test_the_place_itself_is_not_on_the_list(self):
        self.start(self.box)
        self.found(self.box, status=400)
        self.assertEqual([result["line"]["name"] for result in self.found(self.box, self.inner)["results"]], ["Inner box"])
        self.assertFalse(Line.objects.filter(expected=False).exists())

    def test_what_is_refused(self):
        self.start(self.shelf)
        theirs = self.entry("Theirs", inventory=self.other_inventory)
        for entry in (theirs, self.shelf):
            self.assertEqual(self.found(entry, status=400)["code"], "stocktake_entry_not_found")
        self.found(self.drill, seen_in=self.lamp, status=400)
        self.found(status=400)
        self.found(self.drill, how="guess", status=400)

    def test_taking_it_back(self):
        self.start(self.shelf)
        self.found(self.drill, self.lamp, seen_in=self.shelf)
        line = self.act("not-found", {"entry": str(self.drill.pk)})["line"]
        self.assertEqual((line["state"], line["found_by"], line["seen_in"]), ("open", None, None))
        self.assertIsNone(self.act("not-found", {"entry": str(self.lamp.pk)})["line"])
        self.assertIsNone(self.line(self.lamp))
        self.act("not-found", {"entry": str(self.lamp.pk)}, status=400)


class MeanwhileTests(StocktakeTestCase):
    """What happens to the entries while a stocktake is running."""

    def setUp(self):
        super().setUp()
        self.start(self.shelf)

    def state(self, entry):
        return self.line(entry)["state"]

    def test_deleted(self):
        self.drill.delete()
        line = next(line for line in self.lines()["lines"] if line["name"] == "Drill")
        self.assertEqual((line["state"], line["now"]), ("deleted", None))

    def test_moved_away_and_back(self):
        InventoryEntry.objects.filter(pk=self.box.pk).update(parent=self.attic)
        self.assertEqual({self.state(entry) for entry in (self.box, self.inner, self.screw)}, {"moved_away"})
        InventoryEntry.objects.filter(pk=self.box.pk).update(parent=self.shelf)
        self.assertEqual(self.state(self.screw), "open")

    def test_moved_to_another_inventory_without_telling_which(self):
        InventoryEntry.objects.filter(pk=self.drill.pk).update(parent=None, inventory=self.other_inventory)
        line = self.line(self.drill)
        self.assertEqual((line["state"], line["now"]), ("moved_away", None))
        self.assertNotIn("Elsewhere", str(line))

    def test_created_in_the_place(self):
        new = self.entry("New", parent=self.box)
        self.assertIsNone(self.line(new))
        self.assertFalse(self.found(new, seen_in=self.box)["results"][0]["elsewhere"])

    def test_used_up(self):
        InventoryEntry.objects.filter(pk=self.screw.pk).update(quantity=0)
        self.assertEqual(self.state(self.screw), "out_of_stock")

    def test_lent_out_also_with_the_box_around_it(self):
        def lent(entries):
            return {entry.pk: Availability.LENT_OUT for entry in entries if entry.pk in (self.box.pk, self.drill.pk)}

        with patch.object(checking, "get_availability", lent):
            self.assertEqual(self.names(state="lent_out"), ["Box", "Drill", "Inner box", "Screw"])
            self.found(self.drill)
            self.assertEqual(self.state(self.drill), "found")

    def test_the_place_is_moved(self):
        InventoryEntry.objects.filter(pk=self.shelf.pk).update(parent=self.attic)
        self.assertEqual(len(self.names(state="open")), 4)

    def test_the_place_is_deleted(self):
        InventoryEntry.objects.filter(pk=self.drill.pk).update(parent=self.attic)
        self.shelf.delete()
        answer = self.lines()
        self.assertEqual((answer["stocktake"]["scope"], answer["stocktake"]["place"]), ("place", None))
        self.assertEqual({line["name"]: line["state"] for line in answer["lines"]}, {
            "Box": "deleted", "Inner box": "deleted", "Screw": "deleted", "Drill": "moved_away",
        })
        self.act("finish")

    def test_only_what_changed(self):
        first = self.lines()
        long_ago = timezone.now() - timedelta(hours=1)
        InventoryEntry.objects.update(updated_at=long_ago)
        Line.objects.update(updated_at=long_ago)
        self.assertEqual(self.lines(first["as_of"])["lines"], [])
        self.found(self.drill, self.lamp)
        InventoryEntry.objects.filter(pk=self.screw.pk).update(quantity=0)
        answer = self.lines(first["as_of"])
        self.assertFalse(answer["full"])
        self.assertEqual([line["name"] for line in answer["lines"]], ["Drill", "Lamp"])
        self.assertEqual(list(answer["states"].values()), ["out_of_stock"])
        self.assertEqual(answer["unexpected"], [answer["lines"][1]["id"]])
        InventoryEntry.objects.filter(pk=self.box.pk).update(name="Chest", updated_at=timezone.now())
        self.assertTrue(self.lines(first["as_of"])["full"])
        for wrong in ("yesterday", "2026-12-23T10:00:00", "2026-99-99T10:00:00Z"):
            self.call("get", f"{self.stocktake}/lines/?since={wrong}", status=400)


class FinishTests(StocktakeTestCase):
    def test_the_result_stays(self):
        self.start(self.basement)
        self.found(self.drill, seen_in=self.box)
        self.found(self.lamp)
        InventoryEntry.objects.filter(pk=self.inner.pk).update(parent=self.attic)
        answer = self.act("finish", user=self.ben)
        self.assertEqual(answer["finished_by"]["name"], "ben")
        self.assertEqual(answer["counts"], {"expected": 4, "found": 1, "unexpected": 1, "missing": 1, "lost": 0})
        InventoryEntry.objects.all().delete()
        self.ben.delete()
        result = self.lines()
        self.assertEqual(
            {line["name"]: (line["state"], line["elsewhere"]) for line in result["lines"]},
            {"Box": ("missing", False), "Drill": ("found", True), "Inner box": ("moved_away", False),
             "Screw": ("moved_away", False), "Lamp": ("found", False)},
        )
        self.assertIsNone(result["stocktake"]["finished_by"])

    def test_nothing_is_written_afterwards(self):
        self.start(self.shelf)
        self.act("finish")
        for action, data in (
            ("found", {"entries": [str(self.drill.pk)]}), ("not-found", {"entry": str(self.drill.pk)}), ("finish", {}),
        ):
            self.assertEqual(self.act(action, data, status=409)["code"], "stocktake_finished")
        self.assertEqual(self.names(state="missing"), ["Box", "Drill", "Inner box", "Screw"])

    def test_list_rename_and_delete(self):
        self.start(self.shelf)
        self.act("finish")
        self.start(self.attic)
        self.found(self.lamp)
        rows = self.call("get", f"?inventory={self.inventory.pk}")
        self.assertEqual([(row["name"], row["counts"]["found"], row["counts"]["missing"]) for row in rows], [
            ("Attic", 1, 0), ("Shelf", 0, 4),
        ])
        url = f"{rows[1]['uuid']}/"
        self.assertEqual(self.call("patch", url, {"name": "Shelf 2026"})["name"], "Shelf 2026")
        self.call("patch", url, {"name": " "}, status=400)
        self.call("delete", url, user=self.ben, status=204)
        self.call("get", url, status=404)
        self.call("get", status=400)

    def test_the_number_of_queries_does_not_grow(self):
        def queries():
            # Two of them ask who may finish it.
            with self.assertNumQueries(11):
                self.lines()
            with self.assertNumQueries(11):
                self.found(self.drill, seen_in=self.shelf)
            self.act("not-found", {"entry": str(self.drill.pk)})

        self.start(self.shelf)
        queries()
        InventoryEntry.objects.bulk_create(
            InventoryEntry(name=f"Nail {number}", type="article", parent=self.box, inventory=self.inventory, identifier=f"N{number}")
            for number in range(1000)
        )
        self.start(self.basement, anyway=True)
        queries()
        self.act("finish")
