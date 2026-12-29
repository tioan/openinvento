"""The insurance report: what it says, how it looks in both files, and who gets it."""

import csv
import io
from datetime import date
from decimal import Decimal
from random import Random
from string import Formatter
from unittest import mock

from django.core.files.base import ContentFile
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings, UserAPIKey
from inventory import pdf_text
from inventory.models import InventoryEntry, Piece
from openinvento.csv_cells import defused

from ..access import settings_of
from ..report import Group, Kind, Options, Report, Row, build_report
from ..report_pdf import MAX_SERIAL_NUMBERS, report_pdf
from ..report_texts import _TEXTS, LANGUAGES, Texts
from ..values import Note, load_values
from .tests_values import ValuesTestCase

DAY = date(2026, 12, 23)


class ReportTestCase(ValuesTestCase):
    def report(self, **options):
        return build_report(settings_of(self.inventory), Options(**options), DAY)

    def rows(self, **options):
        return {row.name: row for group in self.report(**options).groups for row in group.rows}

    def download(self, user=None, **query):
        client = APIClient()
        client.force_authenticate(user or self.viewer)
        return client.get(f"/api/purchases/{self.base}report/", {"file": "csv", **query})

    def table(self, **query):
        """The rows for the articles as dicts, and the sentences below them."""
        response = self.download(**query)
        self.assertEqual(response.status_code, 200, response.content)
        lines = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        end = lines.index([])
        return [dict(zip(lines[0], line, strict=True)) for line in lines[1:end]], [line for [line] in lines[end + 1:]]


