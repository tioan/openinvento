"""Choosing the recorded pieces with their serial numbers when something is sold."""

from datetime import timedelta
from uuid import uuid4

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import get_resolver
from django.utils import timezone

from account_auth.models import InstanceSettings, Notification
from inventory.models import EntryPhoto, InventoryEntry, Piece
from modules.collections.tests.tests_public import photo_with_location
from modules.loans.models import KitItem
from modules.loans.tests.simultaneous import run_simultaneously
from modules.sold import register_sold_provider, sold_pieces

from ..models import Hold, Sale, SalePiece
from .tests import SalesTestCase
from .tests_collections import CollectionsTestCase
from .tests_kits import KitTestCase
from .tests_requests import RequestTestCase


class PiecesMixin:
    def record(self, *numbers, entry=None, **fields):
        return [Piece.objects.create(entry=entry or self.article, serial_number=number, **fields) for number in numbers]

    def sell_pieces(self, *pieces, quantity=1, url=None):
        return self.client.post(
            url or f"/api/sales/entries/{self.article.pk}/sell/",
            {"quantity": quantity, "price": "5", "pieces": [str(piece.pk) for piece in pieces]}, format="json",
        )

    def sold(self, *pieces, **kwargs):
        response = self.sell_pieces(*pieces, **kwargs)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def in_stock(self, entry=None):
        return {piece.serial_number for piece in (entry or self.article).pieces.filter(gone_at=None)}

    def sales(self):
        return self.client.get(f"/api/sales/inventories/{self.inventory.pk}/sales/").json()

    def assertUnchanged(self, quantity=10):
        self.assertEqual((self.quantity(), Sale.objects.count(), SalePiece.objects.count()), (quantity, 0, 0))


