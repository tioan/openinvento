"""Labels on sticker sheets, rolls and paper to cut out: the options, and where everything is in the PDF."""

import json
import re
import zlib
from base64 import a85decode
from itertools import pairwise
from typing import NamedTuple
from unittest import skipIf

from django.test import SimpleTestCase, TestCase, override_settings
from PIL import ImageOps
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, InventoryRole, UserAPIKey
from account_auth.roles import add_member
from openinvento.api_errors import exception_handler
from test_support import CREDENTIAL

from ..labels import ADVANCE, LabelContent, LabelError, qr_matrix
from ..models import Inventory, InventoryEntry, Label
from ..sheets import (
    EDGE_MM,
    FORMATS,
    MIN_MODULE_MM,
    OWN_LIMITS,
    SheetOptions,
    check_sheet,
    formats_data,
    label_layout,
    read_sheet_options,
    sheet_pdf,
    sheet_test_pdf,
)

try:
    import pypdfium2
    import zxingcpp
except ImportError:
    pypdfium2 = zxingcpp = None

URL = "HTTPS://INVENTORY.EXAMPLE.ORG/I/{}"
LONG_NAME = "Säge ÄÖÜ gjpqy with a name that goes on and on, much longer than any label is wide, number 7 of 12"
MM = 72 / 25.4
OWN = {
    "page_width": 210, "page_height": 297, "columns": 3, "rows": 8, "label_width": 70, "label_height": 36,
    "left": 0, "top": 4.5, "pitch_x": 70, "pitch_y": 36,
}


def contents(count, name="", first=0):
    return [
        LabelContent(URL.format(f"{number:04d}WXYZ"), f"{number:04d}-WXYZ", name, label_code=True)
        for number in range(first, first + count)
    ]


# region Reading the PDF


class Box(NamedTuple):
    """In mm from the top left corner of the page."""

    left: float
    top: float
    right: float
    bottom: float

    @property
    def centre(self):
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2


class DrawnLabel(NamedTuple):
    code: Box
    texts: list[Box]


class DrawnPage(NamedTuple):
    width: float
    height: float
    labels: list[DrawnLabel]
    # What is drawn outside of the labels: lines and rectangles.
    lines: list[Box]
    rectangles: list[Box]


NUMBER = r"-?[\d.]+"


def around(boxes):
    return Box(
        min(box.left for box in boxes), min(box.top for box in boxes),
        max(box.right for box in boxes), max(box.bottom for box in boxes),
    )


def rectangles_in(operators, height):
    found = []
    for x, y, width, high in re.findall(rf"({NUMBER}) ({NUMBER}) ({NUMBER}) ({NUMBER}) re\b", operators):
        x, y, width, high = float(x) / MM, float(y) / MM, float(width) / MM, float(high) / MM
        found.append(Box(x, height - y - high, x + width, height - y))
    return found


def texts_in(operators, height):
    """The lines of text, as wide as their characters and as high as capitals with accents and tails below the line."""
    found = []
    for x, y, size, text in re.findall(
        rf"BT 1 0 0 1 ({NUMBER}) ({NUMBER}) Tm /\S+ ({NUMBER}) Tf .*?\((.*)\) Tj", operators,
    ):
        x, baseline, size = float(x) / MM, height - float(y) / MM, float(size) / MM
        characters = len(re.sub(r"\\(\d{3}|.)", "_", text))
        found.append(Box(x, baseline - 0.74 * size, x + characters * ADVANCE * size, baseline + 0.2 * size))
    return found


