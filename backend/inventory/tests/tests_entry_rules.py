"""What may be inside of what, which lists an entry accepts, and the filters of the list of entries.

These tests describe what the app does today. Where that looks wrong, the test says so.
"""

import uuid

from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from test_support import CREDENTIAL

from ..category_defaults import DEFAULT_CATEGORIES, DEFAULT_FIELDS
from ..models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    Inventory,
    InventoryEntry,
    Tag,
)

TYPES = ("area", "shelf", "box", "article")


class EntryRulesTestCase(TestCase):
    """Workshop (area) > Shelf > Outer (box) > Inner (box) > Screws (article), and a second inventory."""

    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        cls.inventory = Inventory.objects.create(name="Home")
        cls.other = Inventory.objects.create(name="Club")
        cls.foreign = Inventory.objects.create(name="Somebody else")
        cls.inventory.users.add(cls.user)
        cls.other.users.add(cls.user)
        cls.area = cls.entry("area", "Workshop")
        cls.shelf = cls.entry("shelf", "Shelf", cls.area)
        cls.outer = cls.entry("box", "Outer", cls.shelf)
        cls.inner = cls.entry("box", "Inner", cls.outer)
        cls.article = cls.entry("article", "Screws", cls.inner)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    @classmethod
    def entry(cls, entry_type, name, parent=None, inventory=None, **values):
        return InventoryEntry.objects.create(
            inventory=inventory or cls.inventory, type=entry_type, name=name, parent=parent, **values,
        )

    def add(self, **data):
        data = {"inventory": str(self.inventory.pk), "name": "New", "type": "article", **data}
        return self.client.post("/api/entries/", data, format="json")

    def change(self, entry, **data):
        response = self.client.patch(f"/api/entries/{entry.pk}/", data, format="json")
        entry.refresh_from_db()
        return response

    def assert_refused(self, response, field):
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn(field, response.data["fields"])


class ParentsAndChildrenTests(EntryRulesTestCase):
    # Parent (None: no parent) and what may be right below it.
    ALLOWED = {  # noqa: RUF012
        None: {"area", "article"},
        "area": {"area", "shelf", "box", "article"},
        "shelf": {"box", "article"},
        "box": {"box", "article"},
        "article": {"article"},
    }

    def test_every_combination(self):
        parents = {None: None, "area": self.area, "shelf": self.shelf, "box": self.outer, "article": self.article}
        for parent_type, parent in parents.items():
            for child_type in TYPES:
                with self.subTest(parent=parent_type, child=child_type):
                    response = self.add(type=child_type, parent=parent and str(parent.pk))
                    if child_type in self.ALLOWED[parent_type]:
                        self.assertEqual(response.status_code, 201, response.data)
                        self.assertEqual(response.data["parent"], parent and parent.pk)
                    else:
                        self.assert_refused(response, "parent")

    def test_moving_follows_the_same_table(self):
        self.assert_refused(self.change(self.outer, parent=str(self.article.pk)), "parent")
        self.assert_refused(self.change(self.outer, parent=None), "parent")
        self.assertEqual(self.outer.parent, self.shelf)

        self.assertEqual(self.change(self.outer, parent=str(self.area.pk)).status_code, 200)
        self.assertEqual(self.outer.parent, self.area)

    def test_a_box_cant_go_into_a_box_inside_of_it(self):
        innermost = self.entry("box", "Innermost", self.inner)

        for target in (self.outer, self.inner, innermost):
            with self.subTest(target=target.name):
                self.assert_refused(self.change(self.outer, parent=str(target.pk)), "parent")
                self.assertEqual(self.outer.parent, self.shelf)

    def test_an_article_cant_go_into_its_own_parts(self):
        part = self.entry("article", "Part", self.article)
        smaller = self.entry("article", "Smaller part", part)

        self.assert_refused(self.change(self.article, parent=str(smaller.pk)), "parent")
        self.assertEqual(self.article.parent, self.inner)

    def test_a_box_takes_what_is_in_it_along(self):
        other_box = self.entry("box", "Other", self.area)

        self.assertEqual(self.change(self.outer, parent=str(other_box.pk)).status_code, 200)

        self.inner.refresh_from_db()
        self.assertEqual(self.inner.parent, self.outer)
        listed = self.client.get("/api/entries/", {"within": str(other_box.pk)}).data
        self.assertEqual({entry["name"] for entry in listed}, {"Other", "Outer", "Inner", "Screws"})

    def test_the_type_stays(self):
        self.assert_refused(self.change(self.inner, type="article"), "type")
        self.assertEqual(self.inner.type, "box")
        self.assertEqual(self.change(self.inner, type="box", name="Same").status_code, 200)
        self.assertEqual(self.inner.name, "Same")

    def test_an_unknown_type_is_refused(self):
        self.assert_refused(self.add(type="cellar"), "type")


