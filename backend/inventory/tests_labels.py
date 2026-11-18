import io
import zipfile
from unittest.mock import patch

from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings

from . import labels
from .labels import QUIET_ZONE, TAPE_PROFILES, qr_matrix, render_label
from .models import Inventory, InventoryEntry

TAPE = TAPE_PROFILES["tze-36"]
URL = "HTTPS://GO2X.DE/I/URB29/{}"


def dark_rows(image, left=0, right=None):
	"""Rows with at least one black dot between left and right."""
	pixels = image.convert("L").load()
	right = image.width if right is None else right
	return [y for y in range(image.height) if any(pixels[x, y] == 0 for x in range(left, right))]


class LabelRenderingTests(TestCase):
	def test_labels_cover_the_printable_tape_in_black_and_white(self):
		for layout in ("large", "compact"):
			with self.subTest(layout=layout):
				image = render_label(URL.format("G65JJKS"), "G65JJKS", layout, "tze-36")
				self.assertEqual(image.mode, "1")
				self.assertEqual(image.height, TAPE.print_dots)

	def test_png_carries_the_printer_resolution(self):
		image = Image.open(io.BytesIO(labels.label_png(URL.format("G65JJKS"), "G65JJKS", "large", "tze-36")))
		self.assertEqual(tuple(round(value) for value in image.info["dpi"]), (360, 360))

	def test_module_sizes_from_the_test_prints(self):
		# 36 mm tape: version 3 (H) across the tape at 13 dots, version 2 (M) above the identifier at 13 dots.
		self.assertEqual(labels.module_size_across(29, TAPE), 13)
		self.assertEqual(labels.module_size_with_text_below(25, TAPE, TAPE.dots(labels.MIN_CAP_MM)), 13)
		self.assertEqual(render_label(URL.format("G65JJKS"), "G65JJKS", "large", "tze-36").width, 574)
		self.assertEqual(render_label(URL.format("G65JJKS"), "G65JJKS", "compact", "tze-36").width, 429)

	def test_layouts_use_their_error_correction(self):
		for layout, level in (("large", "H"), ("compact", "M")):
			with self.subTest(layout=layout), patch("inventory.labels.qr_matrix", wraps=qr_matrix) as matrix:
				render_label(URL.format("G65JJKS"), "G65JJKS", layout, "tze-36")
				matrix.assert_called_once_with(URL.format("G65JJKS"), level)

	def test_compact_label_holds_the_qr_code_in_whole_dots(self):
		value = URL.format("YZM0S0Q")
		image = render_label(value, "YZM0S0Q", "compact", "tze-36").convert("L")
		matrix = qr_matrix(value, "M")
		dots = 13
		left, top = QUIET_ZONE * dots, max(QUIET_ZONE * dots, TAPE.offset) - TAPE.offset
		pixels = image.load()
		for row, cells in enumerate(matrix):
			for col, dark in enumerate(cells):
				# Both corners of each module, so a module that's one dot off fails.
				for dx, dy in ((0, 0), (dots - 1, dots - 1)):
					self.assertEqual(pixels[left + col * dots + dx, top + row * dots + dy] == 0, dark, (row, col))

	def test_large_label_turns_the_identifier_along_the_tape(self):
		image = render_label(URL.format("G65JJKS"), "G65JJKS", "large", "tze-36")
		# Code at the start, identifier after it: the last quarter of the label holds only text.
		self.assertGreater(image.width, image.height)
		self.assertTrue(dark_rows(image, left=image.width * 3 // 4))

	def test_compact_label_keeps_the_tail_of_q_on_the_tape(self):
		for identifier in ("YZM0S0Q", "QMVKKK8"):
			with self.subTest(identifier=identifier):
				image = render_label(URL.format(identifier), identifier, "compact", "tze-36")
				# A tail cut off by the tape edge would leave black dots in the last printable row.
				self.assertLess(max(dark_rows(image)), image.height - 1)

	def test_compact_identifier_without_descender_is_larger(self):
		# Room for the tail of Q is only made when the identifier has one, so the code size stays the same.
		without_q = render_label(URL.format("G65JJKS"), "G65JJKS", "compact", "tze-36")
		with_q = render_label(URL.format("YZM0S0Q"), "YZM0S0Q", "compact", "tze-36")
		self.assertEqual(without_q.size, with_q.size)
		text_top = max(QUIET_ZONE * 13, TAPE.offset) - TAPE.offset + 25 * 13 + QUIET_ZONE * 13

		def text_width(image):
			# Both identifiers have seven characters in a monospace font, so the width follows the font size.
			pixels = image.convert("L").load()
			columns = [x for x in range(image.width) if any(pixels[x, y] == 0 for y in range(text_top, image.height))]
			return max(columns) - min(columns)

		self.assertGreater(text_width(without_q), text_width(with_q) * 1.1)

	@patch("inventory.labels.DESCENDER_ROOM", "always")
	@patch("inventory.labels.MIN_CAP_MM", 3.5)
	def test_room_for_descenders_on_every_label_is_one_switch(self):
		image = render_label(URL.format("G65JJKS"), "G65JJKS", "compact", "tze-36")
		self.assertEqual(image.width, 25 * 12 + 2 * QUIET_ZONE * 12)

	def test_long_identifiers_get_smaller_text_not_a_larger_label(self):
		short = render_label(URL.format("G65JJKS"), "G65JJKS", "compact", "tze-36")
		long = render_label(URL.format("G65JJKSXX"), "OLD-IDENTIFIER", "compact", "tze-36")
		self.assertEqual(short.width, long.width)

	def test_zip_names_files_after_the_identifiers(self):
		archive = zipfile.ZipFile(io.BytesIO(labels.labels_zip(
			[("a", "G65JJKS"), ("b", "G65JJKS"), ("c", "a/b ü")], "compact", "tze-36",
		)))
		self.assertEqual(archive.namelist(), ["G65JJKS.png", "G65JJKS-2.png", "a_b_.png"])


@override_settings(APP_URL="https://inventory.example", SCAN_BASE_URL="")
class CodeLabelViewTests(TestCase):
	def setUp(self):
		self.user = CustomUser.objects.create_user(username="labels", password="password")
		self.inventory = Inventory.objects.create(name="Home", identifier="URB29")
		self.user.inventories.add(self.inventory)
		self.entry = InventoryEntry.objects.create(inventory=self.inventory, type="area", name="Area", identifier="G65JJKS")
		self.client = APIClient()
		self.client.force_authenticate(self.user)

	def labels(self, uuids=None, **options):
		uuids = [str(self.entry.uuid)] if uuids is None else uuids
		return self.client.post("/api/codes/label/", {"uuids": uuids, **options}, format="json")

	def test_one_entry_gives_a_png(self):
		with patch("inventory.views.label_png", wraps=labels.label_png) as png:
			response = self.labels(layout="compact")
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "image/png")
		png.assert_called_once_with("HTTPS://INVENTORY.EXAMPLE/I/URB29/G65JJKS", "G65JJKS", "compact", "tze-36")
		self.assertEqual(Image.open(io.BytesIO(response.content)).height, TAPE.print_dots)

	def test_large_is_the_default_layout(self):
		with patch("inventory.views.label_png", wraps=labels.label_png) as png:
			self.assertEqual(self.labels().status_code, 200)
		self.assertEqual(png.call_args.args[2], "large")

	def test_qr_code_follows_the_instance_setting(self):
		InstanceSettings.objects.update_or_create(pk=1, defaults={"qr_codes_include_url": False})
		with patch("inventory.views.label_png", wraps=labels.label_png) as png:
			self.labels()
		self.assertEqual(png.call_args.args[0], "G65JJKS")

	def test_several_entries_give_a_zip(self):
		other = InventoryEntry.objects.create(inventory=self.inventory, type="area", name="Other", identifier="YZM0S0Q")
		response = self.labels([str(self.entry.uuid), str(other.uuid)])
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "application/zip")
		self.assertEqual(zipfile.ZipFile(io.BytesIO(response.content)).namelist(), ["G65JJKS.png", "YZM0S0Q.png"])

	def test_rejects_unknown_options(self):
		self.assertEqual(self.labels(layout="huge").status_code, 400)
		self.assertEqual(self.labels(tape="tze-12").status_code, 400)
		self.assertEqual(self.labels([]).status_code, 400)

	def test_entries_of_other_inventories_are_rejected(self):
		other = InventoryEntry.objects.create(inventory=Inventory.objects.create(name="Other"), type="area", name="Area")
		response = self.labels([str(other.uuid)])
		self.assertEqual(response.status_code, 400)
		self.assertEqual(response.data["uuids"], [str(other.uuid)])

	def test_needs_a_login(self):
		response = APIClient().post("/api/codes/label/", {"uuids": [str(self.entry.uuid)]}, format="json")
		self.assertIn(response.status_code, (401, 403))
