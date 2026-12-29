from django.test import TestCase, override_settings
from rest_framework.exceptions import APIException

from ..label_codes import generate_label_code, get_or_create_label
from ..label_contents import (
    LabelOptions,
    make_labels,
    read_label_options,
    read_label_uuids,
)
from ..labels import MAX_LABELS, LabelContent, LabelError, fit_names, render_label
from ..models import Inventory, InventoryEntry, Label

OPTIONS = LabelOptions("tze-36-360", "large")
WITH_NAME = LabelOptions("tze-36-360", "large", name=True)


@override_settings(APP_URL="https://inventory.example")
class MakeLabelsTests(TestCase):
    def setUp(self):
        self.inventory = Inventory.objects.create(name="Workshop", label_code_grouping="2-2-2-2")
        self.drill, self.saw = (
            InventoryEntry.objects.create(name=name, type="article", inventory=self.inventory) for name in ("Drill", "Saw")
        )

    def test_one_label_for_each_entry_in_their_order(self):
        labels = make_labels([self.saw, self.drill, self.saw], WITH_NAME, False)
        saw, drill = (Label.objects.get(entry=entry).code for entry in (self.saw, self.drill))
        self.assertEqual([label.value for label in labels], [saw, drill, saw])
        self.assertEqual([label.name for label in labels], ["Saw", "Drill", "Saw"])
        self.assertTrue(all(label.label_code for label in labels))

    def test_the_labels_can_be_rendered(self):
        label = make_labels([self.drill], WITH_NAME, False)[0]
        image = render_label(label, WITH_NAME.layout, WITH_NAME.media).image
        self.assertEqual((image.mode, image.height), ("1", 454))

    def test_the_code_has_the_grouping_of_the_inventory_or_the_chosen_one(self):
        code = get_or_create_label(self.drill).code
        self.assertEqual(make_labels([self.drill], OPTIONS, False)[0].identifier, "-".join(code[i:i + 2] for i in range(0, 8, 2)))
        chosen = LabelOptions("tze-36-360", "large", grouping="none")
        self.assertEqual(make_labels([self.drill], chosen, False)[0].identifier, code)

    def test_the_code_holds_the_scan_url_if_the_instance_wants_it(self):
        label = make_labels([self.drill], OPTIONS, True)[0]
        # In capitals, which a QR code stores in less room.
        self.assertEqual(label.value, f"HTTPS://INVENTORY.EXAMPLE/I/{Label.objects.get(entry=self.drill).code}")

    def test_a_preview_creates_no_codes(self):
        label = make_labels([self.drill], OPTIONS, False, preview=True)[0]
        self.assertEqual((len(label.value), len(label.identifier), label.label_code), (8, 11, True))
        self.assertFalse(Label.objects.exists())

    def test_a_preview_shows_the_code_an_entry_has(self):
        code = get_or_create_label(self.drill).code
        self.assertEqual(make_labels([self.drill], OPTIONS, False, preview=True)[0].value, code)

    def test_no_code_is_created_if_one_of_the_names_cant_be_printed(self):
        self.saw.name = "鋸"
        self.saw.save()
        with self.assertRaises(LabelError) as caught:
            make_labels([self.drill, self.saw], WITH_NAME, False)
        self.assertEqual(caught.exception.characters, "鋸")
        self.assertFalse(Label.objects.exists())

    def test_the_identifier_needs_no_code(self):
        labels = make_labels([self.drill], LabelOptions("tze-36-360", "large", content="identifier"), False)
        self.assertEqual((labels[0].identifier, labels[0].label_code), (self.drill.identifier, False))
        self.assertFalse(Label.objects.exists())

    def test_nothing_gives_nothing(self):
        self.assertEqual(make_labels([], OPTIONS, False), [])