class OtherInventoryTests(EntryRulesTestCase):
    """Moving an entry to another inventory of the same user."""

    def test_an_entry_with_something_in_it_stays(self):
        self.assert_refused(self.change(self.area, inventory=str(self.other.pk)), "inventory")
        self.assertEqual(self.area.inventory, self.inventory)

    def test_an_entry_with_field_values_stays(self):
        article = self.entry("article", "Drill")
        ArticleFieldValue.objects.create(
            entry=article, field=CategoryField.objects.get(inventory=self.inventory, category=None, key="manufacturer"),
            value="ACME",
        )

        self.assert_refused(self.change(article, inventory=str(self.other.pk)), "inventory")
        self.assertEqual(article.inventory, self.inventory)

    def test_the_parent_has_to_come_from_the_new_inventory(self):
        self.assert_refused(self.change(self.article, inventory=str(self.other.pk)), "parent")

        shed = self.entry("area", "Shed", inventory=self.other)
        response = self.change(self.article, inventory=str(self.other.pk), parent=str(shed.pk))

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((self.article.inventory, self.article.parent), (self.other, shed))

    def test_the_category_has_to_come_from_the_new_inventory(self):
        category = ArticleCategory.objects.get(inventory=self.inventory, name="food")
        article = self.entry("article", "Rice", category=category)

        self.assert_refused(self.change(article, inventory=str(self.other.pk)), "category")
        self.assertEqual(self.change(article, inventory=str(self.other.pk), category=None).status_code, 200)
        self.assertEqual(article.inventory, self.other)

    def test_an_inventory_of_somebody_else_is_refused(self):
        article = self.entry("article", "Drill")

        self.assert_refused(self.change(article, inventory=str(self.foreign.pk)), "inventory")
        self.assertEqual(article.inventory, self.inventory)

    def test_the_tags_of_the_old_inventory_stay_on_the_entry(self):
        # Looks wrong: the same tag is refused when it is sent along, and the new inventory doesn't have it.
        tag = Tag.objects.create(inventory=self.inventory, name="Loud")
        article = self.entry("article", "Drill")
        article.tags.add(tag)

        response = self.change(article, inventory=str(self.other.pk))

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([item["name"] for item in response.data["tag_details"]], ["Loud"])
        self.assertEqual(response.data["tag_details"][0]["inventory"], self.inventory.pk)
        self.assert_refused(self.change(article, tags=[str(tag.pk)]), "tags")


