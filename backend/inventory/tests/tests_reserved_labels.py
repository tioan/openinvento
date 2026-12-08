import json
import random
import re
import threading
import uuid
from unittest.mock import Mock, patch

from django.db import IntegrityError, connection
from django.test import TestCase, TransactionTestCase, override_settings
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.pdfgen import canvas
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from openinvento.api_errors import API_ERRORS
from test_support import CREDENTIAL

from ..label_codes import (
	check_character,
	format_label_code,
	generate_unused_codes,
	get_or_create_label,
	is_valid_label_code,
)
from ..models import CODE_CHARACTERS, Inventory, InventoryEntry, Label, ReservedLabel
from ..reserved_labels import (
	RESERVE_MAX,
	RESERVE_MIN,
	assign_reserved_label,
	generate_reserved_codes_pdf,
	reserve_labels,
)

PAGE_PATTERN = re.compile(rb"/Type\s*/Page(?!s)")
CODE_A = "G65JJKSJ"
CODE_B = "7GQ2MX43"


def make_code(payload):
	"""A valid label code for a 7 character payload."""
	return payload + check_character(payload)


CODE_C = make_code("ABCDEFG")
CODE_D = make_code("0123456")


class ReservedLabelTestCase(TestCase):
	def setUp(self):
		self.user = CustomUser.objects.create_user(username="reserver", password=CREDENTIAL)
		self.stranger = CustomUser.objects.create_user(username="stranger", password=CREDENTIAL)
		self.home = Inventory.objects.create(name="Home", identifier="HOME1")
		self.office = Inventory.objects.create(name="Office", identifier="OFFC1", label_code_grouping="2-2-2-2")
		self.foreign = Inventory.objects.create(name="Foreign", identifier="FORGN")
		self.home.users.add(self.user)
		self.office.users.add(self.user)
		self.foreign.users.add(self.stranger)
		self.entry = InventoryEntry.objects.create(inventory=self.home, type="area", name="Kitchen", identifier="KITCHEN")
		self.office_entry = InventoryEntry.objects.create(inventory=self.office, type="area", name="Desk", identifier="DESK")
		self.foreign_entry = InventoryEntry.objects.create(inventory=self.foreign, type="area", name="Vault", identifier="VAULT")
		self.client = APIClient()
		self.client.force_authenticate(self.user)
		self.stranger_client = APIClient()
		self.stranger_client.force_authenticate(self.stranger)

	def reserve(self, client=None, **body):
		body.setdefault("inventory", str(self.home.uuid))
		body.setdefault("count", 1)
		return (client or self.client).post("/api/codes/reserve/", body, format="json")

	def assign(self, client=None, **body):
		return (client or self.client).post("/api/codes/assign/", body, format="json")

	def lookup(self, client=None, **body):
		return (client or self.client).post("/api/codes/lookup/", body, format="json")

	def reserved(self, code, inventory=None):
		return ReservedLabel.objects.create(inventory=inventory or self.home, code=code)

	def assertApiError(self, response, status, code):
		self.assertEqual(response.status_code, status, getattr(response, "content", b"")[:300])
		body = response.json()
		self.assertEqual(body["code"], code)
		self.assertEqual(body["detail"], API_ERRORS[code].detail)
		self.assertEqual(API_ERRORS[code].status, status)
		return body

	def drawn_strings(self, response_factory):
		"""The strings drawn on the sheet, with the PDF itself returned as well."""
		drawn = []

		def record(canvas_self, x, y, text, *args, **kwargs):
			drawn.append(text)

		with patch.object(canvas.Canvas, "drawCentredString", autospec=True, side_effect=record):
			response = response_factory()
		return drawn, response