def drawn_pages(pdf):
    """What the pages show, read from their drawing operators. Every label is between a q and a Q."""
    objects = dict(re.findall(rb"(?:^|\n)(\d+) 0 obj\s(.*?)\nendobj", pdf, re.DOTALL))
    kids = next(re.search(rb"/Kids \[(.*?)\]", body, re.DOTALL)[1] for body in objects.values() if b"/Kids" in body)
    pages = []
    for number in re.findall(rb"(\d+) 0 R", kids):
        page = objects[number]
        box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", page)
        width, height = (float(value) / MM for value in box.groups())
        content = objects[re.search(rb"/Contents (\d+) 0 R", page)[1]]
        stream = re.search(rb"stream\r?\n(.*?)endstream", content, re.DOTALL)[1].strip()
        operators = zlib.decompress(a85decode(stream.removesuffix(b"~>"))).decode("latin-1")
        labels = [
            DrawnLabel(around(rectangles_in(label, height)), texts_in(label, height))
            for label in re.findall(r"(?:^|\n)q\n(.*?)\nQ(?=\n|$)", operators, re.DOTALL)
        ]
        rest = re.sub(r"(?:^|\n)q\n(.*?)\nQ(?=\n|$)", "\n", operators, flags=re.DOTALL)
        lines = []
        for values in re.findall(rf"n ({NUMBER}) ({NUMBER}) m ({NUMBER}) ({NUMBER}) l S", rest):
            x1, y1, x2, y2 = (float(value) / MM for value in values)
            lines.append(Box(min(x1, x2), height - max(y1, y2), max(x1, x2), height - min(y1, y2)))
        pages.append(DrawnPage(width, height, labels, lines, rectangles_in(rest, height)))
    return pages


# endregion


class FormatTests(SimpleTestCase):
    def test_the_measures_from_the_makers_drawings(self):
        measures = {
            sheet.id: (
                sheet.columns, sheet.rows, sheet.label_width, sheet.label_height,
                sheet.left, sheet.top, sheet.pitch_x, sheet.pitch_y,
            )
            for sheet in FORMATS.values() if sheet.kind != "paper"
        }
        self.assertEqual(measures, {
            "herma-10107": (6, 11, 25.4, 25.4, 16.1, 8.8, 30.48, 25.4),
            "herma-10108": (4, 6, 40, 40, 15, 13.5, 46, 46),
            "herma-4346": (4, 12, 45.7, 21.2, 9.75, 21.5, 48.26, 21.167),
            "herma-10003": (5, 16, 35.6, 16.9, 11.02, 13.06, 38.1, 16.93),
            "herma-10001": (7, 27, 25.4, 10, 8.48, 13.5, 27.94, 10),
            "roll-dk11209": (1, 1, 62, 29, 0, 0, 62, 29),
            "roll-dk11201": (1, 1, 90, 29, 0, 0, 90, 29),
            "roll-dk11221": (1, 1, 23, 23, 0, 0, 23, 23),
            "roll-57x32": (1, 1, 57, 32, 0, 0, 57, 32),
        })

    def test_every_format_passes_the_checks_of_an_own_one(self):
        for sheet in FORMATS.values():
            with self.subTest(sheet=sheet.id):
                own = {name: getattr(sheet, name) for name in OWN_LIMITS}
                read = read_sheet_options({"format": "own", "own": own}).format
                self.assertEqual({name: getattr(read, name) for name in OWN_LIMITS}, own)

    def test_paper_has_margins_and_labels_side_by_side(self):
        paper = [sheet for sheet in FORMATS.values() if sheet.kind == "paper"]
        self.assertEqual(
            {sheet.id: (sheet.columns, sheet.rows) for sheet in paper},
            {"paper-a4-32": (4, 8), "paper-a4-8": (2, 4), "paper-a5-8": (2, 4), "paper-letter-32": (4, 8)},
        )
        for sheet in paper:
            with self.subTest(sheet=sheet.id):
                self.assertEqual((sheet.pitch_x, sheet.pitch_y), (sheet.label_width, sheet.label_height))
                for start, count, label, page in (
                    (sheet.left, sheet.columns, sheet.label_width, sheet.page_width),
                    (sheet.top, sheet.rows, sheet.label_height, sheet.page_height),
                ):
                    self.assertGreaterEqual(start, 8)
                    self.assertAlmostEqual(page - start - count * label, start, 2)

    def test_the_data_for_clients(self):
        data = json.loads(json.dumps(formats_data()))
        self.assertEqual([sheet["id"] for sheet in data["formats"]], list(FORMATS))
        by_id = {sheet["id"]: sheet for sheet in data["formats"]}
        self.assertEqual(by_id["herma-10107"], {
            "id": "herma-10107", "name": "Herma 10107", "kind": "sheet", "page_width": 210, "page_height": 297,
            "columns": 6, "rows": 11, "label_width": 25.4, "label_height": 25.4, "left": 16.1, "top": 8.8,
            "pitch_x": 30.48, "pitch_y": 25.4, "similar": [], "measured": False,
        })
        self.assertEqual(by_id["herma-4346"]["similar"], ["Avery L4736"])
        self.assertFalse(any(sheet["measured"] for sheet in data["formats"]))
        self.assertEqual(data["own"]["label_width"], {"min": 8, "max": 450})
        self.assertEqual(data["max_shift"], 10)


