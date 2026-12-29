from datetime import date
from uuid import UUID

from rest_framework.test import APIClient

from account_auth.models import InstanceSettings
from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    InventoryEntry,
    Piece,
)
from inventory.pieces import mark_back, mark_gone
from modules.publicpage.models import PublicPage

from ..models import Purchase, PurchasedPiece, PurchaseReturn
from ..serializers import add_months
from .base import PurchasesTestCase


def new(*numbers, **fields):
    return [{"serial_number": number, **fields} for number in numbers]


class PurchasedPiecesTestCase(PurchasesTestCase):
    def get(self, purchase, user=None):
        return self.call(user or self.viewer, "get", f"purchases/{purchase['uuid']}/").json()

    def link(self, purchase, pieces, line=0, user=None, **data):
        path = f"lines/{purchase['lines'][line]['id']}/pieces/"
        return self.call(user or self.recorder, "post", path, {"pieces": pieces, **data})

    def undo(self, purchase, *pieces, line=None):
        path = f"purchases/{purchase['uuid']}/" if line is None else f"lines/{purchase['lines'][line]['id']}/"
        return self.call(self.recorder, "delete", f"{path}?remove_stock=true", {"pieces": pieces})

    def move(self, entry, inventory):
        entry.refresh_from_db()
        entry.inventory = inventory
        entry.save()

    def set_field(self, key, value, field_type="text"):
        if self.article.category is None:
            self.article.category = ArticleCategory.objects.create(name="Devices", inventory=self.inventory)
            self.article.save()
        field = CategoryField.objects.create(
            category=self.article.category, inventory=self.inventory, key=key, label=key, field_type=field_type,
        )
        return ArticleFieldValue.objects.create(entry=self.article, field=field, value=value)

    @staticmethod
    def numbers(line):
        return [piece["serial_number"] for piece in line["pieces"]]


