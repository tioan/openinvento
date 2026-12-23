from datetime import timedelta

from django.core.files.base import ContentFile
from django.utils import timezone

from account_auth.models import CustomUser, InstanceSettings
from modules.entry_filters import EntryFilter, register_entry_filter
from modules.loans.models import Loan

from ..models import (
    ArticleAttachment,
    ArticleCategory,
    CategoryField,
    InventoryEntry,
    Piece,
)
from .tests_search import SearchTestCase


class EntryFilterTests(SearchTestCase):
    def refused(self, **params):
        self.assertEqual(self.get(status=400, **params)["code"], "invalid_parameter")

    def test_type(self):
        self.add("Box", type="box")
        self.add("Lamp")
        self.assertEqual(self.names(type="box"), ["Box"])
        self.assertEqual(self.names(type=["box", "area"]), ["Box", "Keller"])
        self.assertEqual(self.choices("type"), [("area", 1), ("article", 1), ("box", 1)])
        self.refused(type="category")

    def test_everything_below_a_place(self):
        shelf = self.add("Shelf", type="shelf")
        box = self.add("Box", type="box", parent=shelf)
        inner = self.add("Inner box", type="box", parent=box)
        self.add("Lamp", parent=inner)
        self.add("Elsewhere", type="area")
        self.assertEqual(self.names(within=str(self.area.pk)), ["Box", "Inner box", "Keller", "Lamp", "Shelf"])
        self.assertEqual(self.names(within=str(box.pk)), ["Box", "Inner box", "Lamp"])
        self.assertEqual(self.names("lamp", within=str(box.pk), type="article"), ["Lamp"])
        # The choices only count what is below the place.
        self.assertEqual(self.choices("type", within=str(inner.pk)), [("article", 1), ("box", 1)])
        self.get(status=400, within="x")
        foreign = self.add("Secret", type="area", inventory=self.foreign_inventory)
        self.assertEqual(self.names(within=str(foreign.pk), inventory="all"), [])

    def test_stock(self):
        for name, quantity, tracking, minimum in (("Low", 2, True, 2), ("Enough", 3, True, 2), ("Empty", 0, True, None), ("Untracked", 1, False, 5)):
            entry = self.add(name, quantity=quantity, stock_tracking=tracking)
            if minimum is not None:
                self.set_value(entry, "minimum_quantity", minimum, field_type="number")
        self.assertEqual(self.names(stock="low"), ["Low"])
        self.assertEqual(self.names(stock="zero"), ["Empty"])
        self.assertEqual(self.names(stock="tracked"), ["Empty", "Enough", "Low"])
        self.assertEqual(self.names(stock="untracked"), ["Untracked"])
        self.refused(stock="much")

    def test_stock_without_serial_numbers(self):
        for name, quantity, pieces in (
            ("All", 2, [{"serial_number": "1"}, {"serial_number": "2"}]),
            ("Some", 2, [{"serial_number": "1"}]),
            ("Gone", 1, [{"serial_number": "1", "gone_at": timezone.now()}]),
            ("Note", 1, [{"note": "Scratched"}]),
            ("Nothing left", 0, []),
        ):
            entry = self.add(name, quantity=quantity)
            for piece in pieces:
                Piece.objects.create(entry=entry, **piece)
        self.assertEqual(self.names(stock="unnumbered"), ["Gone", "Note", "Some"])

    def test_photo_attachment_and_category(self):
        photo = self.add("Photo", category=ArticleCategory.objects.create(inventory=self.inventory, name="Tools"))
        InventoryEntry.objects.filter(pk=photo.pk).update(image="x.jpg")
        bare = self.add("Bare")
        InventoryEntry.objects.filter(pk=bare.pk).update(image="")
        ArticleAttachment.objects.create(entry=bare, file=ContentFile(b"%PDF-1.4", name="manual.pdf"), original_name="manual.pdf")
        self.assertEqual(self.names(image="true"), ["Photo"])
        self.assertEqual(self.names(image="false", type="article"), ["Bare"])
        self.assertEqual(self.names(attachment="true"), ["Bare"])
        self.assertEqual(self.names(attachment="false", type="article"), ["Photo"])
        self.assertEqual(self.names(category="", type="article"), ["Bare"])
        self.refused(image="1")
        self.refused(attachment="maybe")

    def test_dates(self):
        today = timezone.localdate()
        for name, days in (("Past", -1), ("Today", 0), ("Soon", 30), ("Later", 31)):
            self.set_value(self.add(name), "warranty", (today + timedelta(days=days)).isoformat(), field_type="date")
        self.set_value(self.add("Broken"), "warranty", "soon", field_type="date")
        self.assertEqual(self.names(**{"field.warranty.days": "30"}), ["Soon", "Today"])
        self.assertEqual(self.names(**{"field.warranty.from": (today + timedelta(days=30)).isoformat()}), ["Later", "Soon"])
        self.assertEqual(self.names(**{"field.warranty.to": today.isoformat()}), ["Past", "Today"])
        self.assertEqual(self.names(**{"field.warranty.from": today.isoformat(), "field.warranty.to": today.isoformat()}), ["Today"])
        for name, value in (("days", "-1"), ("days", "99999"), ("days", "x"), ("from", "2026-13-01"), ("to", "tomorrow"), ("to", "nan")):
            with self.subTest(name=name, value=value):
                self.refused(**{f"field.warranty.{name}": value})

    def test_numbers_choices_and_yes_or_no(self):
        for name, pages, read, level in (("A", 100, True, "low"), ("B", 200.5, False, "high"), ("C", True, None, "medium")):
            entry = self.add(name)
            self.set_value(entry, "pages", pages, field_type="number")
            self.set_value(entry, "read", read, field_type="boolean")
            self.set_value(entry, "level", level, field_type="select")
        self.assertEqual(self.names(**{"field.pages.from": "100", "field.pages.to": "200"}), ["A"])
        self.assertEqual(self.names(**{"field.pages.from": "0"}), ["A", "B"])
        self.assertEqual(self.names(**{"field.read.is": "true"}), ["A"])
        self.assertEqual(self.names(**{"field.read.is": "false"}), ["B"])
        self.assertEqual(self.names(**{"field.level.is": ["low", "medium"]}), ["A", "C"])
        self.assertEqual(self.names(**{"field.level.is": "low", "field.read.is": "false"}), [])
        self.assertEqual(self.names(**{"field.missing.is": "true"}), [])

    def test_place(self):
        shelf = self.add("Shelf", type="shelf")
        box = self.add("Box", type="box", parent=shelf)
        inner = self.add("Inner box", type="box", parent=box)
        self.add("On the shelf", parent=shelf)
        self.add("In the box", parent=box)
        machine = self.add("In the inner box", parent=inner)
        self.add("Part in the box", parent=machine)
        drill = self.add("In the area")
        self.add("Part in the area", parent=drill)
        self.add("Nowhere", parent=None)
        self.assertEqual(self.names(place="no_box"), ["In the area", "Nowhere", "On the shelf", "Part in the area"])
        self.assertEqual(self.names(place="direct"), ["In the area"])
        self.assertEqual(self.names(place="none"), ["Nowhere"])
        self.assertEqual(self.names(place="no_box", within=str(shelf.pk)), ["On the shelf"])
        self.assertEqual(self.names(place="no_box", within=str(self.area.pk)), ["In the area", "On the shelf", "Part in the area"])
        self.refused(place="box")

    def test_quantity(self):
        for name, quantity in (("None", 0), ("One", 1), ("Ten", 10)):
            self.add(name, quantity=quantity)
        self.assertEqual(self.names(**{"quantity.from": "1"}), ["One", "Ten"])
        self.assertEqual(self.names(**{"quantity.from": "1", "quantity.to": "9"}), ["One"])
        self.assertEqual(self.names(**{"quantity.to": "0"}), ["None"])
        for value in ("x", "1.5", "9999999999"):
            self.refused(**{"quantity.to": value})

    def test_created_and_updated(self):
        now = timezone.now()
        for name, created, updated in (("Old", 400, 390), ("Changed", 400, 2), ("New", 2, 1)):
            entry = self.add(name)
            InventoryEntry.objects.filter(pk=entry.pk).update(
                created_at=now - timedelta(days=created), updated_at=now - timedelta(days=updated),
            )

        def day(ago):
            return (timezone.localdate() - timedelta(days=ago)).isoformat()

        self.assertEqual(self.names(type="article", **{"created.days": "2"}), ["New"])
        self.assertEqual(self.names(type="article", **{"created.days": "1"}), [])
        self.assertEqual(self.names(**{"updated.to": day(365)}), ["Old"])
        self.assertEqual(self.names(**{"updated.from": day(2), "updated.to": day(2)}), ["Changed"])
        self.assertEqual(self.names(**{"created.to": day(300), "updated.days": "30"}), ["Changed"])
        for name, value in (("created.from", "yesterday"), ("updated.days", "-1"), ("updated.to", "2026-13-01")):
            self.refused(**{name: value})
        self.refused(**{"created.is": "true"})

    def test_empty_fields(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        self.set_value(self.add("Known"), "bought", "2026-01-01", field_type="date")
        for name, value in (("Null", None), ("Blank", " "), ("List", [])):
            self.set_value(self.add(name), "bought", value)
        self.add("Missing")
        # Neither other types nor articles of a category without the field.
        self.add("Box", type="box")
        self.set_value(self.add("Drill", category=tools), "volts", 0, field_type="number", category=tools)
        self.set_value(self.add("Saw", category=tools), "read", False, field_type="boolean", category=tools)
        self.assertEqual(self.names(**{"field.bought.empty": "true"}), ["Blank", "Drill", "List", "Missing", "Null", "Saw"])
        self.assertEqual(self.names(**{"field.volts.empty": "true"}), ["Saw"])
        self.assertEqual(self.names(**{"field.read.empty": "true"}), ["Drill"])
        self.assertEqual(self.names(**{"field.unknown.empty": "true"}), [])
        # A field with the same key in another inventory doesn't count.
        self.add("Elsewhere", inventory=self.other_inventory)
        self.assertNotIn("Elsewhere", self.names(inventory="all", **{"field.bought.empty": "true"}))
        self.refused(**{"field.bought.empty": "false"})

    def test_refuses_what_it_does_not_know(self):
        self.refused(q="x", colour="red")
        self.refused(**{"field.pages.like": "1"})
        self.assertEqual(self.names("keller", colour="", stock="", within="", type=None), ["Keller"])

    def test_lists_what_there_is_to_filter_by(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        entry = self.add("Lamp", category=tools)
        self.set_value(entry, "warranty", "2026-01-01", field_type="date", category=tools)
        self.set_value(entry, "note", "x")
        CategoryField.objects.create(inventory=self.inventory, key="level", label="Level", field_type="select", options=["low", "high"])
        CategoryField.objects.create(inventory=self.foreign_inventory, key="secret", label="Secret", field_type="date")
        found = self.client.get("/api/search/filters/", {"inventory": "all"}).data
        self.assertEqual([area["name"] for area in found["areas"]], ["Keller"])
        fields = {field["key"]: (field["options"], field["categories"]) for field in found["fields"]}
        self.assertEqual(fields["level"], (["low", "high"], []))
        self.assertEqual(fields["warranty"], ([], ["Tools"]))
        # Texts are found by the search, but whether there is one can be asked too.
        self.assertIn("note", fields)
        self.assertNotIn("secret", fields)
        self.assertEqual(self.client.get("/api/search/filters/").status_code, 400)


class ModuleFilterTests(SearchTestCase):
    def setUp(self):
        super().setUp()
        self.enable("loans")
        self.other = CustomUser.objects.create_user(username="other")
        yesterday = timezone.now() - timedelta(days=1)
        for name, lender, values in (
            ("Mine", self.user, {}), ("Mine late", self.user, {"due_at": yesterday}), ("Theirs late", self.other, {"due_at": yesterday}),
            ("Back", self.user, {"due_at": yesterday, "returned_at": yesterday}),
        ):
            Loan.objects.create(entry=self.add(name), lent_by=lender, **values)

    def enable(self, *names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(names)
        settings.save()

    def test_loans(self):
        self.assertEqual(self.names(loan="lent"), ["Mine", "Mine late", "Theirs late"])
        # Nobody learns until when somebody else has lent something out.
        self.assertEqual(self.names(loan="overdue"), ["Mine late"])
        self.get(status=400, loan="x")
        self.assertEqual(self.client.get("/api/search/filters/", {"inventory": "all"}).data["modules"][0], {
            "name": "loan", "choices": [{"value": "lent", "name": "On loan"}, {"value": "overdue", "name": "Overdue (lent by you)"}],
        })

    def test_a_disabled_module_has_no_filter(self):
        self.enable()
        self.assertEqual(self.get(status=400, loan="lent")["params"], {"parameter": "loan"})
        self.assertEqual(self.client.get("/api/search/filters/", {"inventory": "all"}).data["modules"], [])

    def test_only_one_module_can_have_a_filter(self):
        with self.assertRaises(ValueError):
            register_entry_filter("other", EntryFilter("loan", lambda *_: [], lambda *_: set()))