class OptionTests(SimpleTestCase):
    def assert_refused(self, parameter, data):
        with self.subTest(parameter=parameter, data=data):
            response = self.client_error(data)
            self.assertEqual(response["code"], "invalid_parameter")
            self.assertEqual(response["params"]["parameter"], parameter)
            # Limits have to be valid JSON for the answer.
            json.dumps(response, allow_nan=False)

    @staticmethod
    def client_error(data):
        try:
            read_sheet_options(data)
        except APIException as error:
            return exception_handler(error, {}).data
        return {"code": "accepted", "params": {"parameter": None}}

    def test_the_defaults(self):
        self.assertEqual(read_sheet_options({"format": "herma-10107"}), SheetOptions(FORMATS["herma-10107"], 1, 0, 0))

    def test_all_options(self):
        options = read_sheet_options({"format": "herma-10107", "start": 66, "shift_right": -10, "shift_down": 0.3})
        self.assertEqual(options, SheetOptions(FORMATS["herma-10107"], 66, -10, 0.3))

    def test_an_own_format(self):
        sheet = read_sheet_options({"format": "own", "own": OWN}).format
        self.assertEqual((sheet.id, sheet.kind, sheet.labels), ("own", "sheet", 24))
        self.assertEqual(sheet.position(4), (70, 40.5))

    def test_a_single_label_needs_no_pitch(self):
        own = {**OWN, "columns": 1, "rows": 1, "pitch_x": 0, "pitch_y": 0}
        self.assertEqual(read_sheet_options({"format": "own", "own": own}).format.labels, 1)

    def test_bad_options(self):
        for data in (None, [], "herma-10107", 1):
            self.assert_refused("sheet", data)
        for bad in (None, "", "herma-1", 10107, ["herma-10107"], {}, True):
            self.assert_refused("format", {"format": bad})
        for bad in (0, -1, 67, 1.5, 1.0, "1", True, None, [], float("nan"), 10**400):
            self.assert_refused("start", {"format": "herma-10107", "start": bad})
        self.assert_refused("start", {"format": "roll-dk11209", "start": 2})
        for name in ("shift_right", "shift_down"):
            for bad in (10.1, -10.1, 0.25, "1", True, None, float("nan"), float("inf"), 10**400):
                self.assert_refused(name, {"format": "herma-10107", name: bad})

    def test_bad_measures_of_an_own_format(self):
        for bad in (None, [], "own", 5):
            self.assert_refused("own", {"format": "own", "own": bad})
        self.assert_refused("own", {"format": "own"})
        for name in OWN:
            missing = {key: value for key, value in OWN.items() if key != name}
            self.assert_refused(f"own.{name}", {"format": "own", "own": missing})
            for bad in (None, "20", True, [], -1, -0.1, float("nan"), float("inf"), float("-inf"), 10**400):
                self.assert_refused(f"own.{name}", {"format": "own", "own": {**OWN, name: bad}})
        for name, bad in (
            ("page_width", 9.9), ("page_width", 450.1), ("page_height", 9), ("page_height", 451),
            ("label_width", 7.9), ("label_height", 7.9), ("columns", 0), ("rows", 0), ("columns", 3.0), ("rows", 2.5),
            # Labels on top of each other.
            ("pitch_x", 69.9), ("pitch_y", 35), ("pitch_x", 0),
            # Labels outside of the page.
            ("columns", 4), ("rows", 9), ("left", 141), ("top", 262),
        ):
            self.assert_refused(f"own.{name}", {"format": "own", "own": {**OWN, name: bad}})
        self.assert_refused("own.label_width", {"format": "own", "own": {**OWN, "label_width": 211, "pitch_x": 211}})

    def test_too_many_labels(self):
        own = {
            "page_width": 450, "page_height": 450, "columns": 50, "rows": 21, "label_width": 8, "label_height": 8,
            "left": 0, "top": 0, "pitch_x": 9, "pitch_y": 9,
        }
        self.assert_refused("own.rows", {"format": "own", "own": own})
        self.assertEqual(read_sheet_options({"format": "own", "own": {**own, "rows": 20}}).format.labels, 1000)