class ListsOfAnEntryTests(EntryRulesTestCase):
    """Tags and field values come as lists that the app checks itself."""

    def setUp(self):
        super().setUp()
        self.text = CategoryField.objects.get(inventory=self.inventory, category=None, key="manufacturer")
        self.date = CategoryField.objects.get(inventory=self.inventory, category=None, key="purchase_date")
        self.foreign_field = CategoryField.objects.get(inventory=self.other, category=None, key="manufacturer")
        self.tag = Tag.objects.create(inventory=self.inventory, name="Loud")
        self.foreign_tag = Tag.objects.create(inventory=self.other, name="Loud")

    def refused_everywhere(self, field, value):
        """New entries and changes are checked alike, and nothing of a refused request is saved."""
        count = InventoryEntry.objects.count()
        self.assert_refused(self.add(**{field: value}), field)
        self.assertEqual(InventoryEntry.objects.count(), count)
        self.assert_refused(self.change(self.article, name="Renamed", **{field: value}), field)
        self.assertEqual(self.article.name, "Screws")
        self.assertFalse(self.article.tags.exists())
        self.assertFalse(self.article.field_values.exists())

    def test_wrong_tags(self):
        tag = str(self.tag.pk)
        for value in (
            tag, {"tag": tag}, 5, ["no-uuid"], [None], [tag, tag], [str(self.foreign_tag.pk)], [str(uuid.uuid4())],
            [tag, str(self.foreign_tag.pk)],
        ):
            with self.subTest(value=value):
                self.refused_everywhere("tags", value)

    def test_wrong_field_values(self):
        text, date = str(self.text.pk), str(self.date.pk)
        for value in (
            {"field": text, "value": "x"},
            "text",
            [text],
            [{"value": "x"}],
            [{"field": "no-uuid", "value": "x"}],
            [{"field": str(self.foreign_field.pk), "value": "x"}],
            [{"field": text, "value": "x"}, {"field": text, "value": "y"}],
            [{"field": text, "value": "x", "notify_on_date": True}],
            [{"field": date, "value": "2026-01-01", "notify_on_date": "yes"}],
        ):
            with self.subTest(value=value):
                self.refused_everywhere("field_values_input", value)

    def test_wrong_fields_to_remove(self):
        text = str(self.text.pk)
        for value in ({"field": text}, text, ["no-uuid"], [str(self.foreign_field.pk)], [text, text]):
            with self.subTest(value=value):
                self.refused_everywhere("field_values_remove_input", value)

    def test_a_field_cant_be_set_and_removed_at_once(self):
        response = self.change(
            self.article, field_values_input=[{"field": str(self.text.pk), "value": "ACME"}],
            field_values_remove_input=[str(self.text.pk)],
        )

        self.assert_refused(response, "field_values_remove_input")
        self.assertFalse(self.article.field_values.exists())

    def test_values_that_arent_named_stay(self):
        self.change(self.article, field_values_input=[
            {"field": str(self.text.pk), "value": "ACME"}, {"field": str(self.date.pk), "value": "2026-01-01"},
        ])

        response = self.change(self.article, field_values_input=[{"field": str(self.text.pk), "value": "Other"}])

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {item["key"]: item["value"] for item in response.data["field_values"]},
            {"manufacturer": "Other", "purchase_date": "2026-01-01"},
        )

    def test_the_value_isnt_checked_against_the_type_of_the_field(self):
        # The app offers fitting inputs, but over the API anything can be stored.
        response = self.change(self.article, field_values_input=[{"field": str(self.date.pk), "value": "soon"}])

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["field_values"][0]["value"], "soon")


