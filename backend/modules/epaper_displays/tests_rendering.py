import asyncio
import io

from django.test import SimpleTestCase, TestCase, override_settings
from odl_layout import layout
from PIL import Image

from .layouts import build_payload
from .rendering import _run, render_payload, to_jpeg
from .tests_layouts import LayoutTestCase

# Pure ink colours of a black, white and red tag.
INKS = {(0, 0, 0), (255, 255, 255), (255, 0, 0)}


def nearest_ink(pixel):
    return min(
        INKS, key=lambda ink: sum((a - b) ** 2 for a, b in zip(ink, pixel, strict=True))
    )


class RenderTests(LayoutTestCase):
    def fill_box(self, count=12):
        for number in range(count):
            self.article(f"Part {number} äöü")

    def test_renders_at_exactly_the_tag_resolution(self):
        self.fill_box(3)
        for size in ((296, 128), (400, 300), (152, 152)):
            image = render_payload(build_payload(self.box), *size)
            self.assertEqual((image.size, image.mode), (size, "RGB"))

    def test_headline_is_red_and_text_is_black_on_white(self):
        self.fill_box(3)
        image = render_payload(build_payload(self.box), 296, 128)
        colours = set(image.getdata())
        self.assertIn((255, 0, 0), colours)
        self.assertIn((0, 0, 0), colours)
        self.assertIn((255, 255, 255), colours)

    def test_small_tag_reports_what_does_not_fit(self):
        self.fill_box(12)

        def texts(width, height):
            return [
                element.get("value", "")
                for element in layout(build_payload(self.box), width, height)
            ]

        self.assertTrue(
            any(
                value.startswith("+") and value.endswith("more")
                for value in texts(296, 128)
            )
        )
        self.assertFalse(
            any(
                value.startswith("+") and value.endswith("more")
                for value in texts(800, 480)
            )
        )

    def test_bigger_tag_shows_more_lines(self):
        self.fill_box(12)
        small = len(layout(build_payload(self.box), 296, 128))
        large = len(layout(build_payload(self.box), 800, 480))
        self.assertGreater(large, small)


@override_settings(SCAN_BASE_URL="https://go2x.de", APP_URL="")
class RenderWithQrTests(LayoutTestCase):
    def test_code_fits_without_layout_warnings_on_common_tags(self):
        for number in range(12):
            self.article(f"Part {number}")
        for size in ((296, 128), (400, 300), (250, 122), (800, 480)):
            with self.subTest(size=size), self.assertNoLogs(level="WARNING"):
                image = render_payload(build_payload(self.box, size=size), *size)
                self.assertEqual(image.size, size)

    def test_the_right_part_holds_a_black_and_white_code(self):
        self.article("Screws")
        width, height = 296, 128
        image = render_payload(
            build_payload(self.box, size=(width, height)), width, height
        )
        region = image.crop((int(width * 0.55), 0, width, height))
        colours = set(region.getdata())
        self.assertEqual(colours, {(0, 0, 0), (255, 255, 255)})
        black = sum(pixel == (0, 0, 0) for pixel in region.getdata())
        self.assertGreater(black / (region.width * region.height), 0.15)


class JpegTests(TestCase):
    def render(self):
        return render_payload(
            [
                {
                    "type": "column",
                    "padding": "sm",
                    "children": [
                        {
                            "type": "text",
                            "value": "R01/B02",
                            "size": "lg",
                            "color": "red",
                            "bold": True,
                        },
                        {"type": "text", "value": "Schrauben äöü"},
                    ],
                }
            ],
            296,
            128,
        )

    def test_is_a_baseline_jpeg_of_the_same_size(self):
        data = to_jpeg(self.render())
        decoded = Image.open(io.BytesIO(data))
        self.assertEqual((decoded.format, decoded.size), ("JPEG", (296, 128)))
        self.assertNotIn("progressive", decoded.info)
        self.assertNotIn("progression", decoded.info)

    def test_pixels_still_match_the_inks_after_compression(self):
        original = self.render()
        decoded = Image.open(io.BytesIO(to_jpeg(original))).convert("RGB")
        mismatched = sum(
            nearest_ink(a) != nearest_ink(b)
            for a, b in zip(original.getdata(), decoded.getdata(), strict=True)
        )
        self.assertLess(mismatched / (296 * 128), 0.002)

    def test_rotation_swaps_the_dimensions(self):
        data = to_jpeg(self.render(), rotate=90)
        self.assertEqual(Image.open(io.BytesIO(data)).size, (128, 296))

    def test_rotation_must_be_a_quarter_turn(self):
        with self.assertRaises(ValueError):
            to_jpeg(self.render(), rotate=45)


class RunTests(SimpleTestCase):
    def test_runs_without_a_loop(self):
        async def answer():
            return 42

        self.assertEqual(_run(answer()), 42)

    def test_runs_under_a_running_loop(self):
        async def answer():
            return 42

        async def caller():
            return _run(answer())

        self.assertEqual(asyncio.run(caller()), 42)

    def test_errors_surface_in_the_caller(self):
        async def fail():
            raise RuntimeError("boom")

        async def caller():
            return _run(fail())

        with self.assertRaises(RuntimeError):
            asyncio.run(caller())