class ReserveSheetTests(ReservedLabelTestCase):
	def test_req_2_1_reserve_creates_n_distinct_valid_codes(self):
		response = self.reserve(count=5)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "application/pdf")
		self.assertEqual(response["Content-Disposition"], 'attachment; filename="openinvento-reserved-labels.pdf"')
		self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
		rows = list(ReservedLabel.objects.all())
		self.assertEqual(len(rows), 5)
		self.assertEqual({row.inventory_id for row in rows}, {self.home.uuid})
		self.assertEqual(len({row.code for row in rows}), 5)
		self.assertTrue(all(is_valid_label_code(row.code) for row in rows))

	def test_req_2_1_each_request_creates_new_codes(self):
		self.reserve(count=3)
		self.reserve(count=3)

		self.assertEqual(ReservedLabel.objects.count(), 6)
		self.assertEqual(len(set(ReservedLabel.objects.values_list("code", flat=True))), 6)

	def test_req_2_1_page_holds_eight_labels(self):
		for count, pages in ((1, 1), (8, 1), (9, 2), (16, 2), (17, 3)):
			response = self.reserve(count=count)
			pdf = b"".join(response.streaming_content)
			self.assertEqual(len(PAGE_PATTERN.findall(pdf)), pages, count)

	def test_req_2_1_horizontal_layout_also_holds_eight_labels(self):
		pdf = b"".join(self.reserve(count=9, layout="horizontal", size="a5", error_correction="L").streaming_content)

		self.assertEqual(len(PAGE_PATTERN.findall(pdf)), 2)

	def test_req_2_1_sheet_shows_only_the_grouped_codes(self):
		drawn, response = self.drawn_strings(lambda: self.reserve(count=5))

		self.assertEqual(response.status_code, 200)
		expected = sorted(format_label_code(code, "4-4") for code in ReservedLabel.objects.values_list("code", flat=True))
		self.assertEqual(sorted(drawn), expected)
		self.assertFalse(any("Kitchen" in text or ":" in text.replace("-", "") for text in drawn))

	def test_req_2_1_grouping_follows_the_inventory_or_the_request(self):
		drawn, _ = self.drawn_strings(lambda: self.reserve(inventory=str(self.office.uuid), count=2))
		codes = list(ReservedLabel.objects.values_list("code", flat=True))
		self.assertEqual(sorted(drawn), sorted(format_label_code(code, "2-2-2-2") for code in codes))

		ReservedLabel.objects.all().delete()
		drawn, _ = self.drawn_strings(lambda: self.reserve(inventory=str(self.office.uuid), count=2, grouping="none"))
		codes = list(ReservedLabel.objects.values_list("code", flat=True))
		self.assertEqual(sorted(drawn), sorted(codes))

	@override_settings(APP_URL="https://inventory.example", SCAN_BASE_URL="")
	def test_req_2_1_qr_value_is_the_scan_url_when_urls_are_on(self):
		InstanceSettings.objects.update_or_create(pk=1, defaults={"qr_codes_include_url": True})

		with patch("inventory.reserved_labels.QrCodeWidget", wraps=QrCodeWidget) as widget:
			self.assertEqual(self.reserve(count=3).status_code, 200)

		codes = ReservedLabel.objects.values_list("code", flat=True)
		self.assertEqual(widget.call_count, 3)
		self.assertEqual(
			sorted(call.args[0] for call in widget.call_args_list),
			sorted(f"HTTPS://INVENTORY.EXAMPLE/I/{code}" for code in codes),
		)
		self.assertTrue(all(call.kwargs == {"barLevel": "M"} for call in widget.call_args_list))

	@override_settings(APP_URL="https://inventory.example", SCAN_BASE_URL="")
	def test_req_2_1_qr_value_is_the_bare_code_when_urls_are_off(self):
		InstanceSettings.objects.update_or_create(pk=1, defaults={"qr_codes_include_url": False})

		with patch("inventory.reserved_labels.QrCodeWidget", wraps=QrCodeWidget) as widget:
			self.assertEqual(self.reserve(count=3, error_correction="L").status_code, 200)

		codes = ReservedLabel.objects.values_list("code", flat=True)
		self.assertEqual(sorted(call.args[0] for call in widget.call_args_list), sorted(codes))
		self.assertTrue(all(call.kwargs == {"barLevel": "L"} for call in widget.call_args_list))

	@override_settings(APP_URL="https://inventory.example", SCAN_BASE_URL="")
	def test_req_2_1_barcode_holds_the_bare_code(self):
		with patch("inventory.reserved_labels.createBarcodeDrawing", wraps=createBarcodeDrawing) as barcode:
			self.assertEqual(self.reserve(count=3, code_type="barcode").status_code, 200)

		codes = ReservedLabel.objects.values_list("code", flat=True)
		self.assertEqual(sorted(call.kwargs["value"] for call in barcode.call_args_list), sorted(codes))

	def test_req_2_1_unlisted_options_are_ignored(self):
		response = self.reserve(count=2, content="identifier", uuids=[str(self.entry.uuid)], name=True, unknown=1)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(ReservedLabel.objects.count(), 2)
		self.assertFalse(Label.objects.exists())

	def test_req_2_1_invalid_sheet_options_are_rejected_without_rows(self):
		for option, value in (
			("code_type", "dots"),
			("size", "a3"),
			("layout", "diagonal"),
			("error_correction", "H"),
			("grouping", "3-5"),
		):
			body = self.assertApiError(self.reserve(**{option: value}), 400, "invalid_parameter")
			self.assertEqual(body["params"]["parameter"], option)
			self.assertIn("allowed", body["params"])
		self.assertFalse(ReservedLabel.objects.exists())

	def test_req_2_1_count_is_checked_before_the_options(self):
		self.assertApiError(self.reserve(count=0, size="a3"), 400, "label_count_out_of_range")
		self.assertApiError(self.reserve(inventory="nope", count=0), 400, "inventory_not_accessible")