class ReportContentTests(ReportTestCase):
    def test_an_article_with_everything(self):
        garage = self.entry("Garage", entry_type="area")
        shelf = self.entry("Shelf", garage, entry_type="shelf")
        saw = self.entry("Saw", shelf, quantity=3)
        self.purchase(self.line("30.00", 2, entry=saw, pieces=[{"serial_number": "SN-1"}]), postage="3.00")
        self.purchase(self.line("20.00", entry=saw), shop="Other Shop", purchased_on=None)
        row = self.rows()["Saw"]
        self.assertEqual((row.number, row.place, row.serial_numbers), (saw.identifier, ["Shelf"], ["SN-1"]))
        self.assertEqual(row.purchases, [(date(2026, 3, 1), "Example Shop"), (None, "Other Shop")])
        self.assertEqual((row.pieces, row.each_is_average), (3, True))
        self.assertEqual(row.amounts, load_values(settings_of(self.inventory)).articles[saw.pk].cost.amounts)

    def test_the_price_per_piece_is_the_one_of_the_article_page(self):
        self.set_quantity(2)
        self.purchase(self.line("10.00", 3))
        row = self.rows()["Clamp"]
        # Not half of 6.67.
        self.assertEqual((row.each, row.amounts, row.each_is_average), (Decimal("3.33"), {"EUR": Decimal("6.67")}, False))

    def test_returned_purchases_and_gone_pieces_are_missing(self):
        self.purchase(self.line("10.00"), shop="Kept")
        self.give_back(self.purchase(self.line("10.00"), shop="Sent back"))
        self.record_pieces("SN-1", "SN-2")
        self.article.pieces.filter(serial_number="SN-2").update(gone_at="2026-01-01T00:00Z")
        row = self.rows()["Clamp"]
        self.assertEqual([shop for _, shop in row.purchases], ["Kept"])
        self.assertEqual(row.serial_numbers, ["SN-1"])

    def test_purchases_whose_pieces_are_all_gone_are_missing(self):
        self.purchase(self.line("10.00", pieces=[{"serial_number": "SN-1"}]), shop="All gone")
        self.purchase(self.line("20.00", quantity=2, pieces=[{"serial_number": "SN-2"}]), shop="One left")
        Piece.objects.update(gone_at="2026-01-01T00:00Z")
        self.assertEqual([shop for _, shop in self.rows()["Clamp"].purchases], ["One left"])

    def test_sorted_by_area_and_only_what_is_in_stock(self):
        attic, cellar = (self.entry(name, entry_type="area") for name in ("Attic", "Cellar"))
        self.entry("Empty", entry_type="area")
        box = self.entry("Box", cellar, entry_type="box")
        for name, parent in (("bolt", box), ("Nut", box), ("Zebra", cellar), ("Rope", attic)):
            self.entry(name, parent)
        self.entry("Sold out", attic, quantity=0)
        report = self.report()
        self.assertEqual(
            [(group.name, [row.name for row in group.rows]) for group in report.groups],
            [("Attic", ["Rope"]), ("Cellar", ["Zebra", "bolt", "Nut"]), (None, ["Clamp"])],
        )
        self.assertEqual(report.sums.articles, 5)
        only = self.report(area=cellar)
        self.assertEqual([(group.name, group.sums.articles) for group in only.groups], [("Cellar", 3)])

    def test_the_notes_say_what_is_missing(self):
        saw, file, drill = (self.entry(name, quantity=2) for name in ("Saw", "File", "Drill"))
        self.purchase(self.line("10.00", entry=saw), self.line(None, entry=file), postage="5.00")
        self.purchase(self.line("40.00", entry=drill, pieces=[{"serial_number": "A"}]))
        self.purchase(self.line(None, entry=drill, pieces=[{"serial_number": "B"}]))
        self.set_quantity(0)
        rows = self.rows()
        self.assertEqual(rows["Saw"].notes, ["estimated", "without_shares"])
        self.assertEqual((rows["File"].notes, rows["File"].amounts, rows["File"].each), (["without_price"], {}, None))
        self.assertEqual((rows["Drill"].notes[0], rows["Drill"].each), ("at_least", Decimal("40.00")))
        self.assertTrue(self.report().sums.at_least)
        self.assertEqual(dict(self.report().notes()), {"without_price": 1, "at_least": 1, "estimated": 1, "without_shares": 1})

    def test_the_lowest_value_is_for_all_pieces_of_an_article(self):
        cheap, dear, partly, _ = (self.entry(name, quantity=2) for name in ("Cheap", "Dear", "Partly", "Unknown"))
        self.set_quantity(0)
        self.purchase(self.line("99.98", 2, entry=cheap))
        self.purchase(self.line("100.00", 2, entry=dear))
        self.purchase(self.line("1.00", entry=partly, pieces=[{"serial_number": "A"}]))
        self.purchase(self.line(None, entry=partly, pieces=[{"serial_number": "B"}]))
        report = self.report(lowest=Decimal(100))
        # The price of the other piece could be anything.
        self.assertEqual({row.name for group in report.groups for row in group.rows}, {"Dear", "Partly"})
        self.assertEqual((report.left_out.articles, report.left_out.amounts), (1, {"EUR": Decimal("99.98")}))
        self.assertEqual(report.left_out_unknown, 1)
        self.assertEqual(report.sums.amounts, {"EUR": Decimal("101.00")})
        self.assertEqual(self.report().sums.articles, 4)

    def test_the_replacement_value_is_never_mixed_with_prices(self):
        self.purchase(self.line("10.00", 10))
        self.replace("5.55", currency="CHF")
        self.entry("Saw")
        rows = self.rows(kind=Kind.REPLACEMENT)
        clamp = rows["Clamp"]
        self.assertEqual((clamp.each, clamp.amounts, clamp.notes), (Decimal("5.55"), {"CHF": Decimal("55.50")}, []))
        self.assertEqual(rows["Saw"].notes, ["without_replacement"])

    def test_random_trees_add_up_to_the_value_of_the_inventory(self):
        chance = Random(5)  # nosec B311 - only test data
        for _ in range(3):
            places = [None]
            for index in range(12):
                parent = chance.choice(places)
                kind = "area" if parent is None else chance.choice(("box", "article") if parent.type != "article" else ("article",))
                places.append(self.entry(f"{index}", parent, chance.randint(0, 4), kind))
            for entry in places[1:]:
                if entry.type == "article" and chance.random() < 0.8:
                    amount = chance.choice((None, f"{chance.randint(0, 9999) / 100:.2f}"))
                    self.purchase(self.line(amount, chance.randint(1, 4), entry=entry), currency=chance.choice(("EUR", "USD")), postage="1.00")
            whole = load_values(settings_of(self.inventory)).total()
            report = self.report()
            self.assertEqual((report.sums.articles, report.sums.amounts), (whole.articles, dict(whole.amounts)))
            limited = self.report(lowest=Decimal(20))
            self.assertEqual(limited.sums.articles + limited.left_out.articles + limited.left_out_unknown, whole.articles)
            for currency, amount in whole.amounts.items():
                parts = [sums.amounts.get(currency, 0) for sums in (limited.sums, limited.left_out)]
                self.assertEqual(sum(parts), amount)

    def test_the_number_of_queries_does_not_depend_on_the_articles(self):
        self.purchase(self.line())
        with CaptureQueriesContext(connection) as few:
            self.report()
        for index in range(5):
            entry = self.entry(f"More {index}")
            self.purchase(self.line(entry=entry, pieces=[{"serial_number": "A"}]))
        with CaptureQueriesContext(connection) as many:
            self.report()
        self.assertEqual(len(few), len(many))


