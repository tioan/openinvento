from django.core.exceptions import ValidationError
from django.db.models import ProtectedError

from .models import EpaperAccessPoint, EpaperDisplay
from .tests_layouts import LayoutTestCase


class DisplayTestCase(LayoutTestCase):
    def setUp(self):
        super().setUp()
        self.ap = EpaperAccessPoint.objects.create(
            name="Workshop AP", base_url="http://192.0.2.10/"
        )

    def display(self, **fields):
        defaults = {
            "entry": self.box,
            "access_point": self.ap,
            "mac": "aa:bb:cc:dd:ee:ff",
            "width": 296,
            "height": 128,
        }
        return EpaperDisplay.objects.create(**{**defaults, **fields})


class AccessPointTests(DisplayTestCase):
    def test_url_is_normalised(self):
        self.assertEqual(self.ap.base_url, "http://192.0.2.10")

    def test_bad_urls_are_rejected(self):
        for url in ("ftp://ap", "http://user:pw@ap", "192.0.2.10"):
            with self.assertRaises(ValidationError):
                EpaperAccessPoint.objects.create(name=f"AP {url}", base_url=url)

    def test_names_are_unique(self):
        with self.assertRaises(ValidationError):
            EpaperAccessPoint.objects.create(
                name="Workshop AP", base_url="http://192.0.2.11"
            )


class DisplayTests(DisplayTestCase):
    def test_mac_is_normalised_and_defaults_are_sensible(self):
        display = self.display()
        self.assertEqual(display.mac, "AABBCCDDEEFF")
        self.assertTrue(display.needs_refresh)
        self.assertTrue(display.show_qr)
        self.assertEqual(
            (display.layout, display.rotate, display.dither), ("auto", 0, 0)
        )

    def test_bad_values_are_rejected(self):
        for fields in (
            {"mac": "nope"},
            {"width": 0},
            {"height": 100000},
            {"rotate": 45},
            {"layout": "fancy"},
            {"dither": 3},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.display(**fields)

    def test_a_tag_belongs_to_one_display_per_access_point(self):
        self.display()
        with self.assertRaises(ValidationError):
            self.display(entry=self.shelf, mac="AABBCCDDEEFF")
        other = EpaperAccessPoint.objects.create(
            name="Other AP", base_url="http://192.0.2.11"
        )
        self.display(access_point=other)

    def test_an_entry_may_have_several_displays(self):
        self.display()
        self.display(mac="112233445566")
        self.assertEqual(self.box.epaper_displays.count(), 2)

    def test_reading_size_follows_the_rotation(self):
        self.assertEqual(self.display().reading_size, (296, 128))
        self.assertEqual(
            self.display(mac="112233445566", rotate=90).reading_size, (128, 296)
        )
        self.assertEqual(
            self.display(mac="665544332211", rotate=180).reading_size, (296, 128)
        )

    def test_deleting_the_entry_deletes_its_displays(self):
        self.display()
        self.box.delete()
        self.assertEqual(EpaperDisplay.objects.count(), 0)

    def test_an_access_point_with_displays_cannot_be_deleted(self):
        self.display()
        with self.assertRaises(ProtectedError):
            self.ap.delete()