class ReserveCountTests(ReservedLabelTestCase):
	def test_req_2_2_invalid_counts_are_rejected_without_rows(self):
		invalid = (0, -1, 501, 1.5, 5.0, "abc", "5.0", " 5", "+5", "\u0665", "9" * 10000, "", True, False, None, [], {}, "0", "501", "-1")
		for value in invalid:
			body = self.assertApiError(self.reserve(count=value), 400, "label_count_out_of_range")
			self.assertEqual(body["params"], {"min": RESERVE_MIN, "max": RESERVE_MAX})
			self.assertIn("count", body["fields"])
		self.assertFalse(ReservedLabel.objects.exists())

	def test_req_2_2_valid_counts_are_accepted(self):
		for value, rows in ((1, 1), ("5", 5), ("05", 5), (3, 3)):
			ReservedLabel.objects.all().delete()
			self.assertEqual(self.reserve(count=value).status_code, 200, value)
			self.assertEqual(ReservedLabel.objects.count(), rows, value)

	def test_req_2_2_maximum_renders_once_and_creates_500_rows(self):
		with patch("inventory.views.generate_reserved_codes_pdf", wraps=generate_reserved_codes_pdf) as render:
			response = self.reserve(count=500)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(render.call_count, 1)
		self.assertEqual(ReservedLabel.objects.count(), 500)
		self.assertEqual(len(PAGE_PATTERN.findall(b"".join(response.streaming_content))), 63)

	def test_req_2_2_missing_count_or_inventory(self):
		response = self.client.post("/api/codes/reserve/", {"inventory": str(self.home.uuid)}, format="json")
		body = self.assertApiError(response, 400, "parameter_required")
		self.assertEqual(body["params"], {"parameter": "count"})
		response = self.client.post("/api/codes/reserve/", {"count": 2}, format="json")
		body = self.assertApiError(response, 400, "parameter_required")
		self.assertEqual(body["params"], {"parameter": "inventory"})
		self.assertFalse(ReservedLabel.objects.exists())

	def test_req_2_2_malformed_unknown_and_foreign_inventories_give_the_same_error(self):
		bodies = []
		for value in ("not-a-uuid", str(uuid.uuid4()), str(self.foreign.uuid), 7, ["x"]):
			bodies.append(self.assertApiError(self.reserve(inventory=value), 400, "inventory_not_accessible"))
		for body in bodies:
			self.assertEqual(body, bodies[0])
			self.assertIn("inventory", body["fields"])
		self.assertFalse(ReservedLabel.objects.exists())