class CategoryAndFieldTests(EntryRulesTestCase):
    def new_field(self, label="Colour", category=None, **data):
        return self.client.post("/api/category-fields/", {
            "inventory": str(self.inventory.pk), "label": label, "category": category and str(category.pk), **data,
        }, format="json")

    def test_a_new_inventory_gets_the_default_categories_and_fields(self):
        inventory = Inventory.objects.create(name="Fresh")

        for name, fields in DEFAULT_CATEGORIES.items():
            with self.subTest(category=name):
                category = ArticleCategory.objects.get(inventory=inventory, name=name)
                self.assertEqual(
                    set(category.fields.values_list("key", "field_type")),
                    {(field["key"], field["field_type"]) for field in fields},
                )
        self.assertEqual(
            set(ArticleCategory.objects.filter(inventory=inventory).values_list("name", flat=True)),
            {"food", "books", "electronics", "clothing", "medicine"},
        )
        self.assertEqual(
            set(CategoryField.objects.filter(inventory=inventory, category=None).values_list("key", flat=True)),
            {field["key"] for field in DEFAULT_FIELDS},
        )
        self.assertEqual(
            CategoryField.objects.get(inventory=inventory, category=None, key="stock_level").options,
            ["low", "medium", "high"],
        )

    def test_renaming_the_inventory_brings_deleted_defaults_back(self):
        # Looks wrong: every time an inventory is saved, the default categories and fields that are missing return.
        food = ArticleCategory.objects.get(inventory=self.inventory, name="food")
        maker = CategoryField.objects.get(inventory=self.inventory, category=None, key="manufacturer")
        for address in (f"/api/article-categories/{food.pk}/", f"/api/category-fields/{maker.pk}/"):
            self.assertEqual(self.client.delete(address).status_code, 204)

        response = self.client.patch(f"/api/inventories/{self.inventory.pk}/", {"name": "Renamed"}, format="json")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(ArticleCategory.objects.filter(inventory=self.inventory, name="food").exists())
        self.assertTrue(CategoryField.objects.filter(inventory=self.inventory, key="manufacturer").exists())

    def test_the_key_comes_from_the_label_and_stays(self):
        response = self.new_field("Main Colour", key="ignored")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["key"], "main-colour")

        renamed = self.client.patch(
            f"/api/category-fields/{response.data['uuid']}/", {"label": "Paint", "key": "paint"}, format="json",
        )

        self.assertEqual((renamed.data["label"], renamed.data["key"]), ("Paint", "main-colour"))

    def test_fields_with_the_same_label_get_different_keys(self):
        keys = [self.new_field("Colour").data["key"] for _ in range(3)]

        self.assertEqual(keys, ["colour", "colour-1", "colour-2"])

    def test_every_category_counts_its_keys_on_its_own(self):
        food, books = (ArticleCategory.objects.get(inventory=self.inventory, name=name) for name in ("food", "books"))

        keys = [self.new_field("Colour", category).data["key"] for category in (None, food, books, food)]

        self.assertEqual(keys, ["colour", "colour", "colour", "colour-1"])

    def test_deleting_a_field_deletes_its_values(self):
        field = CategoryField.objects.get(inventory=self.inventory, category=None, key="manufacturer")
        self.change(self.article, field_values_input=[{"field": str(field.pk), "value": "ACME"}])

        self.assertEqual(self.client.delete(f"/api/category-fields/{field.pk}/").status_code, 204)

        self.article.refresh_from_db()
        self.assertFalse(self.article.field_values.exists())
        self.assertEqual(self.article.name, "Screws")

    def test_deleting_a_category_keeps_the_entries_without_its_values(self):
        food = ArticleCategory.objects.get(inventory=self.inventory, name="food")
        expiry = food.fields.get(key="expiration_date")
        maker = CategoryField.objects.get(inventory=self.inventory, category=None, key="manufacturer")
        self.change(self.article, category=str(food.pk), field_values_input=[
            {"field": str(expiry.pk), "value": "2026-01-01"}, {"field": str(maker.pk), "value": "ACME"},
        ])

        self.assertEqual(self.client.delete(f"/api/article-categories/{food.pk}/").status_code, 204)

        self.article.refresh_from_db()
        self.assertIsNone(self.article.category)
        self.assertFalse(CategoryField.objects.filter(pk=expiry.pk).exists())
        self.assertEqual(list(self.article.field_values.values_list("value", flat=True)), ["ACME"])

    def test_deleting_a_tag_keeps_the_entries(self):
        tag = Tag.objects.create(inventory=self.inventory, name="Loud")
        self.article.tags.add(tag)

        self.assertEqual(self.client.delete(f"/api/tags/{tag.pk}/").status_code, 204)

        self.article.refresh_from_db()
        self.assertFalse(self.article.tags.exists())

    def test_an_entry_shows_the_fields_of_its_category_and_those_for_all(self):
        food = ArticleCategory.objects.get(inventory=self.inventory, name="food")
        everywhere = {field["key"] for field in DEFAULT_FIELDS}

        def keys():
            response = self.client.get(f"/api/entries/{self.article.pk}/")
            return {field["key"] for field in response.data["category_fields"]}

        self.assertEqual(keys(), everywhere)
        self.change(self.article, category=str(food.pk))
        self.assertEqual(keys(), everywhere | {"expiration_date"})

    def test_a_category_in_use_can_move_away_and_blocks_its_entries(self):
        # Looks wrong: the category should stay, or let go of the entries. The app has no button for this.
        food = ArticleCategory.objects.get(inventory=self.inventory, name="food")
        self.change(self.article, category=str(food.pk))

        moved = self.client.patch(
            f"/api/article-categories/{food.pk}/", {"inventory": str(self.other.pk)}, format="json",
        )

        self.assertEqual(moved.status_code, 200, moved.data)
        self.assert_refused(self.change(self.article, name="Renamed"), "category")
        self.assertEqual(self.article.name, "Screws")

    def test_a_tag_in_use_can_move_away_and_stays_on_its_entries(self):
        # Looks wrong, for the same reason.
        tag = Tag.objects.create(inventory=self.inventory, name="Loud")
        self.article.tags.add(tag)

        moved = self.client.patch(f"/api/tags/{tag.pk}/", {"inventory": str(self.other.pk)}, format="json")

        self.assertEqual(moved.status_code, 200, moved.data)
        details = self.client.get(f"/api/entries/{self.article.pk}/").data["tag_details"]
        self.assertEqual([item["inventory"] for item in details], [self.other.pk])