class ReportFileTests(ReportTestCase):
    def test_csv_has_plain_numbers_and_days(self):
        garage = self.entry("Garage", entry_type="area")
        saw = self.entry("Saw", garage, quantity=1000)
        self.purchase(self.line("1234567.00", 1000, entry=saw))
        rows, sentences = self.table(language="de")
        row = next(row for row in rows if row["Artikel"] == "Saw")
        self.assertEqual(
            [row[key] for key in ("Bereich", "Gekauft", "Stück", "Je Stück", "Wert", "Währung")],
            ["Garage", "2026-03-01 Example Shop", "1000", "1234.57", "1234567.00", "EUR"],
        )
        self.assertIn("Summe: 1.234.567,00\u00a0EUR (2 Artikel)", sentences)
        self.assertIn("1 Artikel ohne bekannten Preis. Er fehlt in der Summe.", sentences)

    def test_several_currencies_get_a_row_each(self):
        self.set_quantity(2)
        self.purchase(self.line("10.00", pieces=[{"serial_number": "A"}]))
        self.purchase(self.line("20.00", pieces=[{"serial_number": "B"}]), currency="USD")
        rows, _ = self.table()
        self.assertEqual(
            [(row["Pieces"], row["Value"], row["Currency"], row["Per piece"]) for row in rows],
            [("2", "10.00", "EUR", ""), ("", "20.00", "USD", "")],
        )

    def test_nothing_in_the_csv_is_a_formula(self):
        self.entry("=1+1")
        self.purchase(self.line(pieces=[{"serial_number": "-SN"}]), shop="@shop", purchased_on=None)
        self.inventory.name = "=evil"
        self.inventory.save()
        content = self.download().content.decode("utf-8-sig")
        for cell in (cell for line in csv.reader(io.StringIO(content)) for cell in line):
            self.assertFalse(cell.startswith(("=", "+", "-", "@")), cell)
        self.assertIn("'=1+1", content)

    def test_pdf_in_every_language(self):
        self.purchase(self.line(None))
        for language in LANGUAGES:
            response = self.download(file="pdf", language=language)
            self.assertEqual((response.status_code, response["Content-Type"]), (200, "application/pdf"))
            self.assertTrue(response.content.startswith(b"%PDF-"))
            self.assertRegex(response["Content-Disposition"], r'^attachment; filename="[a-z-]+-\d{4}-\d\d-\d\d\.pdf"$')
            self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_pdf_survives_anything_members_enter(self):
        for name in ("<b>&amp;", "مثقاب", "🔧", "W" * 255, "电钻" * 120, "\u0301", " "):
            self.entry(name)
        parent = self.entry("Outer" * 50, entry_type="area")
        for _ in range(12):
            parent = self.entry("Box " * 60, parent, entry_type="box")
        deep = self.entry("Deep", parent)
        for index in range(5):
            self.purchase(self.line(entry=deep), shop=f"{index}" + "S" * 199)
        self.record_pieces(*(f"{index}" + "N" * 99 for index in range(MAX_SERIAL_NUMBERS + 5)), entry=deep)
        self.inventory.name = "I" * 255
        self.inventory.save()
        self.assertTrue(report_pdf(self.report(), Texts("en")).startswith(b"%PDF-"))

    def test_one_article_never_fills_more_than_a_page(self):
        """Otherwise reportlab refuses the whole report."""
        for wide in "W电":
            row = Row(
                name=wide * 255, number=wide * 30, place=[wide * 255] * 3, purchases=[(None, wide * 200)] * 5,
                serial_numbers=[wide * 100] * 25, pieces=3, amounts={"EUR": Decimal(5)}, each=Decimal(1),
                each_is_average=True, notes=list(Note), photo=None,
            )
            report = Report(self.inventory.name, Options(), date(2026, 1, 1), groups=[Group(wide * 255, [row])])
            for photos in (True, False):
                self.assertTrue(report_pdf(report, Texts("de"), photos).startswith(b"%PDF-"))

    def test_photos_are_small_and_can_be_left_out(self):
        output = io.BytesIO()
        Image.effect_noise((1200, 900), 80).save(output, "PNG")
        self.article.image.save("photo.png", ContentFile(output.getvalue()))
        with_photo, without = (report_pdf(self.report(), Texts("en"), photos) for photos in (True, False))
        self.assertIn(b"/DCTDecode", with_photo)
        self.assertNotIn(b"/DCTDecode", without)
        self.assertLess(len(with_photo) - len(without), 40_000)
        # A file that is gone doesn't stop the report.
        self.article.refresh_from_db()
        self.article.image_small.storage.delete(self.article.image_small.name)
        self.assertNotIn(b"/DCTDecode", report_pdf(self.report(), Texts("en")))