class ScanReservedTests(ReservedLabelTestCase):
	def assertReserved(self, response, code, inventory):
		self.assertEqual(response.status_code, 200)
		body = response.json()
		self.assertIs(body["reserved"], True)
		self.assertEqual(body["code"], code)
		self.assertEqual(body["inventory"], {"uuid": str(inventory.uuid), "name": inventory.name})
		self.assertEqual(body["matches"], [])

	def test_req_2_3_label_code_scan_of_a_reserved_code(self):
		self.reserved(CODE_A)

		self.assertReserved(self.lookup(label_code=CODE_A), CODE_A, self.home)

	def test_req_2_3_typed_forms_of_a_reserved_code(self):
		self.reserved(CODE_A)

		for value in ("g65j-jksj", " G65J JKSJ ", "G6-5J-JK-SJ"):
			self.assertReserved(self.lookup(label_code=value), CODE_A, self.home)
			self.assertReserved(self.lookup(identifier=value), CODE_A, self.home)

	def test_req_2_3_bare_identifier_scan_of_a_reserved_code(self):
		self.reserved(CODE_A, inventory=self.office)

		self.assertReserved(self.lookup(identifier=CODE_A), CODE_A, self.office)
		self.assertReserved(self.lookup(identifier=CODE_A, inventory=str(self.home.uuid)), CODE_A, self.office)

	def test_req_2_3_reserved_code_never_returns_matches(self):
		self.reserved(CODE_A)

		for body in ({"label_code": CODE_A}, {"identifier": CODE_A}):
			self.assertEqual(self.lookup(**body).json()["matches"], [])

	def test_req_2_3_label_still_wins_over_reservation_lookup_for_assigned_codes(self):
		label = Label.objects.create(entry=self.entry, code=CODE_B)

		response = self.lookup(label_code=CODE_B)

		self.assertEqual(response.status_code, 200)
		self.assertNotIn("reserved", response.json())
		self.assertEqual(response.json()["matches"][0]["uuid"], str(label.entry.uuid))

	def test_req_2_3_scan_url_with_inventory_identifier_is_not_a_reserved_lookup(self):
		self.reserved(CODE_A)

		response = self.lookup(identifier=CODE_A, inventory_identifier="HOME1")

		self.assertApiError(response, 404, "code_not_found")

	def test_req_2_6_non_member_gets_the_same_answer_as_for_unknown_codes(self):
		self.reserved(CODE_A)
		answers = []
		for value in (CODE_A, CODE_C, "G65JJKSK"):
			for field in ("label_code", "identifier"):
				response = self.lookup(client=self.stranger_client, **{field: value})
				answers.append(self.assertApiError(response, 404, "code_not_found"))
		for body in answers:
			self.assertEqual(body, answers[0])
		self.assertNotIn("Home", json.dumps(answers))

	def test_req_2_6_member_of_another_inventory_only_sees_own_reservations(self):
		self.reserved(CODE_A, inventory=self.foreign)

		self.assertApiError(self.lookup(label_code=CODE_A), 404, "code_not_found")
		self.assertApiError(self.lookup(identifier=CODE_A), 404, "code_not_found")

	def test_req_2_6_unknown_codes_stay_not_found(self):
		self.assertApiError(self.lookup(label_code=CODE_C), 404, "code_not_found")
		self.assertApiError(self.lookup(identifier=CODE_C), 404, "code_not_found")