class RecordingPiecesTests(PurchasedPiecesTestCase):
    def test_a_new_article_gets_its_pieces(self):
        article = {"name": "Radio"}
        pieces = [*new("SN-1", "SN-2"), {"note": "Blue sticker", "warranty_until": "2027-01-31"}]
        [line] = self.purchase(
            self.line(quantity=4, kind="new", article=article, pieces=pieces, warranty_until="2028-03-01"),
        )["lines"]
        radio = InventoryEntry.objects.get(name="Radio")
        self.assertEqual((radio.quantity, self.pieces_of(radio)), (4, (["Blue sticker", "SN-1", "SN-2"], [])))
        self.assertEqual(line["warranty_until"], "2028-03-01")
        self.assertEqual(line["pieces"][2], {
            "id": PurchasedPiece.objects.get(note="Blue sticker").pk,
            "piece": str(Piece.objects.get(note="Blue sticker").pk), "serial_number": "", "note": "Blue sticker",
            "gone": False, "returned": None, "warranty_until": "2027-01-31",
        })

    def test_bought_pieces_have_room_in_the_stock(self):
        self.purchase(self.line(quantity=2, kind="stock", pieces=new("SN-1", "SN-2")))
        self.assertEqual((self.quantity(), self.pieces_of()), (12, (["SN-1", "SN-2"], [])))

    def test_more_pieces_than_stock_before_stay_an_open_question(self):
        """Nobody has said yet which one is gone. Recording a purchase neither fails nor changes that."""
        self.record_pieces("OLD-1", "OLD-2")
        for quantity in (1, 0, -2):
            with self.subTest(quantity=quantity):
                InventoryEntry.objects.filter(pk=self.article.pk).update(quantity=quantity)
                self.purchase(self.line(quantity=1, kind="stock", pieces=new(f"SN{quantity}")))
                self.assertEqual(self.quantity(), quantity + 1)

    def test_a_piece_that_was_gone_is_bought_again(self):
        pieces = self.record_pieces("SN-1", "SN-2")
        Piece.objects.filter(pk=pieces["SN-1"]).update(gone_at="2026-01-01T00:00Z")
        self.purchase(self.line(quantity=2, kind="stock", pieces=[{"piece": pieces["SN-1"]}, *new("SN-3")]))
        self.assertEqual((self.quantity(), self.pieces_of()), (12, (["SN-1", "SN-2", "SN-3"], [])))
        response = self.post_purchase(self.line(kind="stock", pieces=[{"piece": pieces["SN-2"]}]))
        self.assertError(response, 400, "piece_already_in_stock")
        self.assertEqual((response.json()["params"], self.quantity()), ({"line": 1}, 12))

    def test_documenting_chooses_recorded_pieces_or_adds_missing_ones(self):
        pieces = self.record_pieces("SN-1", "SN-2")
        Piece.objects.filter(pk=pieces["SN-2"]).update(gone_at="2026-01-01T00:00Z")
        chosen = [{"piece": pieces["SN-1"]}, {"piece": pieces["SN-2"]}, *new("SN-3")]
        [line] = self.purchase(self.line(quantity=3, pieces=chosen))["lines"]
        self.assertEqual(self.numbers(line), ["SN-1", "SN-2", "SN-3"])
        self.assertEqual([piece["gone"] for piece in line["pieces"]], [False, True, False])
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["SN-1", "SN-3"], ["SN-2"])))

    def test_documenting_adds_pieces_only_within_the_stock(self):
        InventoryEntry.objects.filter(pk=self.article.pk).update(quantity=1)
        response = self.post_purchase(self.line(quantity=2, pieces=new("SN-1", "SN-2")))
        self.assertError(response, 400, "more_pieces_than_stock")
        self.assertEqual((Purchase.objects.count(), Piece.objects.count()), (0, 0))

    def test_refused_pieces_leave_nothing(self):
        other = InventoryEntry.objects.create(name="Vise", inventory=self.inventory, type="article", quantity=5)
        known, foreign = self.record_pieces("SN-1")["SN-1"], self.record_pieces("SN-9", entry=other)["SN-9"]
        for line, code in (
            (self.line(kind="stock", pieces=new("A", "B")), "purchases_too_many_pieces"),
            (self.line(kind="stock", quantity=2, pieces=new("A", "a")), "serial_number_exists"),
            (self.line(kind="stock", pieces=new("sn-1")), "serial_number_exists"),
            (self.line(kind="stock", pieces=[{"piece": foreign}]), "piece_not_found"),
            (self.line(pieces=[{"piece": foreign}]), "piece_not_found"),
            (self.line(quantity=2, pieces=[{"piece": known}] * 2), "purchases_piece_listed"),
            (self.line(pieces=[{}]), "piece_incomplete"),
            (self.line(pieces=[{"piece": known, "serial_number": "A"}]), "validation_error"),
            (self.line(pieces=new("A" * 101)), "validation_error"),
            (self.line(kind="new", article={"name": "Radio"}, pieces=[{"piece": known}]), "validation_error"),
            (self.line(warranty_until="soon"), "validation_error"),
        ):
            with self.subTest(code=code, line=line):
                self.assertError(self.post_purchase(self.line(kind="stock"), line), 400, code)
        self.assertEqual((Purchase.objects.count(), self.quantity(), Piece.objects.count()), (0, 10, 2))
        self.assertFalse(InventoryEntry.objects.filter(name="Radio").exists())

    def test_the_same_piece_in_two_lines_is_refused(self):
        known = self.record_pieces("SN-1")["SN-1"]
        response = self.post_purchase(self.line(pieces=[{"piece": known}]), self.line(pieces=[{"piece": known}]))
        self.assertError(response, 400, "purchases_piece_listed")
        self.assertEqual(response.json()["params"], {"line": 2})

    def test_the_number_from_the_field_is_taken_over(self):
        """It becomes a piece too, but not one of this purchase."""
        self.set_field("serial_number", "OLD", "barcode")
        self.assertEqual(self.card()["field_serial_number"], "OLD")
        line = self.line(kind="stock", pieces=new("SN-1"))
        self.assertError(self.post_purchase(line), 400, "serial_number_in_field")
        [saved] = self.purchase({**line, "take_field": True})["lines"]
        self.assertEqual((self.numbers(saved), self.pieces_of()), (["SN-1"], (["OLD", "SN-1"], [])))
        self.assertIsNone(self.card()["field_serial_number"])

    def test_the_number_from_the_field_can_be_the_bought_one(self):
        self.set_field("serial_number", "OLD", "barcode")
        [saved] = self.purchase(self.line(pieces=new("old"), take_field=True))["lines"]
        self.assertEqual((self.numbers(saved), self.pieces_of()), (["old"], (["old"], [])))