class SheetPdfTests(SimpleTestCase):
    def assert_near(self, first, second, delta=0.001):
        for one, other in zip(first, second, strict=True):
            self.assertAlmostEqual(one, other, delta=delta)

    def draw(self, sheet, count, name="", **options):
        return drawn_pages(sheet_pdf(contents(count, name), SheetOptions(sheet, **options)).read())

    def test_every_label_is_where_the_format_has_it(self):
        for sheet in FORMATS.values():
            for name in ("", "Drill", LONG_NAME):
                with self.subTest(sheet=sheet.id, name=name):
                    page, = self.draw(sheet, sheet.labels, name)
                    self.assert_near((page.width, page.height), (sheet.page_width, sheet.page_height))
                    self.assertEqual(len(page.labels), sheet.labels)
                    first = page.labels[0].code
                    for index, label in enumerate(page.labels):
                        row, column = index // sheet.columns, index % sheet.columns
                        left = sheet.left + column * sheet.pitch_x
                        top = sheet.top + row * sheet.pitch_y
                        # The QR code is at the same place of each label.
                        self.assert_near(
                            (label.code.left - left, label.code.top - top), (first.left - sheet.left, first.top - sheet.top),
                        )
                        for part in (label.code, *label.texts):
                            self.assertGreaterEqual(part.left, left + EDGE_MM - 0.001)
                            self.assertGreaterEqual(part.top, top + EDGE_MM - 0.001)
                            self.assertLessEqual(part.right, left + sheet.label_width - EDGE_MM + 0.001)
                            self.assertLessEqual(part.bottom, top + sheet.label_height - EDGE_MM + 0.001)

    def test_the_quiet_zone_is_blank_and_no_text_overlaps(self):
        for sheet in FORMATS.values():
            for name in ("", LONG_NAME):
                with self.subTest(sheet=sheet.id, name=name):
                    layout = label_layout(contents(1)[0], sheet, bool(name))
                    label = self.draw(sheet, 1, name)[0].labels[0]
                    # Only the smallest label has less than four modules.
                    quiet = (2 if sheet.id == "herma-10001" else 4) * layout.module - 0.001
                    free = Box(
                        label.code.left - quiet, label.code.top - quiet, label.code.right + quiet, label.code.bottom + quiet,
                    )
                    self.assertGreaterEqual(free.left, sheet.left)
                    self.assertGreaterEqual(free.top, sheet.top)
                    self.assertLessEqual(free.right, sheet.left + sheet.label_width)
                    self.assertLessEqual(free.bottom, sheet.top + sheet.label_height)
                    self.assertGreaterEqual(len(label.texts), 2 if name else 1)
                    for text in label.texts:
                        self.assertTrue(text.left >= free.right or text.top >= free.bottom)
                    for upper, lower in pairwise(label.texts):
                        self.assertLess(upper.bottom, lower.top + 0.001)

    def test_module_size_and_error_correction(self):
        found = {}
        for sheet in FORMATS.values():
            layout = label_layout(contents(1)[0], sheet, named=False)
            found[sheet.id] = (layout.level, round(layout.module, 2), layout.centred)
            side = len(qr_matrix(contents(1)[0].value, layout.level)) * layout.module
            code = self.draw(sheet, 1)[0].labels[0].code
            self.assert_near((code.right - code.left, code.bottom - code.top), (side, side))
        self.assertEqual(found, {
            "herma-10107": ("H", 0.54, True),
            "herma-10108": ("H", 0.86, True),
            "herma-4346": ("H", 0.52, False),
            "herma-10003": ("Q", 0.46, False),
            "herma-10001": ("L", 0.32, False),
            "roll-dk11209": ("H", 0.71, False),
            "roll-dk11201": ("H", 0.71, False),
            "roll-dk11221": ("H", 0.48, True),
            "roll-57x32": ("H", 0.78, False),
            "paper-a4-32": ("H", 0.74, True),
            "paper-a4-8": ("H", 1.53, True),
            "paper-a5-8": ("H", 1.03, True),
            "paper-letter-32": ("H", 0.68, True),
        })

    def test_start_shift_and_pages(self):
        for sheet in FORMATS.values():
            with self.subTest(sheet=sheet.id):
                start = min(sheet.labels, sheet.columns + 2)
                plain = self.draw(sheet, 1)[0].labels[0].code
                pages = self.draw(sheet, sheet.labels + 1, start=start, shift_right=1.5, shift_down=-0.7)
                self.assertEqual(
                    [len(page.labels) for page in pages],
                    [sheet.labels - start + 1, start] if start > 1 else [1, 1],
                )
                codes = [(index, label) for index, label in enumerate(pages[0].labels, start - 1)]
                codes += list(enumerate(pages[1].labels))
                for index, label in codes:
                    row, column = index // sheet.columns, index % sheet.columns
                    self.assert_near(
                        (label.code.left, label.code.top),
                        (plain.left + column * sheet.pitch_x + 1.5, plain.top + row * sheet.pitch_y - 0.7),
                    )

    def test_the_page_count(self):
        sheet = FORMATS["herma-10108"]
        for count, start, pages in ((1, 1, 1), (24, 1, 1), (25, 1, 2), (1, 24, 1), (2, 24, 2), (48, 2, 3)):
            with self.subTest(count=count, start=start):
                self.assertEqual(len(self.draw(sheet, count, start=start)), pages)

    def test_only_paper_has_marks(self):
        for sheet in FORMATS.values():
            with self.subTest(sheet=sheet.id):
                for page in self.draw(sheet, sheet.labels + 1):
                    self.assertEqual(page.rectangles, [])
                    if sheet.kind != "paper":
                        self.assertEqual(page.lines, [])
                        continue
                    crosses = {(round(line.centre[0], 2), round(line.centre[1], 2)) for line in page.lines}
                    self.assertEqual(crosses, {
                        (round(sheet.left + column * sheet.label_width, 2), round(sheet.top + row * sheet.label_height, 2))
                        for column in range(sheet.columns + 1) for row in range(sheet.rows + 1)
                    })

    def test_a_name_that_cant_be_printed_is_left_out(self):
        sheet = FORMATS["herma-10108"]
        for name, lines in (("Drill", 2), ("鋸", 1), ("  ", 1), ("Łódź", 2)):
            with self.subTest(name=name):
                self.assertEqual(len(self.draw(sheet, 1, name)[0].labels[0].texts), lines)

    def test_labels_of_a_sheet_have_the_same_qr_code_size_with_and_without_a_name(self):
        labels = [*contents(1, "Drill"), *contents(1, first=1), *contents(1, "鋸", first=2)]
        page, = drawn_pages(sheet_pdf(labels, SheetOptions(FORMATS["herma-10107"])).read())
        self.assertEqual(len({round(label.code.right - label.code.left, 3) for label in page.labels}), 1)

    def test_a_long_code_breaks_at_its_hyphens(self):
        options = read_sheet_options({"format": "own", "own": {**OWN, "label_width": 12, "label_height": 36}})
        for code in ("G65J-JKSJ", "G6-5J-JK-SJ"):
            with self.subTest(code=code):
                layout = label_layout(LabelContent("G65JJKSJ", code, label_code=True), options.format, named=False)
                self.assertEqual(len(layout.text.lines), 2)
                self.assertEqual("-".join(layout.text.lines), code)
        # In an identifier, the hyphen isn't only for grouping.
        layout = label_layout(LabelContent("SHELF-NORTH", "SHELF-NORTH"), options.format, named=False)
        self.assertEqual(layout.text.lines, ("SHELF-", "NORTH"))

    def test_own_formats_of_all_shapes_keep_to_the_label(self):
        for width, height in ((12, 12), (13, 60), (60, 13), (30, 10), (100, 20), (20, 100), (200, 280)):
            own = {
                "page_width": 210, "page_height": 297, "columns": 1, "rows": 1, "label_width": width, "label_height": height,
                "left": 3, "top": 4, "pitch_x": width, "pitch_y": height,
            }
            with self.subTest(width=width, height=height):
                sheet = read_sheet_options({"format": "own", "own": own}).format
                label = self.draw(sheet, 1, LONG_NAME)[0].labels[0]
                self.assertGreaterEqual(label_layout(contents(1)[0], sheet, named=True).module, MIN_MODULE_MM)
                for part in (label.code, *label.texts):
                    self.assertGreaterEqual(part.left, 4 - 0.001)
                    self.assertGreaterEqual(part.top, 5 - 0.001)
                    self.assertLessEqual(part.right, 3 + width - 1 + 0.001)
                    self.assertLessEqual(part.bottom, 4 + height - 1 + 0.001)

    def test_a_code_that_doesnt_fit(self):
        small = read_sheet_options({"format": "own", "own": {**OWN, "label_width": 8, "label_height": 8}})
        for draw in (sheet_pdf, check_sheet):
            with self.assertRaises(LabelError) as caught:
                draw(contents(1), small)
            self.assertEqual(caught.exception.code, "label_not_printable")
        # With several labels, the message names the one in the way.
        long_one = LabelContent("https://inventory.example.org/i/" + "x" * 200, "LONG", label_code=False)
        with self.assertRaisesMessage(LabelError, "LONG: "):
            sheet_pdf([*contents(1), long_one], SheetOptions(FORMATS["herma-10001"]))

    def test_a_code_the_font_cant_draw(self):
        for code in ("鋸-1", "A\nB"):
            with self.assertRaises(LabelError) as caught:
                sheet_pdf([LabelContent("A", code)], SheetOptions(FORMATS["herma-10108"]))
            self.assertEqual(caught.exception.code, "label_not_printable")

    def test_the_file_says_nothing_about_the_user_and_asks_for_full_size(self):
        for pdf in (
            sheet_pdf(contents(1, "Drill"), SheetOptions(FORMATS["herma-10108"])).read(),
            sheet_test_pdf(SheetOptions(FORMATS["herma-10108"])).read(),
        ):
            self.assertIn(b"/PrintScaling /None", pdf)
            for text in (b"Drill", b"INVENTORY.EXAMPLE", b"0000"):
                self.assertNotIn(b"(" + text, pdf)