class AssignTests(ReservedLabelTestCase):
	def test_req_2_4_assign_creates_the_label_and_removes_the_reservation(self):
		self.reserved(CODE_A)

		response = self.assign(code=CODE_A, entry=str(self.entry.uuid))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json(), {
			"uuid": str(self.entry.uuid),
			"identifier": "KITCHEN",
			"name": "Kitchen",
			"type": "area",
			"inventory": {"uuid": str(self.home.uuid), "name": "Home"},
			"matched_by": "label_code",
		})
		self.assertEqual(Label.objects.get(entry=self.entry).code, CODE_A)
		self.assertFalse(ReservedLabel.objects.exists())

	def test_req_2_4_later_scan_returns_the_entry(self):
		self.reserved(CODE_A)
		self.assign(code=CODE_A, entry=str(self.entry.uuid))

		matches = self.lookup(label_code=CODE_A).json()["matches"]

		self.assertEqual([(match["uuid"], match["matched_by"]) for match in matches], [(str(self.entry.uuid), "label_code")])
		self.assertNotIn("reserved", self.lookup(label_code=CODE_A).json())

	def test_req_2_4_typed_code_is_accepted(self):
		self.reserved(CODE_A)

		self.assertEqual(self.assign(code="g65j-jksj", entry=str(self.entry.uuid)).status_code, 200)
		self.assertEqual(Label.objects.get(entry=self.entry).code, CODE_A)

	def test_req_2_5_entry_with_a_label_is_rejected_and_nothing_changes(self):
		Label.objects.create(entry=self.entry, code=CODE_B)
		self.reserved(CODE_A)

		self.assertApiError(self.assign(code=CODE_A, entry=str(self.entry.uuid)), 400, "label_already_assigned")

		self.assertEqual(Label.objects.get(entry=self.entry).code, CODE_B)
		self.assertTrue(ReservedLabel.objects.filter(code=CODE_A).exists())

	def test_ac8_unknown_used_and_invalid_codes(self):
		Label.objects.create(entry=self.office_entry, code=CODE_B)
		bodies = []
		for value in (CODE_C, CODE_B, "G65JJKSK", "nonsense", CODE_A):
			bodies.append(self.assertApiError(self.assign(code=value, entry=str(self.entry.uuid)), 404, "reserved_code_unknown"))
		for body in bodies:
			self.assertEqual(body, bodies[0])
		self.assertFalse(Label.objects.filter(entry=self.entry).exists())

	def test_ac8_missing_and_malformed_parameters(self):
		self.reserved(CODE_A)

		body = self.assertApiError(self.assign(entry=str(self.entry.uuid)), 400, "parameter_required")
		self.assertEqual(body["params"], {"parameter": "code"})
		body = self.assertApiError(self.assign(code=CODE_A), 400, "parameter_required")
		self.assertEqual(body["params"], {"parameter": "entry"})
		body = self.assertApiError(self.assign(code=CODE_A, entry="not-a-uuid"), 400, "invalid_parameter")
		self.assertEqual(body["params"]["parameter"], "entry")
		self.assertApiError(self.assign(code=CODE_C, entry="not-a-uuid"), 400, "invalid_parameter")
		self.assertTrue(ReservedLabel.objects.filter(code=CODE_A).exists())

	def test_ac9_entry_of_another_inventory_is_not_found(self):
		self.reserved(CODE_A)
		bodies = []
		for entry in (self.office_entry.uuid, self.foreign_entry.uuid, uuid.uuid4()):
			bodies.append(self.assertApiError(self.assign(code=CODE_A, entry=str(entry)), 404, "not_found"))
		for body in bodies:
			self.assertEqual(body, bodies[0])
		self.assertFalse(Label.objects.exists())
		self.assertTrue(ReservedLabel.objects.filter(code=CODE_A).exists())

	def test_ac10_non_member_cannot_assign_or_reserve(self):
		self.reserved(CODE_A)

		self.assertApiError(self.assign(client=self.stranger_client, code=CODE_A, entry=str(self.foreign_entry.uuid)), 404, "reserved_code_unknown")
		self.assertApiError(self.assign(client=self.stranger_client, code=CODE_A, entry=str(self.entry.uuid)), 404, "reserved_code_unknown")
		self.assertApiError(self.reserve(client=self.stranger_client, count=2), 400, "inventory_not_accessible")

		self.assertEqual(list(ReservedLabel.objects.values_list("code", flat=True)), [CODE_A])
		self.assertFalse(Label.objects.exists())

	def test_ac10_anonymous_callers_are_rejected_like_on_neighbor_endpoints(self):
		self.reserved(CODE_A)
		anonymous = APIClient()
		neighbor = anonymous.post("/api/codes/pdf/", {"uuids": [str(self.entry.uuid)]}, format="json").status_code
		self.assertIn(neighbor, (401, 403))

		reserve = anonymous.post("/api/codes/reserve/", {"inventory": str(self.home.uuid), "count": 1}, format="json")
		assign = anonymous.post("/api/codes/assign/", {"code": CODE_A, "entry": str(self.entry.uuid)}, format="json")

		self.assertEqual(reserve.status_code, neighbor)
		self.assertEqual(assign.status_code, neighbor)
		self.assertEqual(ReservedLabel.objects.count(), 1)
		self.assertFalse(Label.objects.exists())

	def test_ac11a_assigning_twice_succeeds_once(self):
		self.reserved(CODE_A)

		first = self.assign(code=CODE_A, entry=str(self.entry.uuid))
		other = InventoryEntry.objects.create(inventory=self.home, type="area", name="Garage")
		second = self.assign(code=CODE_A, entry=str(other.uuid))

		self.assertEqual(first.status_code, 200)
		self.assertApiError(second, 404, "reserved_code_unknown")
		self.assertEqual(list(Label.objects.values_list("code", flat=True)), [CODE_A])

	def test_ac11b_lost_race_for_the_entry_keeps_the_reservation(self):
		self.reserved(CODE_A)

		with patch.object(Label.objects, "create", side_effect=IntegrityError("entry taken")):
			response = self.assign(code=CODE_A, entry=str(self.entry.uuid))

		self.assertApiError(response, 400, "label_already_assigned")
		self.assertTrue(ReservedLabel.objects.filter(code=CODE_A).exists())
		self.assertFalse(Label.objects.exists())

	def test_ac11b_reservation_taken_in_between_is_unknown(self):
		reservation = self.reserved(CODE_A)
		ReservedLabel.objects.filter(pk=reservation.pk).delete()

		with self.assertRaises(Exception) as caught:
			assign_reserved_label(reservation, self.entry)

		self.assertEqual(caught.exception.code, "reserved_code_unknown")
		self.assertFalse(Label.objects.exists())

	def test_ac12_every_error_has_a_code_and_an_english_detail(self):
		for response, status, code in (
			(self.assign(code=CODE_C, entry=str(self.entry.uuid)), 404, "reserved_code_unknown"),
			(self.reserve(count=0), 400, "label_count_out_of_range"),
		):
			self.assertApiError(response, status, code)
		self.assertEqual(API_ERRORS["label_count_out_of_range"].detail, "The number of labels must be between 1 and 500.")
		self.assertEqual(API_ERRORS["label_already_assigned"].detail, "This entry already has a label code.")
		self.assertEqual(API_ERRORS["reserved_code_unknown"].detail, "This code is not reserved.")


