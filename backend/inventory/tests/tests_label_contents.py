from django.test import TestCase, override_settings
from rest_framework.exceptions import APIException

from ..label_codes import generate_label_code, get_or_create_label
from ..label_contents import LabelOptions, make_labels, read_label_options
from ..labels import LabelContent, LabelError
from ..models import Inventory, InventoryEntry, Label

OPTIONS = LabelOptions("tze-36-360", "large")


@override_settings(APP_URL="https://inventory.example")
class MakeLabelsTests(TestCase):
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