class SellPiecesTests(PiecesMixin, SalesTestCase):
    def setUp(self):
        super().setUp()
        self.set_currency()
        self.offer(price="5")
        self.one, self.two = self.record("SN-1", "SN-2")
        self.url = f"/api/sales/entries/{self.article.pk}/sell/"

    def test_other_modules_ask_which_pieces_were_sold(self):
        gone = self.record("SN-0", gone_at=timezone.now())
        self.assertEqual(sold_pieces([self.one.pk]), set())
        sale = self.sold(self.one)
        with self.assertNumQueries(2):
            self.assertEqual(sold_pieces([self.one.pk, self.two.pk, gone[0].pk]), {self.one.pk})
        self.client.post(f"/api/sales/sales/{sale['id']}/undo/")
        self.assertEqual(sold_pieces([self.one.pk]), set())
        self.sold(self.one)
        InstanceSettings.objects.update(enabled_modules=[])
        self.assertEqual(sold_pieces([self.one.pk]), set())

    def test_only_one_module_sells_pieces(self):
        with self.assertRaises(ValueError):
            register_sold_provider("other", lambda ids: ())

    def test_the_pieces_to_choose_from(self):
        self.record("SN-0", gone_at=timezone.now())
        Piece.objects.create(entry=self.article, note="Blue sticker")
        [asked] = self.client.get(self.url).json()
        self.assertEqual((asked["entry"], asked["entry_name"], asked["quantity"]), (
            str(self.article.pk), "Clamp", 1,
        ))
        self.assertEqual(
            [(piece["serial_number"], piece["note"]) for piece in asked["pieces"]],
            [("SN-1", ""), ("SN-2", ""), ("", "Blue sticker")],
        )

    def test_without_pieces_there_is_nothing_to_choose(self):
        self.article.pieces.update(gone_at=timezone.now())
        self.assertEqual(self.client.get(self.url).json(), [])
        self.article.pieces.all().delete()
        self.assertEqual(self.client.get(self.url).json(), [])
        self.assertEqual(self.sell().json()["pieces"], [])
        self.assertEqual(self.quantity(), 9)

    def test_an_article_that_is_not_for_sale_has_nothing_to_choose(self):
        self.client.delete(f"/api/sales/entries/{self.article.pk}/")
        self.assertEqual(self.client.get(self.url).json(), [])

    def test_only_who_can_sell_sees_what_to_choose_from(self):
        self.client.force_authenticate(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.url).status_code, (401, 403))

    def test_the_chosen_piece_is_gone_with_the_sale(self):
        sale = self.sold(self.one)
        self.assertEqual(sale["pieces"], [{"serial_number": "SN-1", "note": ""}])
        self.assertEqual((self.quantity(), self.in_stock()), (9, {"SN-2"}))
        self.assertEqual(self.sales(), [sale])

    def test_some_are_not_recorded(self):
        sale = self.sold(self.one, self.two, quantity=5)
        self.assertEqual([piece["serial_number"] for piece in sale["pieces"]], ["SN-1", "SN-2"])
        self.assertEqual((self.quantity(), self.in_stock()), (5, set()))

    def test_selling_without_a_choice_leaves_the_pieces(self):
        self.assertEqual(self.sell(3).json()["pieces"], [])
        self.assertEqual((self.quantity(), self.in_stock()), (7, {"SN-1", "SN-2"}))

    def test_a_wrong_choice_changes_nothing(self):
        other = InventoryEntry.objects.create(name="Saw", inventory=self.inventory, type="article", quantity=1)
        [elsewhere] = self.record("SN-9", entry=other)
        self.assertError(self.sell_pieces(elsewhere), 400, "piece_not_found")
        self.assertError(self.sell_pieces(Piece(pk=uuid4())), 400, "piece_not_found")
        self.assertError(self.sell_pieces(self.one, self.two), 400, "sales_too_many_pieces_chosen")
        [gone] = self.record("SN-3", gone_at=timezone.now())
        self.assertError(self.sell_pieces(self.one, gone, quantity=2), 400, "piece_already_gone")
        self.assertEqual(self.client.post(self.url, {"quantity": 1, "price": "5", "pieces": ["x"]}, format="json").status_code, 400)
        self.assertUnchanged()
        self.assertEqual(self.in_stock(), {"SN-1", "SN-2"})

    def test_the_same_piece_twice_counts_once(self):
        self.assertEqual(len(self.sold(self.one, self.one)["pieces"]), 1)

    def test_held_pieces(self):
        held = self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 2}, format="json").json()
        url = f"/api/sales/holds/{held['id']}/sell/"
        self.assertEqual(self.client.get(url).json(), self.client.get(self.url).json())
        self.sold(self.two, url=url)
        self.assertEqual((self.quantity(), self.in_stock(), Hold.objects.get().quantity), (9, {"SN-1"}, 1))

    def test_a_correction_also_corrects_the_sale(self):
        sale = self.sold(self.one)
        self.client.patch(f"/api/pieces/{self.one.pk}/", {"serial_number": "SN-1b", "note": "Scratched"}, format="json")
        self.assertEqual(self.sales()[0]["pieces"], [{"serial_number": "SN-1b", "note": "Scratched"}])
        # In another inventory, other people decide.
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.client.force_authenticate(self.stranger)
        response = self.client.patch(f"/api/pieces/{self.one.pk}/", {"serial_number": "Secret"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.client.force_authenticate(self.user)
        self.assertEqual((self.sales()[0]["id"], self.sales()[0]["pieces"][0]["serial_number"]), (sale["id"], "SN-1b"))

    def test_the_sale_keeps_the_number_after_the_piece_and_the_article_are_deleted(self):
        self.sold(self.one, self.two, quantity=2)
        self.client.delete(f"/api/pieces/{self.one.pk}/")
        self.article.delete()
        [sale] = self.sales()
        self.assertIsNone(sale["entry"])
        self.assertEqual([piece["serial_number"] for piece in sale["pieces"]], ["SN-1", "SN-2"])

    def test_the_list_does_not_ask_for_each_sale(self):
        self.sold(self.one)
        with CaptureQueriesContext(connection) as one:
            self.sales()
        self.sold(self.two)
        self.sell()
        with CaptureQueriesContext(connection) as three:
            self.sales()
        self.assertEqual(len(three), len(one))

    def test_a_piece_is_sold_only_once_at_the_same_moment(self):
        results, sales = run_simultaneously(
            lambda: self.sell_pieces(self.one).status_code, lambda: self.sell_pieces(self.one).status_code,
            afterwards=lambda: (Sale.objects.count(), self.quantity(), self.in_stock()),
        )
        self.assertEqual(sorted(results), [201, 400])
        self.assertEqual(sales, (1, 9, {"SN-2"}))


class UndoPiecesTests(PiecesMixin, SalesTestCase):
    def setUp(self):
        super().setUp()
        self.set_currency()
        self.offer(price="5")
        self.one, self.two = self.record("SN-1", "SN-2")

    def move(self, piece, move):
        response = self.client.post(f"/api/pieces/{piece.pk}/{move}/", {"change_stock": True}, format="json")
        self.assertEqual(response.status_code, 200, response.content)

    def undone(self, sale):
        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        return self.quantity(), self.in_stock()

    def test_the_same_pieces_come_back(self):
        sale = self.sold(self.one, self.two, quantity=3)
        self.assertEqual(self.undone(sale), (10, {"SN-1", "SN-2"}))
        self.assertEqual(SalePiece.objects.count(), 0)
        self.assertEqual(self.undo(sale["id"]).status_code, 404)
        self.assertEqual(self.quantity(), 10)

    def test_a_deleted_piece_only_changes_the_quantity(self):
        sale = self.sold(self.one, self.two, quantity=2)
        self.one.delete()
        self.assertEqual(self.undone(sale), (10, {"SN-2"}))

    def test_a_piece_that_is_back_already_only_changes_the_quantity(self):
        sale = self.sold(self.one)
        self.move(self.one, "back")
        self.assertEqual(self.undone(sale), (11, {"SN-1", "SN-2"}))

    def test_a_piece_that_was_sold_again_belongs_to_the_later_sale(self):
        first = self.sold(self.one)
        self.move(self.one, "back")
        second = self.sold(self.one)
        self.assertEqual(self.undone(first), (10, {"SN-2"}))
        self.assertEqual(self.undone(second), (11, {"SN-1", "SN-2"}))

    def test_a_piece_that_is_gone_for_another_reason_stays_gone(self):
        sale = self.sold(self.one)
        self.move(self.one, "back")
        self.move(self.one, "gone")
        self.assertEqual(self.undone(sale), (10, {"SN-2"}))

    def test_an_older_sale_does_not_keep_a_piece_away(self):
        first = self.sold(self.one)
        Sale.objects.filter(pk=first["id"]).update(sold_at=timezone.now() - timedelta(days=30))
        self.move(self.one, "back")
        second = self.sold(self.one)
        self.assertEqual(self.undone(second), (10, {"SN-1", "SN-2"}))

    def test_a_moved_article_gets_nothing_back(self):
        sale = self.sold(self.one)
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.assertEqual(self.undone(sale), (9, {"SN-2"}))

    def test_undoing_twice_at_the_same_moment(self):
        sale = self.sold(self.one)
        results, state = run_simultaneously(
            lambda: self.undo(sale["id"]).status_code, lambda: self.undo(sale["id"]).status_code,
            afterwards=lambda: (self.quantity(), self.in_stock()),
        )
        self.assertEqual(sorted(results), [204, 404])
        self.assertEqual(state, (10, {"SN-1", "SN-2"}))


class KitPiecesTests(PiecesMixin, KitTestCase):
    """A kit has 2 of the clamps, 3 of which are recorded, and a saw, which is recorded too."""

    def setUp(self):
        super().setUp()
        self.offer_kit()
        self.clamps = self.record("C-1", "C-2", "C-3")
        [self.saw_piece] = self.record("S-1", entry=self.saw)

    def asked(self, url):
        return [
            (each["entry_name"], each["quantity"], [piece["serial_number"] for piece in each["pieces"]])
            for each in self.client.get(url).json()
        ]

    def test_each_article_with_pieces_is_asked_for(self):
        self.assertEqual(self.asked(self.kit_url("sell/")), [
            ("Clamp", 2, ["C-1", "C-2", "C-3"]), ("Saw", 1, ["S-1"]),
        ])
        self.saw_piece.delete()
        self.assertEqual([each[0] for each in self.asked(self.kit_url("sell/"))], ["Clamp"])

    def test_the_sale_names_the_pieces_of_each_article(self):
        sale = self.sold(*self.clamps, self.saw_piece, quantity=2, url=self.kit_url("sell/"))
        self.assertEqual(
            [(item["entry_name"], [piece["serial_number"] for piece in item["pieces"]]) for item in sale["items"]],
            [("Clamp", ["C-1", "C-2", "C-3"]), ("Saw", ["S-1"])],
        )
        self.assertEqual((sale["pieces"], self.sales()), ([], [sale]))
        self.assertEqual((self.quantities(), self.in_stock(), self.in_stock(self.saw)), ((6, 1), set(), set()))

        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        self.assertEqual((self.quantities(), self.in_stock(), self.in_stock(self.saw)), ((10, 3), {"C-1", "C-2", "C-3"}, {"S-1"}))

    def test_too_many_of_one_article(self):
        self.assertError(self.sell_pieces(*self.clamps, url=self.kit_url("sell/")), 400, "sales_too_many_pieces_chosen")
        # A piece that is gone already in the last article undoes the others.
        self.saw.pieces.update(gone_at=timezone.now())
        response = self.sell_pieces(self.clamps[0], self.saw_piece, url=self.kit_url("sell/"))
        self.assertError(response, 400, "piece_already_gone")
        self.assertUnchanged()
        self.assertEqual(self.in_stock(), {"C-1", "C-2", "C-3"})

    def test_a_held_kit_asks_for_what_it_had_when_it_was_held(self):
        held = self.hold_kit().json()["id"]
        KitItem.objects.filter(kit=self.kit, entry=self.saw).delete()
        url = f"/api/sales/holds/{held}/sell/"
        self.assertEqual([each[0] for each in self.asked(url)], ["Clamp", "Saw"])
        self.assertEqual([each[0] for each in self.asked(self.kit_url("sell/"))], ["Clamp"])
        self.sold(self.clamps[1], self.saw_piece, url=url)
        self.assertEqual((self.in_stock(), self.in_stock(self.saw)), ({"C-1", "C-3"}, set()))


class RequestedPiecesTests(PiecesMixin, RequestTestCase):
    def test_the_pieces_are_chosen_at_the_handover(self):
        one, _two = self.record("SN-1", "SN-2")
        [saw] = self.record("SN-3", entry=self.saw)
        self.accepted(self.clamp(), self.bench())
        self.assertEqual(self.in_stock(), {"SN-1", "SN-2"})
        for hold, pieces in zip(Hold.objects.order_by("pk"), ([one], [saw]), strict=True):
            self.sold(*pieces, url=f"/api/sales/holds/{hold.pk}/sell/")
        self.assertEqual((self.in_stock(), self.in_stock(self.saw), self.quantities()), ({"SN-2"}, set(), (7, 2)))

    def test_only_those_who_decide_see_what_to_choose_from(self):
        self.configure(members_offer=True)
        self.record("SN-1")
        self.accepted()
        url = f"/api/sales/holds/{Hold.objects.get().pk}/sell/"
        self.assertEqual(len(self.as_user(self.user).get(url).json()), 1)
        self.assertError(self.as_user(self.member).get(url), 403, "sales_deciders_only")


class PublicAnswersTests(PiecesMixin, CollectionsTestCase, RequestTestCase):
    """No answer to a buyer has a serial number, a note of a piece or its id."""

    def setUp(self):
        super().setUp()
        self.pieces = self.record("SECRET-1", "SECRET-2", "SECRET-3", note="Secret note")
        self.pieces += self.record("SECRET-4", entry=self.saw, note="Secret note")
        self.article.image.save("photo.jpg", photo_with_location())
        self.photo = EntryPhoto.objects.create(entry=self.article, image=photo_with_location(), is_public=True)
        self.seen_names = set()

    def visit(self, method, url, data=None, status=200):
        response = getattr(self.visitor, method)(url, data, format="json")
        self.assertEqual(response.status_code, status, response.content[:200])
        self.seen_names.add(get_resolver().resolve(url).url_name)
        answer = response.getvalue().decode(errors="replace") + str(response.headers)
        for piece in self.pieces:
            for secret in (piece.serial_number, "Secret note", str(piece.pk)):
                self.assertNotIn(secret.lower(), answer.lower())
        return response

    def visit_pages(self):
        page = f"/api/sales/public/{self.token}/"
        offers = self.visit("get", page).json()["offers"]
        for offer in offers:
            self.visit("get", f"{page}offers/{offer['id']}/image/")
            self.visit("get", f"{page}offers/{offer['id']}/photos/{self.photo.pk}/")
            self.visit("post", f"{page}views/", {"offer": offer["id"]}, status=204)
        self.visit("get", f"/api/collections/public/{self.hardware.public_token}/")

    def test_every_public_answer(self):
        self.configure(count_views=True)
        self.token = self.inventory.sales_settings.public_token
        self.hardware.show_offers = True
        self.hardware.save()
        ask = f"/api/sales/public/{self.token}/requests/"
        contact = {"name": "Robin", "email": "robin@example.org", "message": "Hello"}
        self.visit_pages()
        self.visit("post", ask, {"items": [self.clamp(99)], **contact}, status=409)
        tokens = [
            self.visit("post", ask, {"items": items, **contact}, status=201).json()["token"]
            for items in ([self.clamp(2), self.bench()], [self.clamp()])
        ]
        first, second = (f"/api/sales/public-requests/{token}/" for token in tokens)
        self.visit("get", first)

        found = self.requests().json()
        self.as_user(self.user).post(f"/api/sales/requests/{found[0]['uuid']}/accept/", {"answer": "Yes"}, format="json")
        self.assertEqual(self.visit("get", first).json()["state"], "held")
        self.visit_pages()

        clamps, bench = Hold.objects.order_by("pk")
        self.sold(self.pieces[0], url=f"/api/sales/holds/{clamps.pk}/sell/")
        self.assertEqual(self.visit("get", first).json()["state"], "held")
        self.sold(self.pieces[1], url=f"/api/sales/holds/{clamps.pk}/sell/")
        self.sold(self.pieces[2], self.pieces[3], url=f"/api/sales/holds/{bench.pk}/sell/")
        self.assertEqual(SalePiece.objects.count(), 4)
        self.assertEqual(self.visit("get", first).json()["state"], "sold")
        self.visit_pages()

        self.undo(Sale.objects.first().pk)
        self.visit("get", first)
        self.visit("get", second)
        self.visit("delete", second, status=204)
        self.visit_pages()

        # What the deciders are told in passing, too.
        for notification in Notification.objects.all():
            self.assertNotIn("SECRET", str(vars(notification)))
        # A new public address has to be added above.
        public = {name for name in get_resolver("modules.sales.urls").reverse_dict if isinstance(name, str) and "public-" in name}
        self.assertIn("sales-public-request", public)
        self.assertEqual(public - self.seen_names, set())
