from django.test import override_settings

from account_auth.models import InstanceSettings
from inventory.code_utils import scan_url

from .layouts import build_payload, payload_hash
from .qr import choose_boxsize, entry_qr_value, module_count
from .tests_layouts import LayoutTestCase

# A scan URL in all capitals, as the code utilities produce it for a plain origin.
SHORT_URL = "HTTPS://GO2X.DE/I/ABCDE/ABCDEFG"
SIZES = ((296, 128), (400, 300), (152, 152), (250, 122), (800, 480))


class QrValueTests(LayoutTestCase):
    @override_settings(SCAN_BASE_URL="", APP_URL="https://inv.example.org")
    def test_is_the_scan_url_by_default(self):
        self.assertEqual(entry_qr_value(self.box), scan_url(self.box))

    @override_settings(
        SCAN_BASE_URL="https://go2x.de", APP_URL="https://inv.example.org"
    )
    def test_scan_base_url_wins(self):
        self.assertTrue(
            entry_qr_value(self.box).upper().startswith("HTTPS://GO2X.DE/I/")
        )

    @override_settings(SCAN_BASE_URL="", APP_URL="https://inv.example.org")
    def test_is_the_identifier_when_the_instance_setting_is_off(self):
        InstanceSettings.objects.update_or_create(
            pk=1, defaults={"qr_codes_include_url": False}
        )
        self.assertEqual(entry_qr_value(self.box), self.box.identifier)

    @override_settings(SCAN_BASE_URL="", APP_URL="")
    def test_is_the_identifier_without_a_base_url(self):
        self.assertEqual(entry_qr_value(self.box), self.box.identifier)


class BoxsizeTests(LayoutTestCase):
    def test_module_count_grows_with_the_data(self):
        self.assertEqual(module_count("ABC"), 21)
        self.assertGreater(module_count(SHORT_URL), module_count("ABC"))

    def test_picks_the_largest_whole_pixel_size_per_tag(self):
        self.assertEqual(
            [choose_boxsize(SHORT_URL, *size) for size in SIZES], [3, 5, 2, 3, 11]
        )

    def test_never_wider_than_the_share_of_the_tag(self):
        for width, height in SIZES:
            boxsize = choose_boxsize(SHORT_URL, width, height)
            side = (module_count(SHORT_URL) + 2) * boxsize
            self.assertLessEqual(side, width * 0.45)
            self.assertLessEqual(side, height)

    def test_none_when_it_would_be_too_small_to_scan(self):
        self.assertIsNone(choose_boxsize("x" * 120, 152, 152))
        self.assertIsNone(choose_boxsize(SHORT_URL, 100, 40))


@override_settings(SCAN_BASE_URL="https://go2x.de", APP_URL="")
class QrPayloadTests(LayoutTestCase):
    def setUp(self):
        super().setUp()
        self.article("Screws")

    def test_text_and_code_share_a_row(self):
        (row,) = build_payload(self.box, size=(296, 128))
        self.assertEqual(row["type"], "row")
        column, qr = row["children"]
        self.assertEqual((column["type"], column["grow"]), ("column", 1))
        self.assertEqual(qr["type"], "qrcode")
        self.assertEqual(qr["data"], entry_qr_value(self.box))
        self.assertEqual(qr["boxsize"], choose_boxsize(qr["data"], 296, 128))

    def test_list_gets_one_column_next_to_the_code(self):
        (row,) = build_payload(self.box, size=(296, 128))
        _headline, items = row["children"][0]["children"]
        self.assertEqual(items["max_cols"], 1)
        plain = build_payload(self.box)
        self.assertEqual(plain[0]["children"][1]["max_cols"], 2)

    def test_self_layout_has_the_code_too(self):
        (row,) = build_payload(self.box, "self", size=(296, 128))
        self.assertEqual(
            [child["type"] for child in row["children"]], ["column", "qrcode"]
        )

    def test_no_code_without_a_size_or_when_switched_off(self):
        for payload in (
            build_payload(self.box),
            build_payload(self.box, size=(296, 128), show_qr=False),
        ):
            (column,) = payload
            self.assertEqual(column["type"], "column")

    def test_no_code_when_the_tag_is_too_small_for_one(self):
        (column,) = build_payload(self.box, size=(100, 40))
        self.assertEqual(column["type"], "column")

    def test_a_changed_base_url_changes_the_hash(self):
        first = payload_hash(build_payload(self.box, size=(296, 128)), 296, 128)
        with override_settings(SCAN_BASE_URL="https://other.example"):
            second = payload_hash(build_payload(self.box, size=(296, 128)), 296, 128)
        self.assertNotEqual(first, second)