class GenerateUnusedCodesTests(ReservedLabelTestCase):
	def test_returns_distinct_valid_codes(self):
		codes = generate_unused_codes(20)

		self.assertEqual(len(codes), 20)
		self.assertEqual(len(set(codes)), 20)
		self.assertTrue(all(is_valid_label_code(code) for code in codes))

	def test_skips_codes_of_both_tables_and_duplicates(self):
		Label.objects.create(entry=self.entry, code=CODE_A)
		self.reserved(CODE_B)

		with patch("inventory.label_codes.generate_label_code", side_effect=[CODE_A, CODE_B, CODE_C, CODE_C, CODE_D]):
			codes = generate_unused_codes(2)

		self.assertEqual(sorted(codes), sorted([CODE_C, CODE_D]))

	def test_gives_up_after_max_draws(self):
		Label.objects.create(entry=self.entry, code=CODE_A)

		with patch("inventory.label_codes.generate_label_code", return_value=CODE_A) as generator, self.assertRaises(RuntimeError):
			generate_unused_codes(3, max_draws=7)

		self.assertEqual(generator.call_count, 7)

	def test_default_bound_is_finite(self):
		Label.objects.create(entry=self.entry, code=CODE_A)

		with patch("inventory.label_codes.generate_label_code", return_value=CODE_A) as generator, self.assertRaises(RuntimeError):
			generate_unused_codes(3)

		self.assertEqual(generator.call_count, 3 * 10 + 50)


