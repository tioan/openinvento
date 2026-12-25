"""The commands for the printer, against recorded bytes and against a printer that turns them into pictures."""

import hashlib

from django.test import SimpleTestCase
from PIL import Image, ImageChops

from inventory.labels import MEDIA, LabelContent, render_label

from .. import brother_pt, problems, snmp
from ..models import LabelPrinter
from .base import PrinterTestCase
from .fake_printer import State, answer

# SHA-256 of three labels as part-labels sends them, which has printed on a real PT-P900W: with half cuts, and
# with a full cut after each.
RECORDED = {
    9: ("b23db2471519cfd60bd039be620c4865e4e957196f8a99861646f53742a0b017",
        "ef7cebaeb1cd8eaa3853f0caeb76153ec287a327155694eb5b20aa184b88df00"),
    12: ("18d3851361874d2b2142de046fab3d9011609ec8ddd9d2814f0c8e4c6f963b74",
         "0f73d5f50d1a3ccf11e0f9898d4da822bfdf97fe7196b0ab884099ae1f9f207d"),
    18: ("18903cf6e15024ef65ba86dc94ec059db46152ff63b97e86747f2adb47839b49",
         "86972b16278108d12f1c03bb4e55f0e1ce4a637ba3247604b2e5b5a3ea2180c1"),
    24: ("6e2ef6cf0e1cdb9c3bd878d3d59a2d3a3aa640a31d5f5ffe77acbdbecd8cc38f",
         "8c3647f979550e0be2c0052a6611559570234059775eb15329dcd492596bb194"),
    36: ("111a5b4e95ebcd4716abdcf460905828b497202fb7d05c4071aebac95b0fd71c",
         "dd984041529355d8642ae4283b08be3934764548f4621173b42e96c9a80404fb"),
}


def picture(width, height):
    image = Image.new("1", (width, height), 1)
    for x in range(width):
        for y in range(height):
            if (x * 7 + y * 13 + x * y) % 11 < 4:
                image.putpixel((x, y), 0)
    return image


class CommandTests(SimpleTestCase):
    def test_the_bytes_are_those_that_printed_on_the_real_printer(self):
        self.assertEqual(set(RECORDED), set(brother_pt.MEDIA_BY_WIDTH))
        for width, hashes in RECORDED.items():
            media = f"tze-{width}-360"
            for half_cut, expected in zip((True, False), hashes, strict=True):
                with self.subTest(width=width, half_cut=half_cut):
                    data = b"".join(
                        brother_pt.page(picture(60 + i, MEDIA[media].print_dots), media, i, 3, half_cut=half_cut)
                        for i in range(3)
                    )
                    self.assertEqual(hashlib.sha256(data).hexdigest(), expected)

    def test_a_short_label_gets_the_least_length(self):
        data = brother_pt.rows(picture(10, 106), 9)
        self.assertEqual(len(data), 57 * 73)
        self.assertEqual(data[10 * 73:], (b"G\x46\x00" + b"\x00" * 70) * 47)

    def test_a_label_of_another_tape_or_length_is_refused(self):
        with self.assertRaises(ValueError):
            brother_pt.rows(picture(60, 100), 9)
        with self.assertRaises(ValueError):
            brother_pt.page(Image.new("1", (14174, 106), 1), "tze-9-360", 0, 1, half_cut=True)


class StatusTests(SimpleTestCase):
    def problem(self, media="tze-36-360", **values):
        found = brother_pt.find_problem(brother_pt.read_status(State(**values).status()), media)
        return found and (found.code, found.params)

    def test_all_is_well(self):
        for kind in (0x01, 0x03, 0x04, 0x14, 0x15):
            self.assertIsNone(self.problem(kind=kind))

    def test_what_is_wrong(self):
        for values, code in (
            ({"error_1": 0x01}, problems.NO_TAPE), ({"width_mm": 0, "kind": 0}, problems.NO_TAPE),
            ({"error_1": 0x02}, problems.TAPE_END), ({"error_1": 0x04}, problems.CUTTER),
            ({"error_1": 0x08}, problems.POWER), ({"error_1": 0x40}, problems.POWER),
            ({"error_2": 0x10}, problems.COVER_OPEN), ({"error_2": 0x10, "error_1": 0x01}, problems.COVER_OPEN),
            ({"error_2": 0x20}, problems.TOO_HOT), ({"error_2": 0x80}, problems.PRINTER_ERROR),
        ):
            with self.subTest(values):
                self.assertEqual(self.problem(**values), (code, {}))

    def test_the_wrong_tape(self):
        self.assertEqual(self.problem(width_mm=24), ("wrong_label", {"needed": 36, "loaded": 24}))
        for kind in (0x11, 0x13, 0x17, 0xFF):
            self.assertEqual(self.problem(kind=kind), ("wrong_label", {"needed": 36}))

    def test_anything_else_is_no_state(self):
        for data in (None, b"", b"\x80\x20", bytes(32), b"<html>" * 10):
            self.assertIsNone(brother_pt.read_status(data))