class LaterTests(PurchasedPiecesTestCase):
    def test_pieces_are_added_to_a_saved_line(self):
        known = self.record_pieces("SN-1")["SN-1"]
        purchase = self.purchase(self.line(quantity=3), self.line())
        response = self.link(purchase, [{"piece": known, "warranty_until": "2027-05-05"}, *new("SN-2")])
        self.assertEqual(response.status_code, 201, response.content)
        line = response.json()["lines"][0]
        self.assertEqual((self.numbers(line), self.quantity()), (["SN-1", "SN-2"], 10))
        self.assertEqual([piece["warranty_until"] for piece in line["pieces"]], ["2027-05-05", None])
        self.assertError(self.link(purchase, new("SN-3", "SN-4")), 400, "purchases_too_many_pieces")
        self.assertError(self.link(purchase, [{"piece": known}], line=1), 400, "purchases_piece_listed")
        self.assertEqual(Piece.objects.count(), 2)

    def test_not_for_an_article_that_is_gone_or_moved(self):
        purchase = self.purchase(self.line())
        self.move(self.article, self.elsewhere)
        self.assertError(self.link(purchase, new("SN-1")), 400, "purchases_article_unavailable")
        self.article.delete()
        self.assertError(self.link(purchase, new("SN-1")), 400, "purchases_article_unavailable")

    def test_unlinking_keeps_the_piece(self):
        purchase = self.purchase(self.line(quantity=2, pieces=new("SN-1", "SN-2")))
        path = f"pieces/{purchase['lines'][0]['pieces'][0]['id']}/"
        response = self.call(self.recorder, "delete", path)
        self.assertEqual(self.numbers(response.json()["lines"][0]), ["SN-2"])
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["SN-1", "SN-2"], [])))
        self.assertEqual(self.call(self.recorder, "delete", path).status_code, 404)

    def test_access(self):
        purchase = self.purchase(self.line(quantity=2, pieces=new("SN-1")))
        piece = f"pieces/{purchase['lines'][0]['pieces'][0]['id']}/"
        for user, status in ((self.viewer, 403), (self.member, 404), (self.stranger, 404)):
            with self.subTest(user=user.username):
                self.assertEqual(self.link(purchase, new("SN-2"), user=user).status_code, status)
                self.assertEqual(self.call(user, "patch", piece, {"warranty_until": None}).status_code, status)
                self.assertEqual(self.call(user, "delete", piece).status_code, status)
        self.assertEqual(self.call(self.owner, "delete", piece).status_code, 200)