class TestPageTests(SimpleTestCase):
    def test_outlines_cross_and_ruler(self):
        for sheet in FORMATS.values():
            for right, down in ((0, 0), (2.5, -1)):
                with self.subTest(sheet=sheet.id, shift=right):
                    page, = drawn_pages(sheet_test_pdf(SheetOptions(sheet, shift_right=right, shift_down=down)).read())
                    # The last rectangle is the blank background of the ruler's text.
                    for index, outline in enumerate(page.rectangles[:-1]):
                        x, y = sheet.position(index)
                        for one, other in zip(
                            outline,
                            (x + right, y + down, x + right + sheet.label_width, y + down + sheet.label_height),
                            strict=True,
                        ):
                            self.assertAlmostEqual(one, other, 3)
                    self.assertEqual(len(page.rectangles) - 1, sheet.labels)
                    horizontal, vertical, ruler = page.lines[:3]
                    for line in (horizontal, vertical):
                        self.assertAlmostEqual(line.centre[0], sheet.page_width / 2 + right, 3)
                        self.assertAlmostEqual(line.centre[1], sheet.page_height / 2 + down, 3)
                    self.assertAlmostEqual(ruler.right - ruler.left, 10 if sheet.id == "roll-dk11221" else 50, 3)

    def test_the_smallest_page(self):
        own = {
            "page_width": 10, "page_height": 10, "columns": 1, "rows": 1, "label_width": 8, "label_height": 8,
            "left": 1, "top": 1, "pitch_x": 8, "pitch_y": 8,
        }
        page, = drawn_pages(sheet_test_pdf(read_sheet_options({"format": "own", "own": own})).read())
        self.assertEqual((round(page.width, 3), round(page.height, 3)), (10, 10))
        for line in page.lines:
            self.assertTrue(0 <= line.left <= line.right <= 10 and 0 <= line.top <= line.bottom <= 10)