class ReadLabelOptionsTests(TestCase):
    def test_the_defaults(self):
        self.assertEqual(read_label_options({}), LabelOptions("tze-36-360", "large", False, "label_code", None))

    def test_a_fixed_label_size_wins_over_the_one_of_the_request(self):
        options = read_label_options({"media": "tze-36-360"}, media="tze-9-360")
        self.assertEqual((options.media, options.layout), ("tze-9-360", "narrow"))
        # The layout has to fit the fixed size, not the one of the request.
        with self.assertRaises(APIException):
            read_label_options({"media": "tze-36-360", "layout": "compact"}, media="tze-9-360")

    def test_invalid_options_are_refused(self):
        for data in ({"media": "a4"}, {"layout": "narrow"}, {"name": "yes"}, {"content": "name"}, {"grouping": "3-3"}):
            with self.subTest(data=data), self.assertRaises(APIException):
                read_label_options(data)

    def test_the_selection_is_a_list_with_a_limit(self):
        self.assertEqual(read_label_uuids({"uuids": ["a", "b"]}), ["a", "b"])
        for uuids in (None, [], "a", ["a"] * (MAX_LABELS + 1)):
            with self.subTest(uuids=uuids), self.assertRaises(APIException):
                read_label_uuids({"uuids": uuids})


# Only in this fork: labels of codes that belong to no entry yet, and labels that list what is in a box, shelf or area.


@override_settings(APP_URL="https://inventory.example")
class MakeLabelsOfCodesTests(TestCase):
    def setUp(self):
        self.inventory = Inventory.objects.create(name="Workshop", label_code_grouping="2-2-2-2")
        self.drill, self.saw = (
            InventoryEntry.objects.create(name=name, type="article", inventory=self.inventory) for name in ("Drill", "Saw")
        )

    def test_one_label_for_each_item_in_their_order(self):
        code = generate_label_code()
        labels = make_labels([self.saw, code, self.drill, self.saw], LabelOptions("tze-36-360", "large", name=True), False)
        saw, drill = (Label.objects.get(entry=entry).code for entry in (self.saw, self.drill))
        self.assertEqual([label.value for label in labels], [saw, code, drill, saw])
        self.assertEqual([label.name for label in labels], ["Saw", "", "Drill", "Saw"])

    def test_a_bare_code_has_the_default_grouping_or_the_chosen_one(self):
        self.assertEqual(make_labels(["G65JJKSJ"], OPTIONS, False), [LabelContent("G65JJKSJ", "G65J-JKSJ", label_code=True)])
        chosen = LabelOptions("tze-36-360", "large", grouping="none")
        self.assertEqual(make_labels(["G65JJKSJ"], chosen, False)[0].identifier, "G65JJKSJ")
        self.assertFalse(Label.objects.exists())

    def test_an_entry_has_the_grouping_of_its_inventory(self):
        code = get_or_create_label(self.drill).code
        self.assertEqual(make_labels([self.drill], OPTIONS, False)[0].identifier, "-".join(code[i:i + 2] for i in range(0, 8, 2)))

    def test_a_preview_creates_no_codes(self):
        label = make_labels([self.drill], OPTIONS, False, preview=True)[0]
        self.assertEqual((len(label.value), label.label_code), (8, True))
        self.assertFalse(Label.objects.exists())

    def test_no_code_is_created_if_one_of_the_names_cant_be_printed(self):
        self.saw.name = "鋸"
        self.saw.save()
        with self.assertRaises(LabelError) as caught:
            make_labels([self.drill, self.saw], LabelOptions("tze-36-360", "large", name=True), False)
        self.assertEqual(caught.exception.characters, "鋸")
        self.assertFalse(Label.objects.exists())

    def test_the_identifier_needs_no_code(self):
        labels = make_labels([self.drill], LabelOptions("tze-36-360", "large", content="identifier"), False)
        self.assertEqual((labels[0].identifier, labels[0].label_code), (self.drill.identifier, False))
        self.assertFalse(Label.objects.exists())

    def test_nothing_gives_nothing(self):
        self.assertEqual(make_labels([], OPTIONS, False), [])

    def test_a_fixed_label_size_wins_over_the_one_of_the_request(self):
        options = read_label_options({"media": "tze-36-360"}, media="tze-9-360")
        self.assertEqual((options.media, options.layout), ("tze-9-360", "narrow"))
        with self.assertRaises(APIException):
            read_label_options({"layout": "compact"}, media="tze-9-360")