class ReserveServiceRaceTests(ReservedLabelTestCase):
	def test_ac11c_taken_codes_are_skipped(self):
		Label.objects.create(entry=self.entry, code=CODE_A)
		self.reserved(CODE_B)

		with patch("inventory.label_codes.generate_label_code", side_effect=[CODE_A, CODE_B, CODE_C]):
			codes, _pdf = reserve_labels(self.home, 1, lambda codes: b"%PDF")

		self.assertEqual(codes, [CODE_C])
		self.assertEqual(sorted(ReservedLabel.objects.values_list("code", flat=True)), sorted([CODE_B, CODE_C]))

	def test_ac11d_clash_rolls_back_discards_the_pdf_and_retries(self):
		render = Mock(return_value=b"%PDF")

		with patch("inventory.reserved_labels.labels_with_codes", side_effect=[True, False]) as clash:
			codes, pdf = reserve_labels(self.home, 3, render)

		self.assertEqual(clash.call_count, 2)
		self.assertEqual(render.call_count, 2)
		first_codes = render.call_args_list[0].args[0]
		self.assertEqual(render.call_args_list[1].args[0], codes)
		self.assertTrue(set(first_codes).isdisjoint(codes))
		self.assertEqual(pdf, b"%PDF")
		self.assertEqual(sorted(ReservedLabel.objects.values_list("code", flat=True)), sorted(codes))
		self.assertEqual(ReservedLabel.objects.count(), 3)

	def test_ac11d_integrity_error_of_bulk_create_is_retried(self):
		real_bulk_create = ReservedLabel.objects.bulk_create
		calls = []

		def flaky(objects, *args, **kwargs):
			calls.append(len(objects))
			if len(calls) == 1:
				raise IntegrityError("duplicate")
			return real_bulk_create(objects, *args, **kwargs)

		with patch.object(ReservedLabel.objects, "bulk_create", side_effect=flaky):
			codes, _pdf = reserve_labels(self.home, 2, lambda codes: b"%PDF")

		self.assertEqual(len(calls), 2)
		self.assertEqual(sorted(ReservedLabel.objects.values_list("code", flat=True)), sorted(codes))
		self.assertEqual(len(codes), 2)

	def test_ac11d_gives_up_after_ten_clashes(self):
		render = Mock(return_value=b"%PDF")

		with patch("inventory.reserved_labels.labels_with_codes", return_value=True), self.assertRaises(RuntimeError):
			reserve_labels(self.home, 2, render)

		self.assertEqual(render.call_count, 10)
		self.assertFalse(ReservedLabel.objects.exists())

	def test_ac11e_first_print_skips_a_reserved_code(self):
		self.reserved(CODE_A)

		with patch("inventory.label_codes.generate_label_code", side_effect=[CODE_A, CODE_B]):
			label = get_or_create_label(self.entry)

		self.assertEqual(label.code, CODE_B)
		self.assertEqual(list(ReservedLabel.objects.values_list("code", flat=True)), [CODE_A])

	def test_ac11f_exhausted_generator_gives_500_and_no_rows(self):
		Label.objects.create(entry=self.entry, code=CODE_A)
		self.client.raise_request_exception = False

		with patch("inventory.label_codes.generate_label_code", return_value=CODE_A):
			response = self.reserve(count=3)

		self.assertApiError(response, 500, "server_error")
		self.assertFalse(ReservedLabel.objects.exists())

	def test_ac11g_render_failure_gives_500_and_no_rows(self):
		self.client.raise_request_exception = False

		with patch("inventory.views.generate_reserved_codes_pdf", side_effect=ValueError("render failed")):
			response = self.reserve(count=3)

		self.assertApiError(response, 500, "server_error")
		self.assertFalse(ReservedLabel.objects.exists())