class SnmpTests(SimpleTestCase):
    def test_the_question_and_its_answer(self):
        question = snmp.request_bytes(0x01020304)
        self.assertEqual(question.hex(" "), (
            "30 2f 02 01 00 04 06 70 75 62 6c 69 63 a0 22 02 04 01 02 03 04 02 01 00 02 01 00 "
            "30 14 30 12 06 0e 2b 06 01 04 01 93 03 03 03 09 01 06 01 00 05 00"
        ))
        self.assertEqual(snmp.read_response(answer(question, b"state"), 0x01020304), b"state")

    def test_other_answers_are_refused(self):
        good = answer(snmp.request_bytes(77777777), b"x" * 32)
        with self.assertRaises(ValueError):
            snmp.read_response(good, 77777778)
        for length in range(len(good)):
            with self.assertRaises(ValueError):
                snmp.read_response(good[:length], 77777777)
        for data in (b"\x30\x84\xff\xff\xff\xff", b"\x30\x80", bytes(64), good.replace(b"\x93\x03", b"\x93\x04")):
            with self.assertRaises(ValueError):
                snmp.read_response(data, 77777777)


class PictureTests(PrinterTestCase):
    """The way from an entry to the printer: what comes out is the label, dot by dot."""

    def assert_same(self, image, label):
        self.assertEqual(image.size, label.size)
        self.assertIsNone(ImageChops.logical_xor(image, label.convert("1")).getbbox())

    def test_every_tape_and_layout(self):
        for media in brother_pt.SUPPORTED_MEDIA:
            self.printer.media = media
            self.printer.save()
            self.fake.state.width_mm = MEDIA[media].width_mm
            for layout in MEDIA[media].layouts:
                with self.subTest(media=media, layout=layout):
                    self.printed.clear()
                    job = self.new_job(self.drill, self.saw, layout=layout, name=True)
                    self.assertEqual(self.work(job), ("sent", ""))
                    self.assertEqual(len(self.printed), 2)
                    for page, label in zip(self.printed, job.labels, strict=True):
                        content = LabelContent(label["value"], label["identifier"], label["name"], label_code=True)
                        self.assert_same(page.image, render_label(content, layout, media).image)

    def test_the_printed_code_can_be_read(self):
        try:
            import zxingcpp
        except ImportError:
            self.skipTest("Needs zxing-cpp.")
        job = self.new_job(self.drill, self.saw, name=True)
        self.work(job)
        read = [zxingcpp.read_barcodes(with_margin(page.image))[0].text for page in self.printed]
        self.assertEqual(read, [label["value"] for label in job.labels])

    def test_half_cuts_between_the_labels_and_a_full_cut_at_the_end(self):
        self.work(self.new_job(self.drill, self.saw, self.lamp))
        self.assertEqual([page.number for page in self.printed], [0, 1, 2])
        self.assertEqual([page.half_cut for page in self.printed], [True, True, True])
        self.assertEqual([page.auto_cut for page in self.printed], [False, False, True])
        self.assertEqual([page.last for page in self.printed], [False, False, True])

    def test_full_cuts(self):
        LabelPrinter.objects.update(half_cut=False)
        self.work(self.new_job(self.drill, self.saw))
        self.assertEqual([(page.half_cut, page.auto_cut) for page in self.printed], [(False, True), (False, True)])


def with_margin(image):
    """The unprinted edge of the tape is white as well."""
    label = Image.new("L", (image.width + 80, image.height + 80), 255)
    label.paste(image.convert("L"), (40, 40))
    return label