@override_settings(APP_URL="https://inventory.example")
class ContentsOnLabelsTests(TestCase):
    def setUp(self):
        self.inventory = Inventory.objects.create(name="Workshop")
        self.area = self.entry("Cellar", "area")
        self.box = self.entry("Camping", "box", self.area)
        for name, kind in (("Tent", "article"), ("Cooking", "box"), ("axe", "article")):
            setattr(self, name.lower(), self.entry(name, kind, self.box))
        self.entry("Stove", "article", self.cooking)

    def entry(self, name, kind, parent=None):
        return InventoryEntry.objects.create(name=name, type=kind, parent=parent, inventory=self.inventory)

    def labels(self, *entries, media="tze-36-360", layout="large", preview=False, **options):
        return make_labels(entries, LabelOptions(media, layout, contents=True, **options), False, preview=preview)

    def test_the_first_level_in_the_order_of_the_pdf(self):
        label = self.labels(self.box)[0]
        self.assertEqual((label.lines, label.more, label.name), (("axe", "Tent", "Cooking"), 0, ""))
        self.assertEqual(label.value, Label.objects.get().code)

    def test_each_container_has_its_own(self):
        area, box = self.labels(self.area, self.box, name=True)
        self.assertEqual((area.name, area.lines), ("Cellar", ("Camping",)))
        self.assertEqual((box.name, box.lines), ("Camping", ("axe", "Tent", "Cooking")))

    def test_what_doesnt_fit_is_counted(self):
        for number in range(300):
            self.entry(f"Screw {number:03}", "article", self.box)
        label = self.labels(self.box, media="tze-9-360", layout="narrow")[0]
        self.assertEqual(label.lines[:2], ("axe", "Screw 000"))
        self.assertEqual(len(label.lines) + label.more, 303)
        # It is cut for the tape, so a print job doesn't store hundreds of names.
        self.assertEqual(fit_names(label.lines, label.more, "tze-9-360"), (label.lines, label.more))

    def test_an_empty_container_and_labels_without_the_option(self):
        empty = self.entry("Empty", "box", self.area)
        self.assertEqual((self.labels(empty)[0].lines, self.labels(empty)[0].more), ((), 0))
        self.assertEqual(make_labels([self.box], OPTIONS, False)[0].lines, ())

    def test_characters_the_font_lacks_dont_keep_the_list_from_being_printed(self):
        self.entry("工具", "article", self.box)
        self.box.name = "箱 A"
        self.box.save()
        label = self.labels(self.box, name=True)[0]
        self.assertEqual((label.name, label.lines), ("? A", ("axe", "Tent", "??", "Cooking")))
        with self.assertRaises(LabelError):
            make_labels([self.box], LabelOptions("tze-36-360", "large", name=True), False)

    def test_only_containers_have_contents(self):
        for items in ([self.tent], [self.box, self.tent], [generate_label_code()]):
            with self.subTest(items=items), self.assertRaises(APIException) as caught:
                self.labels(*items)
            self.assertEqual(caught.exception.status_code, 400)
        self.assertFalse(Label.objects.exists())

    def test_a_preview_creates_no_codes(self):
        self.assertEqual(self.labels(self.box, preview=True, name=True)[0].lines, ("axe", "Tent", "Cooking"))
        self.assertFalse(Label.objects.exists())

    def test_with_the_identifier(self):
        label = self.labels(self.box, content="identifier")[0]
        self.assertEqual((label.value, label.lines), (self.box.identifier, ("axe", "Tent", "Cooking")))

    def test_the_option_is_a_boolean_and_off(self):
        self.assertIs(read_label_options({}).contents, False)
        self.assertIs(read_label_options({"contents": True}).contents, True)
        for value in ("yes", 1, None, ["axe"]):
            with self.subTest(value=value), self.assertRaises(APIException):
                read_label_options({"contents": value})