class WarrantyTests(PurchasedPiecesTestCase):
    def test_per_line_without_any_pieces(self):
        purchase = self.purchase(self.line(quantity=5, warranty_until="2028-03-01"))
        self.assertEqual(self.card()["lines"][0]["warranty_until"], "2028-03-01")
        path, line = f"purchases/{purchase['uuid']}/", purchase["lines"][0]["id"]
        for values, expected in (({}, "2028-03-01"), ({"warranty_until": "2029-01-01"}, "2029-01-01"), ({"warranty_until": None}, None)):
            data = self.call(self.recorder, "patch", path, {"lines": [{"id": line, "amount": "10", **values}]}).json()
            self.assertEqual(data["lines"][0]["warranty_until"], expected)

    def test_a_piece_follows_its_line_unless_it_differs(self):
        purchase = self.purchase(
            self.line(quantity=2, warranty_until="2028-03-01", pieces=new("SN-1", warranty_until="2028-03-01")),
        )
        piece = purchase["lines"][0]["pieces"][0]
        self.assertIsNone(piece["warranty_until"])
        for value, expected in (("2030-01-01", "2030-01-01"), ("2028-03-01", None), ("2030-01-01", "2030-01-01"), (None, None)):
            response = self.call(self.recorder, "patch", f"pieces/{piece['id']}/", {"warranty_until": value})
            self.assertEqual(response.json()["lines"][0]["pieces"][0]["warranty_until"], expected)
        self.assertEqual(self.call(self.recorder, "patch", f"pieces/{piece['id']}/", {}).status_code, 400)

    def test_the_card_compares_it_with_the_field(self):
        self.assertIsNone(self.card()["article_warranty_months"])
        value = self.set_field("warranty_months", 24, "number")
        self.purchase(self.line())
        self.assertEqual((self.card()["article_warranty_months"], self.card()["warranty_differs"]), (24, False))
        self.purchase(self.line(warranty_until="2029-03-01"))
        self.assertTrue(self.card()["warranty_differs"])
        self.purchase(self.line(warranty_until="2028-03-01"))
        self.assertFalse(self.card()["warranty_differs"])
        for stored, months in (("12", 12), (0, None), (True, None), (1.5, None), ("two years", None), (None, None)):
            value.value = stored
            value.save()
            self.assertEqual(self.card()["article_warranty_months"], months)

    def test_months(self):
        for day, months, expected in (
            (date(2026, 3, 1), 24, date(2028, 3, 1)), (date(2026, 1, 31), 1, date(2026, 2, 28)),
            (date(2024, 2, 29), 12, date(2025, 2, 28)), (date(2026, 12, 15), 12, date(2027, 12, 15)),
            (date(9999, 12, 1), 1, None),
        ):
            self.assertEqual(add_months(day, months), expected)

    def test_only_those_who_see_purchases_see_it(self):
        self.purchase(self.line(kind="stock", pieces=new("SN-1"), warranty_until="2028-03-01"))
        client = APIClient()
        client.force_authenticate(self.member)
        paths = ("entries/{}/pieces/", "entries/{}/", "search/?q=SN-1&inventory=" + str(self.inventory.pk))
        for path in ("purchases/entries/{}/", *paths):
            response = client.get(f"/api/{path.format(self.article.pk)}")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("2028-03-01", response.content.decode())
            self.assertNotIn("warranty", response.content.decode())

    def test_public_pages_show_nothing(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["purchases", "publicpage"]
        settings.save()
        self.purchase(self.line(kind="stock", pieces=new("PRIVATE-1"), warranty_until="2028-03-01"))
        self.article.refresh_from_db()
        PublicPage.objects.create(entry=self.article, show_photo=True)
        response = APIClient().get(f"/api/publicpage/scan/{self.inventory.identifier}/{self.article.identifier}/")
        self.assertEqual(response.status_code, 200, response.content)
        for secret in ("PRIVATE", "warranty", "2028-03-01", "Example Shop"):
            self.assertNotIn(secret, response.content.decode())


class RememberedPiecesTests(PurchasedPiecesTestCase):
    """What a purchase says about pieces that are deleted or in another inventory."""

    def setUp(self):
        super().setUp()
        self.bought = self.purchase(self.line(kind="stock", quantity=2, pieces=[*new("SN-1"), {"note": "Dented"}]))
        self.piece, self.noted = Piece.objects.order_by("created_at")

    def rename(self, number):
        self.piece.serial_number = number
        self.piece.save()

    def seen(self):
        return self.get(self.bought)["lines"][0]["pieces"][0]

    def test_the_current_number_is_shown_and_kept_when_the_piece_is_deleted(self):
        self.rename("SN-1-corrected")
        self.assertEqual(self.seen()["serial_number"], "SN-1-corrected")
        self.piece.delete()
        self.noted.delete()
        first, second = self.get(self.bought)["lines"][0]["pieces"]
        self.assertEqual((first["serial_number"], first["piece"], first["gone"]), ("SN-1-corrected", None, None))
        self.assertEqual((second["serial_number"], second["note"]), ("", "Dented"))

    def test_a_deleted_article_leaves_the_numbers(self):
        self.rename("SN-1-corrected")
        self.article.delete()
        [line] = self.get(self.bought)["lines"]
        self.assertEqual((line["entry"], self.numbers(line)), (None, ["SN-1-corrected", ""]))
        found = self.call(self.viewer, "get", f"{self.base}purchases/?search=corrected").json()
        self.assertEqual(found["count"], 1)

    def test_nothing_from_another_inventory(self):
        self.rename("SN-1-here")
        self.move(self.article, self.elsewhere)
        self.rename("SECRET")
        Piece.objects.filter(pk=self.piece.pk).update(gone_at="2026-05-05T00:00Z")

        def check():
            response = self.call(self.viewer, "get", f"purchases/{self.bought['uuid']}/")
            seen = response.json()["lines"][0]["pieces"][0]
            self.assertEqual((seen["serial_number"], seen["piece"], seen["gone"]), ("SN-1-here", None, None))
            listed = self.call(self.viewer, "get", f"{self.base}purchases/")
            for answer in (response, listed):
                self.assertNotIn("SECRET", answer.content.decode())
            self.assertEqual(self.call(self.viewer, "get", f"{self.base}purchases/?search=SECRET").json()["count"], 0)
            self.assertEqual(response.json()["pieces_in_stock"], {})

        check()
        # Neither does deleting it there tell what it was called at last.
        self.piece.refresh_from_db()
        self.piece.delete()
        check()

    def test_an_article_that_comes_back(self):
        self.move(self.article, self.elsewhere)
        self.rename("SN-1-new")
        self.move(self.article, self.inventory)
        self.assertEqual((self.seen()["serial_number"], self.seen()["piece"]), ("SN-1-new", str(self.piece.pk)))
        self.move(self.article, self.elsewhere)
        self.assertEqual(self.seen()["serial_number"], "SN-1-new")

    def test_the_latest_purchase_counts(self):
        Piece.objects.filter(pk=self.piece.pk).update(gone_at="2026-05-05T00:00Z")
        again = self.line(kind="stock", pieces=[{"piece": str(self.piece.pk)}], warranty_until="2029-01-01")
        self.purchase(again, purchased_on="2026-06-01")
        card = self.card()
        newer, older = card["lines"]
        self.assertEqual((newer["purchased_on"], older["purchased_on"]), ("2026-06-01", "2026-03-01"))
        self.assertEqual([piece["bought_again"] for piece in newer["pieces"] + older["pieces"]], [False, True, False])
        self.assertEqual([piece["purchased"] for piece in card["pieces"]], [True, True])

    def test_deleted_pieces_are_not_taken_for_the_same_one(self):
        self.article.pieces.all().delete()
        pieces = [piece for line in self.card()["lines"] for piece in line["pieces"]]
        self.assertEqual([(piece["piece"], piece["bought_again"]) for piece in pieces], [(None, False), (None, False)])


class TakingOutTests(PurchasedPiecesTestCase):
    """Undoing and returning say which pieces go."""

    def setUp(self):
        super().setUp()
        self.record_pieces("OLD")
        self.bought = self.purchase(self.line("30.00", kind="stock", quantity=3, pieces=new("SN-1", "SN-2")))
        self.ids = {piece.serial_number: str(piece.pk) for piece in Piece.objects.all()}

    def test_undoing_takes_the_chosen_pieces(self):
        listed = self.get(self.bought)["pieces_in_stock"][str(self.article.pk)]
        self.assertEqual({piece["serial_number"] for piece in listed}, {"OLD", "SN-1", "SN-2"})
        self.assertEqual(self.undo(self.bought, self.ids["SN-1"], self.ids["SN-2"]).status_code, 204)
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["OLD"], ["SN-1", "SN-2"])))

    def test_removing_a_line_takes_the_chosen_pieces(self):
        self.assertEqual(self.undo(self.bought, self.ids["OLD"], line=0).status_code, 200)
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["SN-1", "SN-2"], ["OLD"])))

    def test_only_the_record_leaves_all_pieces(self):
        self.call(self.recorder, "delete", f"purchases/{self.bought['uuid']}/")
        self.assertEqual((self.quantity(), self.pieces_of()), (13, (["OLD", "SN-1", "SN-2"], [])))

    def test_refused_choices_leave_everything(self):
        vise = InventoryEntry.objects.create(name="Vise", inventory=self.inventory, type="article", quantity=5)
        foreign = self.record_pieces("SN-9", entry=vise)["SN-9"]
        self.assertError(self.undo(self.bought, foreign), 400, "piece_not_found")
        self.give_back(self.bought, quantity=2, pieces=[self.ids["SN-1"]])
        self.assertError(self.undo(self.bought, self.ids["SN-1"]), 400, "piece_already_gone")
        self.assertError(self.undo(self.bought, self.ids["OLD"], self.ids["SN-2"]), 400, "purchases_too_many_pieces")
        self.assertEqual((self.quantity(), Purchase.objects.count()), (11, 1))

    def test_two_lines_of_one_article_count_together(self):
        purchase = self.purchase(
            self.line(kind="stock", quantity=1, pieces=new("A")), self.line(kind="stock", quantity=1, pieces=new("B")),
        )
        both = Piece.objects.filter(serial_number__in=("A", "B")).values_list("pk", flat=True)
        self.assertEqual(self.undo(purchase, *map(str, both)).status_code, 204)
        self.assertEqual((self.quantity(), self.pieces_of()[1]), (13, ["A", "B"]))

    def test_a_return_and_its_deletion(self):
        returned = self.give_back(self.bought, quantity=2, pieces=[self.ids["SN-1"]])
        [line] = self.get(self.bought)["lines"]
        self.assertEqual([(piece["returned"], piece["gone"]) for piece in line["pieces"]], [(returned, True), (None, False)])
        self.assertEqual((self.quantity(), self.pieces_of()), (11, (["OLD", "SN-2"], ["SN-1"])))
        unlink = self.call(self.recorder, "delete", f"pieces/{line['pieces'][0]['id']}/")
        self.assertError(unlink, 400, "purchases_piece_returned")
        response = self.call(self.recorder, "delete", f"returns/{returned}/")
        self.assertEqual([piece["returned"] for piece in response.json()["lines"][0]["pieces"]], [None, None])
        self.assertEqual((self.quantity(), self.pieces_of()), (13, (["OLD", "SN-1", "SN-2"], [])))

    def test_deleting_a_return_when_the_piece_is_back_or_deleted(self):
        returned = self.give_back(self.bought, quantity=2, pieces=[self.ids["SN-1"], self.ids["SN-2"]])
        self.article.refresh_from_db()
        mark_back(self.article, UUID(self.ids["SN-1"]))
        Piece.objects.get(pk=self.ids["SN-2"]).delete()
        self.assertEqual(self.quantity(), 12)
        self.assertEqual(self.call(self.recorder, "delete", f"returns/{returned}/").status_code, 200)
        self.assertEqual((self.quantity(), self.pieces_of()), (13, (["OLD", "SN-1"], [])))

    def test_deleting_a_return_when_the_piece_left_the_stock_again(self):
        returned = self.give_back(self.bought, pieces=[self.ids["SN-1"]])
        self.article.refresh_from_db()
        mark_back(self.article, UUID(self.ids["SN-1"]))
        mark_gone(self.article, UUID(self.ids["SN-1"]))
        self.assertEqual(self.call(self.recorder, "delete", f"returns/{returned}/").status_code, 200)
        self.assertEqual((self.quantity(), self.pieces_of()), (12, (["OLD", "SN-2"], ["SN-1"])))

    def test_a_returned_piece_belongs_to_the_line(self):
        self.give_back(self.bought, pieces=[self.ids["OLD"]])
        self.assertEqual(self.numbers(self.get(self.bought)["lines"][0]), ["SN-1", "SN-2", "OLD"])
        # All three pieces of the line are known now, so a fourth one can't be from it.
        other = self.record_pieces("X")["X"]
        self.assertError(self.return_pieces(self.bought, pieces=[other]), 400, "purchases_too_many_pieces")
        self.assertEqual((self.quantity(), PurchaseReturn.objects.count()), (12, 1))

    def test_a_return_without_the_stock_only_marks_the_pieces(self):
        """The stock was lowered before, and the card asks which piece is gone. The return answers that."""
        InventoryEntry.objects.filter(pk=self.article.pk).update(quantity=2)
        returned = self.give_back(self.bought, pieces=[self.ids["SN-1"]], remove_stock=False)
        self.assertEqual((self.quantity(), self.pieces_of()), (2, (["OLD", "SN-2"], ["SN-1"])))
        self.call(self.recorder, "delete", f"returns/{returned}/")
        self.assertEqual((self.quantity(), self.pieces_of()[1]), (2, []))

    def test_refused_returns(self):
        for pieces, code in (
            ([self.ids["SN-1"], self.ids["SN-2"]], "purchases_too_many_pieces"),
            (["00000000-0000-4000-8000-000000000000"], "piece_not_found"), (["x"], "validation_error"),
        ):
            self.assertError(self.return_pieces(self.bought, pieces=pieces), 400, code)
        self.move(self.article, self.elsewhere)
        self.assertError(self.return_pieces(self.bought, pieces=[self.ids["SN-1"]]), 400, "piece_not_found")
        self.assertEqual((PurchaseReturn.objects.count(), self.quantity()), (0, 13))
