from unittest.mock import patch

from django.db import transaction
from django.utils import timezone

from account_auth.models import InstanceSettings
from modules import lending
from modules.lending import BookingLine, BookingState
from openinvento.api_errors import ApiException

from ..models import Reservation
from .simultaneous import run_simultaneously
from .tests_reservations import ReservationTestCase


class LendingTests(ReservationTestCase):
    def book(self, entry, start, end, quantity=1, **extra):
        return lending.book(entry, self.user, self.day(start), self.day(end), quantity, **extra)

    def free(self, entry, start, end):
        return lending.free_pieces(entry, self.day(start), self.day(end))

    def state(self, reference):
        return lending.booking_states([reference])[reference]

    def disable_loans(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()

    def test_booking_creates_a_reservation_of_the_user(self):
        reference = self.book(self.chairs, 2, 4, quantity=3, notes="For the party")

        reservation = Reservation.objects.get()
        self.assertEqual(reference, str(reservation.pk))
        self.assertEqual(reservation.entry, self.chairs)
        self.assertEqual(reservation.reserved_by, self.user)
        self.assertEqual((reservation.starts_on, reservation.ends_on), (self.day(2), self.day(4)))
        self.assertEqual((reservation.quantity, reservation.notes), (3, "For the party"))

    def test_free_pieces_count_loans_and_reservations(self):
        self.lend(self.chairs, due=3, quantity=2)
        self.make(self.chairs, 3, 5, quantity=4)

        self.assertEqual(self.free(self.chairs, 0, 2), 8)
        self.assertEqual(self.free(self.chairs, 2, 6), 4)
        self.assertEqual(self.free(self.chairs, 6, 7), 10)

    def test_busy_periods_are_the_days_without_a_free_piece(self):
        def busy(entry, start, end):
            return [((first - self.today).days, (last - self.today).days)
                    for first, last in lending.busy_periods(entry, self.day(start), self.day(end))]

        self.assertEqual(busy(self.chairs, 0, 30), [])
        self.make(self.chairs, 2, 6, quantity=6)
        self.make(self.chairs, 5, 8, quantity=4)
        self.make(self.chairs, 7, 9, quantity=6)
        self.make(self.chairs, 12, 13, quantity=10)
        # 6 and 4 pieces on days 5 and 6, then 4 and 6 on days 7 and 8: one period.
        self.assertEqual(busy(self.chairs, 0, 30), [(5, 8), (12, 13)])
        self.assertEqual(busy(self.chairs, 6, 12), [(6, 8), (12, 12)])
        self.lend(self.projector)
        self.assertEqual(busy(self.projector, 3, 30), [(3, 30)])
        self.lend(self.box, due=4)
        self.assertEqual(busy(self.box, 0, 30), [(0, 4)])

    def test_too_many_pieces_are_refused(self):
        self.make(self.chairs, 3, 5, quantity=8)

        with self.assertRaises(ApiException) as caught:
            self.book(self.chairs, 5, 6, quantity=3)

        self.assertEqual(caught.exception.get_codes(), "entry_not_available")
        self.assertEqual(caught.exception.params, {"available": 2})
        self.assertEqual(Reservation.objects.count(), 1)

    def test_a_deleted_entry_is_refused(self):
        entry = self.projector
        type(entry).objects.filter(pk=entry.pk).delete()

        with self.assertRaises(ApiException):
            self.book(entry, 1, 2)

    def test_a_period_that_has_begun_is_booked_from_today(self):
        self.book(self.projector, -3, 2)

        self.assertEqual(Reservation.objects.get().starts_on, self.today)

    def test_a_transaction_around_it_undoes_the_booking(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.book(self.projector, 1, 2)
            raise RuntimeError

        self.assertFalse(Reservation.objects.exists())

    def line(self, entry, start, end, quantity=1):
        return BookingLine(entry, self.day(start), self.day(end), quantity)

    def test_several_lines_are_booked_each_for_its_period(self):
        references = lending.book_several(
            self.user, [self.line(self.chairs, 2, 4, 6), self.line(self.chairs, 5, 6, 6), self.line(self.box, -3, 1)], notes="Party",
        )

        self.assertEqual(references, [str(item.pk) for item in Reservation.objects.order_by("pk")])
        self.assertEqual(
            list(Reservation.objects.order_by("pk").values_list("entry", "starts_on", "ends_on", "quantity", "notes", "reserved_by")),
            [
                (self.chairs.pk, self.day(2), self.day(4), 6, "Party", self.user.pk),
                (self.chairs.pk, self.day(5), self.day(6), 6, "Party", self.user.pk),
                (self.box.pk, self.today, self.day(1), 1, "Party", self.user.pk),
            ],
        )

    def test_several_lines_name_what_is_missing_and_book_nothing(self):
        # On day 4, the first two need 12 of 10 chairs.
        lines = [self.line(self.chairs, 2, 4, 6), self.line(self.chairs, 4, 6, 6), self.line(self.projector, 2, 4)]
        self.assertEqual(lending.unavailable_lines(lines), [(1, 4)])
        type(self.projector).objects.filter(pk=self.projector.pk).delete()

        with self.assertRaises(ApiException) as caught:
            lending.book_several(self.user, lines)

        self.assertEqual(caught.exception.get_codes(), "entries_not_available")
        self.assertEqual(
            [(item["index"], item["name"], item["available"]) for item in caught.exception.params["items"]],
            [(1, "Chair", 4), (2, "Projector", 0)],
        )
        self.assertFalse(Reservation.objects.exists())

    def test_two_bookings_at_once_do_not_share_a_piece(self):
        lines = [[self.line(self.box, 1, 2), self.line(self.projector, 1, 2)], [self.line(self.projector, 2, 3), self.line(self.chairs, 2, 3)]]

        results, count = run_simultaneously(
            *[lambda own=own: lending.book_several(self.user, own) for own in lines], afterwards=Reservation.objects.count,
        )

        self.assertEqual(sorted(type(result).__name__ for result in results), ["ApiException", "list"])
        self.assertEqual(count, 2)

    def test_states_follow_the_reservation(self):
        reference = self.book(self.projector, 0, 2)
        self.assertEqual(self.state(reference), BookingState.RESERVED)

        response = self.client.post(f"/api/loans/reservations/{reference}/lend/")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.state(reference), BookingState.LENT)

        self.client.post(f"/api/loans/{response.data['id']}/return/")
        self.assertEqual(self.state(reference), BookingState.RETURNED)

    def test_cancelled_expired_and_deleted_bookings(self):
        cancelled = self.make(self.projector, 1, 2, cancelled_at=timezone.now())
        yesterday = self.make(self.projector, -3, -1)
        expired = self.make(self.projector, -4, -2)

        self.assertEqual(lending.booking_states([str(cancelled.pk), str(yesterday.pk), str(expired.pk), "0"]), {
            str(cancelled.pk): BookingState.CANCELLED,
            # May still be today for the user.
            str(yesterday.pk): BookingState.RESERVED,
            str(expired.pk): BookingState.EXPIRED,
            "0": BookingState.GONE,
        })

    def test_states_of_many_bookings_take_two_queries(self):
        references = [self.book(self.chairs, 1, 2) for _ in range(5)]

        with self.assertNumQueries(2):  # Instance settings and reservations.
            lending.booking_states(references)
        with self.assertNumQueries(0):
            self.assertEqual(lending.booking_states([]), {})

    def test_nothing_works_while_loans_is_disabled(self):
        reference = self.book(self.projector, 1, 2)
        self.assertTrue(lending.can_book())
        self.disable_loans()

        self.assertFalse(lending.can_book())
        self.assertEqual(lending.booking_states([reference]), {})
        with self.assertRaises(lending.LendingDisabled):
            self.free(self.projector, 1, 2)
        with self.assertRaises(lending.LendingDisabled):
            self.book(self.projector, 5, 6)

    def test_only_one_module_can_lend(self):
        with self.assertRaisesMessage(ValueError, "Module 'other' can't lend, module 'loans' already does."):
            lending.register_lending_provider("other", object())

    def test_without_a_provider(self):
        with patch.object(lending, "_registered", None):
            self.assertFalse(lending.can_book())
            self.assertEqual(lending.booking_states(["1"]), {})
