"""The names of what is in a box on its label: below each other, in columns, and "+12" for the rest."""

from io import BytesIO
from unittest import skipIf
from zipfile import ZipFile

from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image, ImageChops
from rest_framework.test import APIClient

from account_auth.models import CustomUser, UserAPIKey

from ..labels import (
    MAX_LINES_MM,
    MEDIA,
    MIN_LINE_CAP_MM,
    NAME_PITCH,
    LabelContent,
    LabelError,
    fit_names,
    font,
    line_cells,
    line_columns,
    line_rows,
    render_label,
)
from ..models import Inventory, InventoryEntry, Label

try:
    import zxingcpp
except ImportError:
    zxingcpp = None

URL = "HTTPS://INVENTORY.EXAMPLE/I/G65JJKSJ"
SHORT = ("Tent", "Stove", "Pan", "Rope", "Lamp", "Axe", "Cups", "Mat") * 5
LONG = tuple(f"Cordless drill Säge ÄÖÜ gjpqy with a long name, number {number}" for number in range(40))
UNPRINTABLE = ("工具 box", "Hammer 🔨", "鋸", "Łódź") * 10
LISTS = {"short": SHORT, "long": LONG, "unprintable": UNPRINTABLE, "few": ("Tent", "Säge"), "one": ("Tent",)}
# Only tape gets longer by a list. A label with a fixed size takes none.
TAPES = {media: profile for media, profile in MEDIA.items() if profile.size is None}
FIXED = {media: profile for media, profile in MEDIA.items() if profile.size is not None}


def draw(media, layout, names=(), more=0, name="Camping gear"):
    return render_label(LabelContent(URL, "G65J-JKSJ", name, True, tuple(names), more), layout, media).image


def every_label(sizes=TAPES):
    for media, profile in sizes.items():
        for layout in profile.layouts:
            yield media, profile, layout


class LineTests(SimpleTestCase):
    def test_lines_and_the_height_of_their_letters_on_each_tape(self):
        expected = {"tze-36-360": 9, "tze-24-360": 6, "tze-18-360": 4, "tze-12-360": 3, "tze-9-360": 2}
        self.assertEqual(sorted(expected), sorted(TAPES))
        for media, profile in TAPES.items():
            with self.subTest(media=media):
                rows, font_size = line_rows(profile)
                self.assertEqual(rows, expected[media])
                # In dots as they are printed, not as the size of the font promises them.
                top, bottom = font(font_size).getbbox("H", anchor="ls")[1::2]
                self.assertGreaterEqual((bottom - top) * 25.4 / profile.dpi, MIN_LINE_CAP_MM)

    def test_the_lines_come_after_the_label_and_dont_change_it(self):
        for media, _, layout in every_label():
            for name in ("", "Camping gear"):
                plain = draw(media, layout, name=name)
                for key, names in LISTS.items():
                    with self.subTest(media=media, layout=layout, name=name, names=key):
                        listed = draw(media, layout, names, name=name)
                        self.assertGreater(listed.width, plain.width)
                        self.assertEqual(listed.height, plain.height)
                        self.assertEqual(listed.crop((0, 0, *plain.size)).tobytes(), plain.tobytes())

    def test_without_lines_the_label_stays_as_it_is(self):
        for media, _, layout in every_label(MEDIA):
            with self.subTest(media=media, layout=layout):
                old = render_label(LabelContent(URL, "G65J-JKSJ", "Drill", True), layout, media).image
                self.assertEqual(draw(media, layout, name="Drill").tobytes(), old.tobytes())

    def test_a_label_with_a_fixed_size_takes_no_list(self):
        self.assertGreater(len(FIXED), 0)
        for media, _, layout in every_label(FIXED):
            for names, more in ((("Tent",), 0), ((), 3)):
                with self.subTest(media=media, layout=layout, names=names, more=more), self.assertRaises(LabelError):
                    draw(media, layout, names, more)

    def test_the_list_is_at_most_10_cm_long(self):
        for media, profile, layout in every_label():
            for key, names in LISTS.items():
                with self.subTest(media=media, layout=layout, names=key):
                    longer = draw(media, layout, names).width - draw(media, layout).width
                    # The rest is the blank tape around it and the line before it.
                    self.assertLess(longer * 25.4 / profile.dpi, MAX_LINES_MM + 6)

    def test_letters_arent_cut_at_the_edges_of_the_tape(self):
        for media, _, layout in every_label():
            with self.subTest(media=media, layout=layout):
                rows, font_size = line_rows(MEDIA[media])
                plain, listed = draw(media, layout), draw(media, layout, ["ǘẤÅșgç"] * rows)
                ink = ImageChops.invert(listed.convert("L").crop((plain.width + 40, 0, *listed.size))).getbbox()
                # From the top of the first line to the bottom of the last one. Grey edges can become white.
                _, top, _, bottom = font(font_size).getbbox("ǘẤÅșgç", anchor="ls")
                baselines = (rows - 1) * NAME_PITCH * font_size
                self.assertAlmostEqual(ink[3] - ink[1], bottom - top + baselines, delta=2)

    def test_all_names_or_the_first_ones_and_how_many_are_left(self):
        for media in TAPES:
            for key, names in LISTS.items():
                with self.subTest(media=media, names=key):
                    shown, more = fit_names(names, 0, media)
                    self.assertGreater(len(shown), 0)
                    self.assertEqual(len(shown) + more, len(names))
                    self.assertEqual(fit_names(shown, more, media), (shown, more))
        self.assertEqual(fit_names(("Tent", "Säge"), 0, "tze-9-360"), (("Tent", "Säge"), 0))
        self.assertEqual(line_cells(("Tent",), 12), ["Tent", "+12"])
        self.assertEqual(fit_names((), 0, "tze-9-360"), ((), 0))

    def test_columns_are_filled_one_after_the_other(self):
        columns = [cells for cells, _ in line_columns(line_cells(SHORT[:7], 3), MEDIA["tze-12-360"])]
        self.assertEqual(columns, [["Tent", "Stove", "Pan"], ["Rope", "Lamp", "Axe"], ["Cups", "+3"]])

    def test_a_long_name_leaves_room_for_a_second_column(self):
        for media, profile in TAPES.items():
            with self.subTest(media=media):
                shown, more = fit_names(LONG, 0, media)
                self.assertTrue(all(name.endswith("…") for name in shown))
                self.assertEqual(len(line_columns(line_cells(shown, more), profile)), 2)

    def test_a_long_name_isnt_cut_within_a_letter(self):
        # There is no single character for this letter with its accent, so it stays two.
        shown, _ = fit_names(("q\u0301" * 60,), 0, "tze-36-360")
        self.assertTrue(shown[0].endswith("q\u0301…"), shown)

    def test_characters_without_glyph(self):
        self.assertEqual(fit_names(("工具  box\n",), 0, "tze-36-360"), (("?? box",), 0))
        self.assertEqual(draw("tze-36-360", "large", ["工具"]).tobytes(), draw("tze-36-360", "large", ["??"]).tobytes())

    def test_on_another_tape_there_are_less_names(self):
        shown, more = fit_names(SHORT, 0, "tze-36-360")
        fewer, left = fit_names(shown, more, "tze-9-360")
        self.assertLess(len(fewer), len(shown))
        self.assertEqual(len(fewer) + left, len(SHORT))

    @skipIf(zxingcpp is None, "Needs zxing-cpp.")
    def test_the_code_can_be_read(self):
        for media, _, layout in every_label():
            for key, names in LISTS.items():
                for name in ("", "Camping gear"):
                    with self.subTest(media=media, layout=layout, names=key, name=name):
                        image = draw(media, layout, names, name=name)
                        # The unprinted edge of the tape is white as well.
                        tape = Image.new("L", (image.width + 80, image.height + 80), 255)
                        tape.paste(image.convert("L"), (40, 40))
                        self.assertEqual([code.text for code in zxingcpp.read_barcodes(tape)], [URL])