class EntryListFilterTests(EntryRulesTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.loose = cls.entry("article", "Loose")
        cls.shed = cls.entry("area", "Shed", inventory=cls.other)
        cls.rake = cls.entry("article", "Rake", cls.shed, inventory=cls.other)
        cls.hidden_area = cls.entry("area", "Hidden", inventory=cls.foreign)
        cls.hidden = cls.entry("article", "Secret", cls.hidden_area, inventory=cls.foreign)

    def names(self, **parameters):
        response = self.client.get("/api/entries/", parameters)
        self.assertEqual(response.status_code, 200)
        names = [entry["name"] for entry in response.data]
        self.assertEqual(len(names), len(set(names)))
        return set(names)

    def test_without_a_filter_everything_the_user_may_see(self):
        self.assertEqual(
            self.names(), {"Workshop", "Shelf", "Outer", "Inner", "Screws", "Loose", "Shed", "Rake"},
        )
        self.assertEqual(self.names(inventory=self.other.pk), {"Shed", "Rake"})
        self.assertEqual(self.names(inventory=self.foreign.pk), set())

    def test_within_lists_an_entry_and_everything_below_it(self):
        self.assertEqual(self.names(within=self.outer.pk), {"Outer", "Inner", "Screws"})
        self.assertEqual(self.names(within=self.article.pk), {"Screws"})
        self.assertEqual(self.names(within=self.outer.pk, type="box"), {"Outer", "Inner"})

    def test_within_something_that_isnt_there(self):
        for value in ("no-uuid", uuid.uuid4(), self.hidden_area.pk):
            with self.subTest(value=value):
                self.assertEqual(self.names(within=value), set())
        self.assertEqual(self.names(within=self.shed.pk, inventory=self.inventory.pk), set())

    def test_ids(self):
        self.assertEqual(self.names(ids=f"{self.article.pk},{self.rake.pk}"), {"Screws", "Rake"})
        self.assertEqual(self.names(ids=f",{self.article.pk},"), {"Screws"})
        self.assertEqual(self.names(ids=f"{self.article.pk},{self.hidden.pk},{uuid.uuid4()}"), {"Screws"})
        self.assertEqual(self.names(ids=f"{self.article.pk},no-uuid"), set())

    def test_type_and_root(self):
        self.assertEqual(self.names(type="shelf"), {"Shelf"})
        self.assertEqual(self.names(type="cellar"), set())
        self.assertEqual(self.names(root="true"), {"Workshop", "Loose", "Shed"})
        self.assertEqual(self.names(root="true", type="article"), {"Loose"})
        self.assertEqual(self.names(root="false", type="article"), {"Screws", "Loose", "Rake"})

    def test_include_ancestors_adds_the_way_to_the_top(self):
        self.assertEqual(
            self.names(ids=self.article.pk, include_ancestors="true"),
            {"Screws", "Inner", "Outer", "Shelf", "Workshop"},
        )
        self.assertEqual(self.names(ids=self.loose.pk, include_ancestors="true"), {"Loose"})
        # They come even where the other filters leave them out.
        self.assertEqual(
            self.names(within=self.inner.pk, type="article", include_ancestors="true"),
            {"Screws", "Inner", "Outer", "Shelf", "Workshop"},
        )
        self.assertEqual(self.names(ids=self.hidden.pk, include_ancestors="true"), set())