class ReservedCodeUniquenessPropertyTests(ReservedLabelTestCase):
	def assertInvariants(self, expected_total):
		labels = list(Label.objects.values_list("code", flat=True))
		reserved = list(ReservedLabel.objects.values_list("code", flat=True))
		codes = labels + reserved
		self.assertTrue(all(is_valid_label_code(code) for code in codes))
		self.assertEqual(len(set(codes)), len(codes))
		self.assertEqual(len(codes), expected_total)

	def test_property_1_codes_stay_valid_and_unique_across_both_tables(self):
		rng = random.Random(186)  # nosec B311 - a fixed seed makes the test repeatable, no security use
		expected_total = 0
		entry_number = 0
		for _step in range(300):
			operation = rng.choice(("reserve", "assign", "print"))
			free_entries = list(InventoryEntry.objects.filter(inventory=self.home, label__isnull=True))
			if operation != "reserve" and not free_entries:
				entry_number += 1
				free_entries = [InventoryEntry.objects.create(inventory=self.home, type="area", name=f"Entry {entry_number}")]
			if operation == "reserve":
				count = rng.randint(1, 5)
				codes, _pdf = reserve_labels(self.home, count, lambda codes: b"%PDF")
				self.assertEqual(len(codes), count)
				expected_total += count
			elif operation == "assign":
				reservations = list(ReservedLabel.objects.filter(inventory=self.home))
				if reservations:
					assign_reserved_label(rng.choice(reservations), rng.choice(free_entries))
			else:
				get_or_create_label(rng.choice(free_entries))
				expected_total += 1
			self.assertInvariants(expected_total)

	def test_property_1_generated_batches_avoid_every_existing_code(self):
		rng = random.Random(186)  # nosec B311 - a fixed seed makes the test repeatable, no security use
		pool = []
		while len(pool) < 30:
			payload = "".join(rng.choice(CODE_CHARACTERS) for _ in range(7))
			if make_code(payload) not in pool:
				pool.append(make_code(payload))
		for code in pool[:10]:
			entry = InventoryEntry.objects.create(inventory=self.home, type="area", name=f"Entry {code}")
			Label.objects.create(entry=entry, code=code)
		for code in pool[10:20]:
			self.reserved(code)
		free = set(pool[20:])

		with patch("inventory.label_codes.generate_label_code", side_effect=lambda: rng.choice(pool)):
			for _batch in range(200):
				codes = generate_unused_codes(rng.randint(1, 5))
				self.assertEqual(len(set(codes)), len(codes))
				self.assertTrue(set(codes) <= free)


class AssignThreadTests(TransactionTestCase):
	def test_ac11_parallel_assignments_never_duplicate_a_label(self):
		user = CustomUser.objects.create_user(username="threads", password=CREDENTIAL)
		home = Inventory.objects.create(name="Home", identifier="HOME1")
		home.users.add(user)
		first = InventoryEntry.objects.create(inventory=home, type="area", name="One")
		second = InventoryEntry.objects.create(inventory=home, type="area", name="Two")
		ReservedLabel.objects.create(inventory=home, code=CODE_A)
		results = []
		barrier = threading.Barrier(2)

		def work(entry):
			try:
				client = APIClient(raise_request_exception=False)
				client.force_authenticate(user)
				barrier.wait(timeout=10)
				response = client.post("/api/codes/assign/", {"code": CODE_A, "entry": str(entry.uuid)}, format="json")
				results.append((response.status_code, response.json().get("code")))
			finally:
				connection.close()

		threads = [threading.Thread(target=work, args=(entry,)) for entry in (first, second)]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=30)

		# SQLite can lock the database while two threads write, which gives a 500 for one request. The test
		# therefore proves only the invariant below: no code ends up on two entries, and none is lost.
		allowed = {(200, None), (400, "label_already_assigned"), (404, "reserved_code_unknown"), (500, "server_error")}
		self.assertEqual(len(results), 2)
		for result in results:
			self.assertIn(result, allowed)
		# Either the label exists or the reservation does, never both and never neither.
		self.assertEqual(Label.objects.filter(code=CODE_A).count() + ReservedLabel.objects.filter(code=CODE_A).count(), 1)
		self.assertLessEqual(Label.objects.count(), 1)