@override_settings(APP_URL="https://inventory.example")
class ContentsLabelViewTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(username="tape")
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.user)
        self.area = self.entry("Attic", "area")
        self.box = self.entry("Camping", "box", self.area)
        self.tent = self.entry("Tent", "article", self.box)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def entry(self, name, kind, parent=None):
        return InventoryEntry.objects.create(name=name, type=kind, parent=parent, inventory=self.inventory)

    def post(self, *entries, client=None, **options):
        data = {"uuids": [str(entry.pk) for entry in entries], **options}
        return (client or self.client).post("/api/codes/label-printer/", data, format="json")

    def test_the_label_lists_the_contents(self):
        for media, profile, layout in every_label():
            with self.subTest(media=media, layout=layout):
                options = {"media": media, "layout": layout, "name": True}
                plain, listed = self.post(self.box, **options), self.post(self.box, contents=True, **options)
                self.assertEqual((plain.status_code, listed.status_code), (200, 200))
                self.assertEqual(listed["Content-Type"], "image/png")
                label = LabelContent(
                    f"HTTPS://INVENTORY.EXAMPLE/I/{Label.objects.get().code}", self.printed_code(), "Camping", True, ("Tent",),
                )
                image = Image.open(BytesIO(listed.content))
                self.assertEqual(image.convert("1").tobytes(), render_label(label, layout, media).image.tobytes())
                self.assertEqual(image.height, profile.print_dots)
                self.assertEqual(self.post(self.box, contents=False, **options).content, plain.content)

    def printed_code(self):
        code = Label.objects.get().code
        return f"{code[:4]}-{code[4:]}"

    def test_a_label_with_a_fixed_size_lists_no_contents(self):
        for media, _, layout in every_label(FIXED):
            with self.subTest(media=media, layout=layout):
                options = {"media": media, "layout": layout, "name": True, "preview": True}
                self.assertEqual(self.post(self.box, **options).status_code, 200)
                response = self.post(self.box, contents=True, **options)
                self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid_parameter"))
                self.assertEqual(response.json()["params"]["parameter"], "contents")
        self.assertFalse(Label.objects.exists())

    def test_several_containers_come_as_an_archive(self):
        response = self.post(self.area, self.box, contents=True)
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertEqual(len(ZipFile(BytesIO(response.content)).namelist()), 2)

    def test_an_article_in_the_selection_is_refused(self):
        for entries in ((self.tent,), (self.box, self.tent)):
            response = self.post(*entries, contents=True)
            self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid_parameter"))
            self.assertEqual(response.json()["params"]["parameter"], "contents")
        self.assertEqual(self.post(self.box, contents="yes").status_code, 400)
        self.assertFalse(Label.objects.exists())

    def test_a_preview_creates_no_code(self):
        self.assertEqual(self.post(self.box, contents=True, preview=True).status_code, 200)
        self.assertFalse(Label.objects.exists())

    def test_access_is_as_without_contents(self):
        _, secret = UserAPIKey.objects.create_key(name="printer", user=self.user, scope="read")
        client = APIClient()
        self.assertEqual(self.post(self.box, contents=True, client=client).status_code, 401)
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertEqual(self.post(self.box, contents=True, client=client).status_code, 200)
        self.inventory.users.remove(self.user)
        self.assertEqual(self.post(self.box, contents=True).json()["code"], "inaccessible_items")