@skipIf(zxingcpp is None, "Needs zxing-cpp and pypdfium2.")
class ReadBackTests(SimpleTestCase):
    def assert_read_back(self, sheet, dpi, name):
        wanted = contents(sheet.labels, name)
        pdf = sheet_pdf(wanted, SheetOptions(sheet)).read()
        image = pypdfium2.PdfDocument(pdf)[0].render(scale=dpi / 72, grayscale=True).to_pil()
        scale = dpi / 25.4
        border = round(3 * scale)
        for index, (content, drawn) in enumerate(zip(wanted, drawn_pages(pdf)[0].labels, strict=True)):
            # Each label alone and on a black ground, like stuck on a dark box: only its own blank edge counts.
            # A whole sheet of 189 codes in one picture is also more than zxing-cpp finds.
            left, top = (round(value * scale) for value in sheet.position(index))
            right, bottom = left + round(sheet.label_width * scale), top + round(sheet.label_height * scale)
            label = ImageOps.expand(image.crop((left, top, right, bottom)), border, 0)
            found = zxingcpp.read_barcodes(label, formats=zxingcpp.BarcodeFormat.QRCode)
            self.assertEqual([code.text for code in found], [content.value])
            position = found[0].position
            corners = (position.top_left, position.top_right, position.bottom_right, position.bottom_left)
            centre = (
                (sum(corner.x for corner in corners) / 4 - border + left) / scale,
                (sum(corner.y for corner in corners) / 4 - border + top) / scale,
            )
            for one, other in zip(centre, drawn.code.centre, strict=True):
                self.assertAlmostEqual(one, other, delta=0.2)

    def test_every_code_of_every_format(self):
        for sheet in FORMATS.values():
            for name in ("", LONG_NAME):
                with self.subTest(sheet=sheet.id, name=name):
                    self.assert_read_back(sheet, 600, name)

    def test_the_smallest_labels_at_300_dpi(self):
        self.assert_read_back(FORMATS["herma-10001"], 300, LONG_NAME)