class ReportAccessTests(ReportTestCase):
    def test_only_who_may_see_purchases_gets_it(self):
        self.purchase(self.line("12.34"))
        for user in (self.owner, self.recorder, self.viewer):
            for file in ("pdf", "csv"):
                self.assertEqual(self.download(user, file=file).status_code, 200)
        for file in ("pdf", "csv"):
            self.assertError(self.download(self.member, file=file), 403, "purchases_access_required")
            self.assertEqual(self.download(self.stranger, file=file).status_code, 404)
        self.assertIn(APIClient().get(f"/api/purchases/{self.base}report/", {"file": "csv"}).status_code, (401, 403))

    def test_an_administrator_without_access_gets_nothing(self):
        admin = self.new_user("admin", self.inventory)
        admin.is_superuser = admin.is_staff = True
        admin.save()
        self.assertError(self.download(admin), 403, "purchases_access_required")

    def test_an_api_key_gets_nothing(self):
        _, key = UserAPIKey.objects.create_key(name="key", user=self.owner)
        response = APIClient().get(
            f"/api/purchases/{self.base}report/", {"file": "csv"}, headers={"Authorization": f"Api-Key {key}"},
        )
        self.assertIn(response.status_code, (401, 403))

    def test_nothing_while_the_module_is_off(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.assertGreaterEqual(self.download().status_code, 400)

    def test_wrong_options_are_refused(self):
        box = self.entry("Box", self.entry("Garage", entry_type="area"), entry_type="box")
        foreign = InventoryEntry.objects.create(name="Foreign", inventory=self.elsewhere, type="area")
        for query in (
            {"file": "xls"}, {"language": "xx"}, {"value": "both"}, {"lowest": "-1"}, {"lowest": "NaN"},
            {"area": "x"}, {"area": box.pk}, {"area": foreign.pk},
        ):
            response = self.download(**query)
            self.assertEqual(response.status_code, 400, query)
            self.assertNotIn(b"Foreign", response.content)


class ReportTextTests(SimpleTestCase):
    def test_all_languages_have_the_same_texts(self):
        def places(text):
            return sorted(name for _, name, _, _ in Formatter().parse(text) if name)
        english = {key: places(text) for key, text in _TEXTS["en"].items()}
        for language in LANGUAGES:
            self.assertEqual({key: places(text) for key, text in _TEXTS[language].items()}, english, language)

    def test_numbers_and_days(self):
        amount = Decimal("1234567.80")
        self.assertEqual(
            [Texts(language).money(amount, "EUR") for language in ("en", "de", "es", "fr")],
            ["1,234,567.80\u00a0EUR", "1.234.567,80\u00a0EUR", "1.234.567,80\u00a0EUR", "1\u202f234\u202f567,80\u00a0EUR"],
        )
        self.assertEqual(
            [Texts(language).day(date(2026, 3, 1)) for language in ("en", "de", "es", "fr")],
            ["1 Mar 2026", "01.03.2026", "01/03/2026", "01/03/2026"],
        )

    def test_formulas_are_defused(self):
        for text in ("=1", "+1", "-1", "@x", "\t=1", " =1", "\n=1"):
            self.assertEqual(defused(text), f"'{text}")
        for text in ("", "Saw", "3-way", "a=b"):
            self.assertEqual(defused(text), text)


class PdfTextTests(SimpleTestCase):
    def test_what_the_fonts_have(self):
        pdf_text.register_fonts()
        for text in ("Säge Größe", "Łódź İğne đ", "Τρυπάνι", "Дрель Їжак", "€ × – …"):
            self.assertEqual(pdf_text.markup(text), (text, True))
        self.assertEqual(pdf_text.markup("a < b & c"), ("a &lt; b &amp; c", True))
        self.assertEqual(pdf_text.markup("a\nb\u200d"), ("a b", True))

    def test_what_they_do_not_have_is_marked(self):
        self.assertEqual(pdf_text.markup("مثقاب كهربائي A1"), ("□ A1", False))
        self.assertEqual(pdf_text.markup("🔧 Saw"), ("□ Saw", False))

    def test_chinese_japanese_and_korean(self):
        with mock.patch.object(pdf_text, "CJK_FONT_PATH", "/nowhere.ttc"):
            self.assertEqual(pdf_text.markup("Saw 电钻"), ("Saw □", False))
        if pdf_text._register(pdf_text.CJK, pdf_text.CJK_FONT_PATH):
            for text in ("电钻", "ドリル", "전동"):
                self.assertEqual(pdf_text.markup(text), (f'<font name="WenQuanYi">{text}</font>', True))