@override_settings(APP_URL="https://inventory.example.org")
class SheetApiTests(TestCase):
    def setUp(self):
        InstanceSettings.objects.update_or_create(pk=1, defaults={"qr_codes_include_url": True})
        self.user = CustomUser.objects.create_user("sheets", "sheets@example.org", CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Workshop")
        add_member(self.inventory, self.user, InventoryRole.EDITOR)
        self.drill, self.saw = (
            InventoryEntry.objects.create(name=name, type="article", inventory=self.inventory) for name in ("Drill", "鋸")
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def print(self, sheet="herma-10108", **data):
        if isinstance(sheet, str):
            sheet = {"format": sheet}
        uuids = [str(self.drill.uuid), str(self.saw.uuid)]
        return self.client.post("/api/codes/pdf/", {"uuids": uuids, "sheet": sheet, **data}, format="json")

    def pages(self, response):
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        self.assertEqual(response["Content-Type"], "application/pdf")
        return drawn_pages(b"".join(response.streaming_content))

    def test_labels_of_entries(self):
        page, = self.pages(self.print({"format": "herma-10108", "start": 5}))
        self.assertEqual([len(label.texts) for label in page.labels], [2, 1])
        self.assertGreater(page.labels[0].code.top, 13.5 + 46)
        self.assertEqual(Label.objects.count(), 2)

    def test_without_names(self):
        page, = self.pages(self.print(name=False))
        self.assertEqual([len(label.texts) for label in page.labels], [1, 1])

    def test_identifiers_need_no_codes(self):
        self.assertEqual(len(self.pages(self.print(content="identifier"))[0].labels), 2)
        self.assertFalse(Label.objects.exists())

    def test_options_of_the_page_dont_count(self):
        self.pages(self.print(size="b7", layout="round", error_correction="X"))

    def test_no_codes_for_labels_that_cant_be_drawn(self):
        small = {"format": "own", "own": {**OWN, "label_width": 8, "label_height": 8}}
        response = self.print(small)
        self.assertEqual((response.status_code, response.json()["code"]), (400, "label_not_printable"))
        self.assertFalse(Label.objects.exists())

    def test_what_is_refused(self):
        for data, parameter in (
            ({"code_type": "barcode"}, "code_type"),
            ({"sheet": {"format": "herma-1"}}, "format"),
            ({"sheet": []}, "sheet"),
            ({"sheet": False}, "sheet"),
            ({"sheet": {"format": "own", "own": {**OWN, "label_width": 3}}}, "own.label_width"),
        ):
            with self.subTest(data=data):
                response = self.print(**data)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["params"]["parameter"], parameter)
                self.assertFalse(Label.objects.exists())

    def test_check_only_draws_nothing(self):
        response = self.print(check_only=True)
        self.assertEqual([entry["name"] for entry in response.json()["unprintable"]], ["鋸"])
        self.assertFalse(Label.objects.exists())

    def test_without_a_sheet_nothing_changes(self):
        for sheet in (None, "absent"):
            data = {"uuids": [str(self.drill.uuid)], "size": "a5"} | ({} if sheet else {"sheet": None})
            body = b"".join(self.client.post("/api/codes/pdf/", data, format="json").streaming_content)
            self.assertNotIn(b"PrintScaling", body)
            self.assertEqual(round(drawn_pages(body)[0].width), 148)
        self.assertEqual(self.print(None, size="b7").json()["params"]["parameter"], "size")

    def test_the_formats(self):
        response = self.client.get("/api/codes/sheet-formats/")
        self.assertEqual(response.json(), json.loads(json.dumps(formats_data())))

    def test_the_test_page(self):
        response = self.client.post("/api/codes/sheet-test/", {"sheet": {"format": "herma-10108"}}, format="json")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="openinvento-test-page.pdf"')
        self.assertEqual(len(self.pages(response)[0].rectangles), 25)

    def test_bad_requests_for_the_test_page(self):
        for body, code in (
            ({}, "parameter_required"), ({"sheet": None}, "parameter_required"), ([], "validation_error"),
            ({"sheet": []}, "invalid_parameter"), ({"sheet": {"format": "x"}}, "invalid_parameter"),
        ):
            with self.subTest(body=body):
                response = self.client.post("/api/codes/sheet-test/", body, format="json")
                self.assertEqual((response.status_code, response.json()["code"]), (400, code))

    def test_who_gets_in(self):
        _, key = UserAPIKey.objects.create_key(name="Reader", user=self.user, scope="read")
        for client, status in ((APIClient(), 401), (APIClient(headers={"Authorization": f"Api-Key {key}"}), 200)):
            with self.subTest(status=status):
                self.assertEqual(client.get("/api/codes/sheet-formats/").status_code, status)
                self.assertEqual(
                    client.post("/api/codes/sheet-test/", {"sheet": {"format": "herma-10108"}}, format="json").status_code,
                    status,
                )
