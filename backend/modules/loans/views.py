from datetime import UTC, datetime, time, timedelta
from typing import ClassVar

from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth import roles
from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import (
    READ_ADMIN,
    READ_BORROW,
    READ_EDIT,
    InventoryAccessMixin,
)
from inventory.bulk import refusal
from inventory.bulk_views import BulkView
from inventory.days import UNKNOWN_DAY_TOLERANCE, today, today_of, tolerance
from inventory.models import InventoryEntry
from inventory.params import validate_inventory_uuid_param
from inventory.permissions import IsInventoryMember
from openinvento.api_errors import ApiError, api_error

from .access import LoanAccess
from .availability import (
    Line,
    available,
    due_day,
    loan_period,
    locked_entries,
    require_all_available,
    require_available,
    require_unreserved,
    same_days,
    unavailable_groups,
    usages,
)
from .calendar import calendar_items, in_order, render_ical
from .checklists import check_answers, checklist_items, open_problems, store_answers
from .locks import locked_ids, require_lendable, set_lendable
from .member_requests import (
    RequestedEntrySerializer,
    requested_entries,
    requested_items,
)
from .models import (
    LENDABLE_TYPES,
    CalendarFeed,
    Checklist,
    ChecklistKind,
    Kit,
    KitLoan,
    Loan,
    LoanCheck,
    LoanPhoto,
    LoanSettings,
    Reservation,
)
from .notices import CANCELLED, HANDED_OUT, RETURNED, tell_owners
from .photos import clean_photo
from .serializers import (
    AnswersSerializer,
    ApplicableParamsSerializer,
    CalendarItemSerializer,
    CalendarRangeSerializer,
    ChecklistItemSerializer,
    ChecklistSerializer,
    EntryAnswersSerializer,
    EntryLoanSerializer,
    EntryNotesSerializer,
    KitSerializer,
    LendableSerializer,
    LendKitSerializer,
    LendSeveralSerializer,
    LoanAnswersSerializer,
    LoanNotesSerializer,
    LoanPhotoSerializer,
    LoanSerializer,
    LoanSettingsSerializer,
    OnlyFreeSerializer,
    ProblemSerializer,
    ReservationSerializer,
    ReserveSeveralSerializer,
    ReturnNoteSerializer,
    ReturnSeveralSerializer,
    SeveralReservationsSerializer,
)


def entry_ids(items, kits):
    """The entries of a step with several items and kits, to lock them."""
    return [item["entry"].pk for item in items] + [item.entry_id for kit in kits for item in kit.current_items()]


def kit_lines(kit, entries, period):
    """The items of a kit as lines. The entries are the locked ones, period gives the days of each."""
    items = kit.current_items()
    if not items:
        raise api_error(ApiError.KIT_EMPTY)
    for item in items:
        # Deleted a moment ago.
        if item.entry_id not in entries:
            raise api_error(ApiError.KIT_ITEM_NOT_AVAILABLE, params={"item": item.entry.name, "available": 0})
    return [Line(entries[item.entry_id], *period(entries[item.entry_id]), item.quantity) for item in items]


def all_lines(items, kits, entries, period):
    """The lines of a step with several items and kits, and the kits as pairs with theirs.

    Refused if one isn't lendable or isn't free.
    """
    lines = [Line(entries[item["entry"].pk], *period(entries[item["entry"].pk]), item["quantity"]) for item in items]
    kits = [(kit, kit_lines(kit, entries, period)) for kit in kits]
    require_lendable(line.entry for group in (lines, *(its_lines for _, its_lines in kits)) for line in group)
    require_all_available(lines, kits)
    return lines, kits


def create_loans(lines, kits, **common):
    """Lend out checked lines. The loans of a kit are tied together."""
    common.setdefault("lent_at", timezone.now())
    loans = [Loan.objects.create(entry=line.entry, quantity=line.quantity, **common) for line in lines]
    for kit, its_lines in kits:
        loans += create_loans(its_lines, (), kit_loan=KitLoan.objects.create(kit=kit, name=kit.name), **common)
    return loans


def create_reservations(lines, kits, **common):
    """The same for reservations."""
    reservations = [Reservation.objects.create(entry=line.entry, quantity=line.quantity, **common) for line in lines]
    for kit, its_lines in kits:
        kit_loan = KitLoan.objects.create(kit=kit, name=kit.name)
        reservations += create_reservations(its_lines, (), kit_loan=kit_loan, **common)
    return reservations


def mark_returned(loans, notes, key):
    """``notes`` are sorted by the attribute ``key`` of a loan."""
    Loan.objects.filter(pk__in=[loan.pk for loan in loans]).update(returned_at=timezone.now())
    for loan in loans:
        if notes.get(getattr(loan, key)):
            Loan.objects.filter(pk=loan.pk).update(return_note=notes[getattr(loan, key)])


class LoanAccessMixin(InventoryAccessMixin):
    """Finds loans, and decides who may change those of others."""

    @cached_property
    def access(self):
        return LoanAccess(self.request.user)

    def member_loans(self):
        """The loans of all members in the inventories of the user."""
        return Loan.objects.filter(
            entry__inventory__in=self.get_accessible_inventories(),
        ).select_related("entry__inventory", "lent_by", "kit_loan")

    def own_loans(self):
        return self.member_loans().filter(lent_by=self.request.user).prefetch_related("checks", "photos")

    def may_change(self, entry, user_id):
        """Whether the user may give back a loan or cancel a reservation. Those of others need edit."""
        if not self.access.is_own(user_id):
            self.require_role(entry, "edit")
        return self.access.can_change(entry, user_id)

    def loans_to_return(self, ids):
        """These loans, if the user may give back every single one. Otherwise none of them."""
        loans = self.member_loans().filter(pk__in=ids).prefetch_related("checks", "photos")
        if len(loans) != len(ids):
            raise Http404
        # Asking once for each person and inventory is enough.
        for loan in {(loan.entry.inventory_id, loan.lent_by_id): loan for loan in loans}.values():
            if not self.may_change(loan.entry, loan.lent_by_id):
                raise Http404
        return loans

    def loans_of_kit(self, kit_loan_id):
        """The loans of a lent kit that the user may give back. Refused if there is none."""
        loans = self.member_loans().filter(kit_loan=kit_loan_id).prefetch_related("checks", "photos")
        found = [loan.pk for loan in loans if self.access.can_change(loan.entry, loan.lent_by_id)]
        if not found:
            for loan in loans:
                self.require_role(loan.entry, "edit")
            raise Http404
        return loans.filter(pk__in=found)

    def loans_data(self, loans):
        """Loans in an answer. Of those of others, it leaves out what only the person sees."""
        hidden = {"notes": "", "checks": [], "return_note": "", "photos": []}
        rows = LoanSerializer(loans, many=True, context={"request": self.request}).data
        return [
            row if self.access.is_own(loan.lent_by_id) else {**row, **hidden}
            for loan, row in zip(loans, rows, strict=True)
        ]


class LoanViewSet(StandardOrAPIKeyAuthMixin, LoanAccessMixin, viewsets.ModelViewSet):
    api_key_scope = READ_WRITE
    # Whoever got a lower role can still give back what they have.
    required_action: ClassVar[dict[str, str]] = {
        **READ_BORROW, "destroy": "edit", "return_loan": "read", "return_several": "read", "photos": "read",
    }
    serializer_class = LoanSerializer
    permission_classes = (IsAuthenticated, IsInventoryMember)
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        return self.own_loans()

    def perform_create(self, serializer):
        entry = serializer.validated_data["entry"]
        answers = AnswersSerializer.read(self.request, entry=entry.pk)
        only_free = OnlyFreeSerializer.read(self.request)
        with locked_entries([entry.pk]) as entries:
            entry = entries[entry.pk]
            require_lendable([entry])
            # Before the others, because it can say from when on something is reserved.
            self.require_unreserved(serializer.validated_data, entry)
            if only_free:
                due = due_day(Loan(due_at=serializer.validated_data.get("due_at")))
                require_available(entry, *loan_period(due)(entry), serializer.validated_data.get("quantity", 1))
            checked = check_answers(entries, ChecklistKind.LEND, answers)
            loan = serializer.save(lent_by=self.request.user)
            store_answers([loan], ChecklistKind.LEND, checked, self.request.user)

    def perform_update(self, serializer):
        loan = serializer.instance
        entry = serializer.validated_data.get("entry", loan.entry)
        with locked_entries([entry.pk]) as entries:
            # Notes can always be changed, also when a reservation came in after an overdue loan.
            data = serializer.validated_data
            grows = loan.returned_at is None and data.get("quantity", loan.quantity) > loan.quantity
            if entry.pk != loan.entry_id or grows:
                require_lendable([entries[entry.pk]])
            if entry.pk != loan.entry_id:
                self.require_no_checklist(loan, entries[entry.pk])
            takes_other_pieces = any(
                name in data and data[name] != getattr(loan, name) for name in ("entry", "quantity", "due_at")
            )
            if data.get("quantity", loan.quantity) != loan.quantity:
                self.require_no_problem(loan)
            if loan.returned_at is None and takes_other_pieces:
                self.require_unreserved(data, entries[entry.pk], loan)
            serializer.save()

    def perform_destroy(self, instance):
        # Without the lock, a return could store a problem after the check, and it would be deleted as well.
        with locked_entries([instance.entry_id]):
            self.require_no_problem(instance)
            super().perform_destroy(instance)

    @staticmethod
    def require_no_problem(loan):
        """An open problem may hold the pieces of the loan, and it would disappear with it."""
        if loan.checks.open_problems().exists():
            raise api_error(ApiError.LOAN_HAS_PROBLEM)

    @staticmethod
    def require_no_checklist(loan, entry):
        """Answers, note and photos belong to the entry, and another entry must not go around its checklist."""
        if loan.checks.exists() or loan.return_note or loan.photos.exists() or checklist_items([entry], ChecklistKind.LEND)[entry.pk]:
            raise api_error(ApiError.LOAN_ENTRY_FIXED)

    @staticmethod
    def require_unreserved(data, entry, loan=None):
        planned = Loan(
            quantity=data.get("quantity", loan.quantity if loan else 1),
            due_at=data.get("due_at", loan.due_at if loan else None),
        )
        require_unreserved(entry, due_day(planned), planned.quantity, without_loan=loan.pk if loan else None)

    @action(detail=True, methods=("post",), url_path="return")
    def return_loan(self, request, pk=None):
        """Give back a loan, also one of somebody else if LoanAccess.can_change() allows it. They are told then."""
        loan = self.get_changeable(pk)
        answers = AnswersSerializer.read(request, entry=loan.entry_id)
        note = ReturnNoteSerializer.read(request)
        with locked_entries([loan.entry_id]):
            loan.refresh_from_db(fields=("returned_at",))
            if loan.returned_at is None:
                checked = check_answers({loan.entry_id: loan.entry}, ChecklistKind.RETURN, answers)
                loan.returned_at = timezone.now()
                loan.return_note = note
                loan.save(update_fields=("returned_at", "return_note"))
                store_answers([loan], ChecklistKind.RETURN, checked, request.user)
                tell_owners(RETURNED, [loan], self.access)
        return Response(self.loans_data([loan])[0])

    def get_changeable(self, pk):
        """A loan of the user, or one of somebody else that they may give back."""
        loan = get_object_or_404(self.member_loans(), pk=pk)
        if not self.may_change(loan.entry, loan.lent_by_id):
            raise Http404
        return loan

    @action(detail=True, methods=("post",))
    def photos(self, request, pk=None):
        """Add a photo of how it came back. Whoever may return a loan may also add photos to it afterwards."""
        loan = self.get_changeable(pk)
        # Before the lock, since it takes a moment.
        image = clean_photo(request.FILES.get("image"))
        with locked_entries([loan.entry_id]):
            if not Loan.objects.filter(pk=loan.pk, returned_at__isnull=False).exists():
                raise api_error(ApiError.LOAN_NOT_RETURNED)
            if loan.photos.count() >= LoanPhoto.MAX_PER_LOAN:
                raise api_error(ApiError.LOAN_TOO_MANY_PHOTOS, params={"max": LoanPhoto.MAX_PER_LOAN})
            photo = LoanPhoto.objects.create(loan=loan, image=image)
        return Response(LoanPhotoSerializer(photo).data, status=201)

    @action(detail=False, methods=("post",))
    def lend(self, request):
        """Lend out several entries and kits from today on, or none of them if one isn't free.

        Unlike a single loan, this also refuses entries that are only taken by other loans.
        """
        serializer = LendSeveralSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        common = serializer.validated_data
        items, kits = common.pop("items"), common.pop("kits")
        due = due_day(Loan(**common))
        answers = EntryAnswersSerializer.read(request)
        with locked_entries(entry_ids(items, kits)) as entries:
            lines, kits = all_lines(items, kits, entries, loan_period(due))
            checked = check_answers(entries, ChecklistKind.LEND, answers)
            loans = create_loans(lines, kits, lent_by=request.user, **common)
            store_answers(loans, ChecklistKind.LEND, checked, request.user)
        return Response(self.get_serializer(loans, many=True).data, status=201)

    @action(detail=False, methods=("post",), url_path="return")
    def return_several(self, request):
        """Mark several loans as returned, or none of them if one isn't found. Those that are back already stay as they are."""
        serializer = ReturnSeveralSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = set(serializer.validated_data["loans"])
        # Answers belong to a loan here: the same article can come back from two of them.
        answers = LoanAnswersSerializer.read(request)
        notes = LoanNotesSerializer.read(request, ids)
        loans = self.loans_to_return(ids)
        with locked_entries([loan.entry_id for loan in loans]):
            returning = {loan.pk: loan for loan in loans.filter(returned_at__isnull=True)}
            back = ids - returning.keys()
            checked = check_answers(
                {pk: loan.entry for pk, loan in returning.items()}, ChecklistKind.RETURN,
                [answer for answer in answers if answer["loan"] not in back], key="loan",
            )
            mark_returned(returning.values(), notes, "pk")
            store_answers(returning.values(), ChecklistKind.RETURN, checked, request.user, key="pk")
            tell_owners(RETURNED, returning.values(), self.access)
        return Response(self.loans_data(loans.all()))


class ReservationViewSet(
    StandardOrAPIKeyAuthMixin, LoanAccessMixin, mixins.CreateModelMixin, mixins.ListModelMixin, viewsets.GenericViewSet,
):
    """The open reservations in the inventories of the user, from the running ones on.

    Every member sees them, since they decide what is still free. ReservationSerializer limits what is
    shown of the reservations of others, and only LoanAccess allows to cancel or lend.
    """

    api_key_scope = READ_WRITE
    required_action: ClassVar[dict[str, str]] = {
        **READ_BORROW, "cancel": "read", "cancel_several": "read",
        # Those from a request need no right to lend, see LoanAccess.can_lend().
        "lend": "read", "lend_several": "read",
    }
    serializer_class = ReservationSerializer
    permission_classes = (IsAuthenticated,)
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        reservations = Reservation.objects.open().filter(
            entry__inventory__in=self.get_accessible_inventories(),
            ends_on__gte=today_of("entry__inventory", UNKNOWN_DAY_TOLERANCE),
        )
        inventory = validate_inventory_uuid_param(self.request.query_params.get("inventory"))
        if inventory:
            reservations = reservations.filter(entry__inventory=inventory)
        return reservations.select_related("entry__inventory", "reserved_by", "kit_loan")

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "access": self.access}

    def perform_create(self, serializer):
        data = serializer.validated_data
        with locked_entries([data["entry"].pk]) as entries:
            require_lendable([entries[data["entry"].pk]])
            require_available(
                entries[data["entry"].pk], data["starts_on"], data["ends_on"], data.get("quantity", 1),
            )
            serializer.save(reserved_by=self.request.user)

    @action(detail=False, methods=("post",))
    def reserve(self, request):
        """Reserve several entries and kits for the same days, or none of them if one isn't free."""
        serializer = ReserveSeveralSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        common = serializer.validated_data
        items, kits = common.pop("items"), common.pop("kits")
        with locked_entries(entry_ids(items, kits)) as entries:
            lines, kits = all_lines(items, kits, entries, same_days(common["starts_on"], common["ends_on"]))
            reservations = create_reservations(lines, kits, reserved_by=request.user, **common)
        return Response(self.get_serializer(reservations, many=True).data, status=201)

    def get_reservation(self, pk):
        """The reservation, read again under the lock."""
        return get_object_or_404(
            Reservation.objects.select_related("entry__inventory", "reserved_by", "kit_loan"),
            pk=pk, entry__inventory__in=self.get_accessible_inventories(),
        )

    def get_changeable(self, pk):
        """The reservation, to cancel it. Closed ones get their own error, foreign ones a 403."""
        reservation = self.get_reservation(pk)
        if not self.may_change(reservation.entry, reservation.reserved_by_id):
            self.permission_denied(self.request)
        return self.require_open(reservation)

    @staticmethod
    def require_open(reservation):
        inventory = reservation.entry.inventory
        if reservation.cancelled_at or reservation.loan_id or reservation.ends_on < today(inventory) - tolerance(inventory):
            raise api_error(ApiError.RESERVATION_CLOSED)
        return reservation

    def lock_of(self, *pks):
        return locked_entries(Reservation.objects.filter(
            pk__in=pks, entry__inventory__in=self.get_accessible_inventories(),
        ).values_list("entry_id", flat=True))

    def get_lendable(self, pk):
        """The reservation, to lend it. For somebody else who is still a member, only if they had to ask for it."""
        reservation = self.get_reservation(pk)
        if not self.access.can_lend(reservation):
            self.require_role(reservation, "borrow" if self.access.is_own(reservation.reserved_by_id) else "edit")
            self.permission_denied(self.request)
        self.require_open(reservation)
        inventory = reservation.entry.inventory
        if reservation.starts_on > today(inventory) + tolerance(inventory):
            raise api_error(ApiError.RESERVATION_NOT_DUE)
        return reservation

    def lend_reservation(self, reservation, lent_at):
        """The loan that a reservation becomes. It is due on the last reserved day.

        Handing out what a member asked for makes it their loan, so they are reminded and can give it back.
        """
        reservation.loan = Loan.objects.create(
            entry=reservation.entry,
            lent_by=self.access.borrower(reservation),
            quantity=reservation.quantity,
            lent_at=lent_at,
            kit_loan_id=reservation.kit_loan_id,
            due_at=datetime.combine(reservation.ends_on, time.min, tzinfo=UTC),
            notes=reservation.notes if reservation.reserved_by_id == self.request.user.pk else "",
        )
        reservation.save(update_fields=("loan",))
        return reservation.loan

    @action(detail=True, methods=("post",))
    def cancel(self, request, pk=None):
        with self.lock_of(pk):
            reservation = self.get_changeable(pk)
            reservation.cancelled_at = timezone.now()
            reservation.save(update_fields=("cancelled_at",))
            tell_owners(CANCELLED, [reservation], self.access)
        return Response(status=204)

    @action(detail=True, methods=("post",))
    def lend(self, request, pk=None):
        """Turn a due reservation into a loan."""
        with self.lock_of(pk):
            reservation = self.get_lendable(pk)
            require_lendable([reservation.entry])
            # The entry may still be out on an overdue loan, or have fewer pieces than when it was reserved.
            require_available(
                reservation.entry,
                *loan_period(reservation.ends_on)(reservation.entry),
                reservation.quantity,
                without_reservations=[reservation.pk],
            )
            answers = AnswersSerializer.read(request, entry=reservation.entry_id)
            checked = check_answers({reservation.entry_id: reservation.entry}, ChecklistKind.LEND, answers)
            loan = self.lend_reservation(reservation, timezone.now())
            store_answers([loan], ChecklistKind.LEND, checked, request.user)
            tell_owners(HANDED_OUT, [loan], self.access)
        return Response(self.loans_data([loan])[0], status=201)

    def get_ids(self, request):
        serializer = SeveralReservationsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data["reservations"]

    @action(detail=False, methods=("post",), url_path="cancel")
    def cancel_several(self, request):
        """Cancel several reservations, or none of them if one can't be cancelled."""
        ids = self.get_ids(request)
        with self.lock_of(*ids):
            reservations = [self.get_changeable(pk) for pk in ids]
            Reservation.objects.filter(pk__in=ids).update(cancelled_at=timezone.now())
            tell_owners(CANCELLED, reservations, self.access)
        return Response(status=204)

    @action(detail=False, methods=("post",), url_path="lend")
    def lend_several(self, request):
        """Turn several due reservations into loans, or none of them if the pieces for one are missing."""
        ids = self.get_ids(request)
        answers = EntryAnswersSerializer.read(request)
        with self.lock_of(*ids):
            reservations = [self.get_lendable(pk) for pk in ids]
            require_lendable(item.entry for item in reservations)
            require_all_available(
                [Line(item.entry, *loan_period(item.ends_on)(item.entry), item.quantity) for item in reservations],
                without_reservations=ids,
            )
            checked = check_answers({item.entry_id: item.entry for item in reservations}, ChecklistKind.LEND, answers)
            lent_at = timezone.now()
            loans = [self.lend_reservation(item, lent_at) for item in reservations]
            store_answers(loans, ChecklistKind.LEND, checked, request.user)
            tell_owners(HANDED_OUT, loans, self.access)
        return Response(self.loans_data(loans), status=201)


class EntryLoansView(StandardOrAPIKeyAuthMixin, LoanAccessMixin, APIView):
    """What is out and reserved of one entry, and how much of it is free today, for all members of its inventory.

    Unlike the list of loans this also shows those of others, since they decide what can be done with the entry.
    PATCH {"lendable": false} stops all further lending of it.
    """

    api_key_scope = READ_WRITE
    required_action = READ_EDIT
    permission_classes = (IsAuthenticated,)

    def get_entry(self, entry_uuid):
        return get_object_or_404(
            InventoryEntry.objects.select_related("inventory"),
            pk=entry_uuid, inventory__in=self.get_accessible_inventories(), type__in=LENDABLE_TYPES,
        )

    def patch(self, request, entry_uuid):
        # Asks for the role before the lock, which writes.
        entry = self.require_role(self.get_entry(entry_uuid))
        serializer = LendableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lendable = serializer.validated_data["lendable"]
        with locked_entries([entry.pk]):
            set_lendable([entry.pk], lendable)
        return Response({"lendable": lendable})

    def get(self, request, entry_uuid):
        entry = self.get_entry(entry_uuid)
        loans = Loan.objects.filter(entry=entry, returned_at__isnull=True)
        now = today(entry.inventory)
        reservations = Reservation.objects.open().filter(entry=entry, ends_on__gte=now - tolerance(entry.inventory))
        context = {"request": request, "access": self.access}
        return Response({
            "free": available(entry, now, now, usages(entry)),
            "loans": EntryLoanSerializer(
                loans.select_related("entry__inventory", "lent_by", "kit_loan"), many=True, context=context,
            ).data,
            "reservations": ReservationSerializer(
                reservations.select_related("entry__inventory", "reserved_by", "kit_loan"), many=True, context=context,
            ).data,
            "lendable": not locked_ids([entry.pk]),
            "can_change_lendable": roles.may(request.user, entry.inventory, "edit"),
            "can_ask": self.access.members_can_ask(entry.inventory),
            # They take no pieces, so only the member who asks and those who decide learn of them.
            "requests": RequestedEntrySerializer([
                found for found in requested_entries(request.user, entry.inventory) if found.entry == entry
            ], many=True, context=context).data,
        })


class BulkLendableView(BulkView):
    """Make many articles and boxes lendable or not: {"entries": [<uuid>, ...], "lendable": false}.

    All of them or none, as inventory/bulk_views.py describes.
    """
    serializer_class = LendableSerializer

    def change(self, entries, lendable):
        if others := [entry for entry in entries.values() if entry.type not in LENDABLE_TYPES]:
            raise refusal(ApiError.LOAN_ENTRY_TYPE, others)
        changed = set_lendable(list(entries), lendable)
        return {"changed": changed, "unchanged": len(entries) - changed}


class LoanSettingsView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """The loan settings of one inventory. Every member can read them, Admins change them."""

    api_key_scope = READ_WRITE
    required_action = READ_ADMIN
    permission_classes = (IsAuthenticated,)

    def get_settings(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        return LoanSettings.objects.filter(inventory=inventory).first() or LoanSettings(inventory=inventory)

    def get(self, request, inventory_uuid):
        return Response(LoanSettingsSerializer(self.get_settings(request, inventory_uuid)).data)

    def patch(self, request, inventory_uuid):
        settings = self.get_settings(request, inventory_uuid)
        serializer = LoanSettingsSerializer(settings, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        # Only what the request names, so that two Admins don't undo each other's change.
        settings, _ = LoanSettings.objects.update_or_create(
            inventory=settings.inventory, defaults=serializer.validated_data,
        )
        return Response(LoanSettingsSerializer(settings).data)


class KitViewSet(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, viewsets.ModelViewSet):
    """The kits in the inventories of the user. Changing them needs the same role as the entries themselves."""

    api_key_scope = READ_WRITE
    required_action: ClassVar[dict[str, str]] = {**READ_EDIT, "lend": "borrow"}
    serializer_class = KitSerializer
    permission_classes = (IsAuthenticated, IsInventoryMember)
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        kits = Kit.objects.filter(inventory__in=self.get_accessible_inventories())
        inventory = validate_inventory_uuid_param(self.request.query_params.get("inventory"))
        if inventory:
            kits = kits.filter(inventory=inventory)
        return kits.select_related("inventory").prefetch_related("items__entry")

    @action(detail=True, methods=("post",))
    def lend(self, request, pk=None):
        """Lend out all items from today on, or none of them if one isn't free."""
        kit = self.get_object()
        answers = EntryAnswersSerializer.read(request)
        serializer = LendKitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        planned = Loan(**serializer.validated_data)
        due = due_day(planned)
        with locked_entries(entry_ids([], [kit])) as entries:
            lines = kit_lines(kit, entries, loan_period(due))
            require_lendable(line.entry for line in lines)
            for _, missing in unavailable_groups([lines]):
                index, free = missing[0]
                raise api_error(
                    ApiError.KIT_ITEM_NOT_AVAILABLE, params={"item": lines[index].entry.name, "available": free},
                )
            checked = check_answers(entries, ChecklistKind.LEND, answers)
            loans = create_loans([], [(kit, lines)], lent_by=request.user, **serializer.validated_data)
            store_answers(loans, ChecklistKind.LEND, checked, request.user)
        return Response(LoanSerializer(loans, many=True, context={"request": request}).data, status=201)


class ReturnKitView(StandardOrAPIKeyAuthMixin, LoanAccessMixin, APIView):
    """Mark everything of a lent kit that is still out as returned. Single items are returned as single loans."""

    api_key_scope = READ_WRITE
    required_action = "read"
    permission_classes = (IsAuthenticated,)

    def post(self, request, kit_loan_id):
        loans = self.loans_of_kit(kit_loan_id)
        answers = EntryAnswersSerializer.read(request)
        notes = EntryNotesSerializer.read(request, {loan.entry_id for loan in loans})
        with locked_entries([loan.entry_id for loan in loans]):
            returning = list(loans.filter(returned_at__isnull=True))
            entries = {loan.entry_id: loan.entry for loan in returning}
            # Once everything is back, answers sent again are ignored, like for a single loan.
            checked = check_answers(entries, ChecklistKind.RETURN, answers if entries else [])
            mark_returned(returning, notes, "entry_id")
            store_answers(returning, ChecklistKind.RETURN, checked, request.user)
            tell_owners(RETURNED, returning, self.access)
        return Response(self.loans_data(loans.all()))


class LoanPhotoView(StandardOrAPIKeyAuthMixin, LoanAccessMixin, APIView):
    """A photo of how something came back: for the member who lent it, and for all as long as a problem is open."""

    api_key_scope = READ_WRITE
    required_action = "read"
    permission_classes = (IsAuthenticated,)

    def get_photo(self, pk):
        return get_object_or_404(
            LoanPhoto.objects.select_related("loan__entry__inventory"),
            pk=pk, loan__entry__inventory__in=self.get_accessible_inventories(),
        )

    def get(self, request, pk):
        photo = self.get_photo(pk)
        if photo.loan.lent_by_id != request.user.pk and not photo.loan.checks.open_problems().exists():
            raise Http404
        try:
            image = photo.image.open("rb")
        except FileNotFoundError:
            raise Http404 from None
        response = FileResponse(image)
        # Who may see it can change at any time.
        response["Cache-Control"] = "private, no-cache"
        return response

    def delete(self, request, pk):
        photo = self.get_photo(pk)
        if not self.may_change(photo.loan.entry, photo.loan.lent_by_id):
            raise Http404
        photo.delete()
        return Response(status=204)


class ChecklistViewSet(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, viewsets.ModelViewSet):
    """The checklists in the inventories of the user. Only Admins change them, like the categories."""

    api_key_scope = READ_WRITE
    required_action = READ_ADMIN
    serializer_class = ChecklistSerializer
    permission_classes = (IsAuthenticated,)
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        inventories = self.get_accessible_inventories()
        inventory = validate_inventory_uuid_param(self.request.query_params.get("inventory"))
        if inventory:
            inventories = inventories.filter(pk=inventory)
        return Checklist.objects.filter(
            Q(inventory__in=inventories) | Q(category__inventory__in=inventories) | Q(entry__inventory__in=inventories),
        ).select_related("inventory", "category__inventory", "entry__inventory").prefetch_related("items")

    def check_object_permissions(self, request, checklist):
        super().check_object_permissions(request, checklist)
        self.require_role(checklist.inventory or checklist.category or checklist.entry)

    def perform_create(self, serializer):
        self.require_role(next(filter(None, map(serializer.validated_data.get, serializer.PLACES))))
        serializer.save()


class ApplicableChecklistView(StandardOrAPIKeyAuthMixin, LoanAccessMixin, APIView):
    """What has to be answered to lend out or return entries, kits or loans, and what was wrong with them before.

    Entries without either are left out, unless their inventory asks on every return or ``include_all`` is sent. An entry that is asked for twice, like alone and as part of a kit, comes
    only once, but each loan that is asked for has its own answers.
    """

    api_key_scope = READ_WRITE
    required_action = "read"
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        serializer = ApplicableParamsSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data
        if "loan" in params:
            loans = self.loans_to_return(set(params["loan"]))
            targets = [(loan.entry, loan.pk) for loan in self.found(loans, params["loan"])]
        elif "kit_loan" in params:
            chosen = [loan.entry for loan in self.loans_of_kit(params["kit_loan"]) if not loan.is_returned]
            targets = [(entry, None) for entry in {entry.pk: entry for entry in chosen}.values()]
        else:
            entries = InventoryEntry.objects.filter(inventory__in=self.get_accessible_inventories())
            kits = Kit.objects.filter(inventory__in=self.get_accessible_inventories()).prefetch_related("items__entry")
            chosen = self.found(entries, params.get("entry", ()))
            for kit in self.found(kits, params.get("kit", ())):
                chosen += [item.entry for item in kit.current_items()]
            targets = [(entry, None) for entry in {entry.pk: entry for entry in chosen}.values()]
        entries = [entry for entry, _ in targets]
        items = checklist_items(entries, params["kind"])
        lending = params["kind"] == ChecklistKind.LEND
        problems = open_problems(entries) if lending else {}
        asking = set() if lending else set(LoanSettings.objects.filter(
            ask_on_return=True, inventory__in={entry.inventory_id for entry in entries},
        ).values_list("inventory_id", flat=True))
        include_all = params["include_all"] and not lending
        context = {"request": request, "access": self.access}
        return Response([
            {
                "entry": entry.pk,
                "entry_name": entry.name,
                "loan": loan,
                "items": ChecklistItemSerializer(items[entry.pk], many=True).data,
                "problems": ProblemSerializer(problems.get(entry.pk, ()), many=True, context=context).data,
            }
            for entry, loan in targets
            if items[entry.pk] or entry.pk in problems or include_all or entry.inventory_id in asking
        ])

    @staticmethod
    def found(queryset, ids):
        """The objects in the order of their ids. One that isn't found refuses all."""
        by_id = queryset.in_bulk(ids)
        if any(pk not in by_id for pk in ids):
            raise Http404
        return [by_id[pk] for pk in dict.fromkeys(ids)]


class ProblemViewSet(StandardOrAPIKeyAuthMixin, LoanAccessMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """The open problems in the inventories of the user. Every member sees them."""

    api_key_scope = READ_WRITE
    required_action = READ_EDIT
    serializer_class = ProblemSerializer
    permission_classes = (IsAuthenticated,)
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        checks = LoanCheck.objects.filter(
            state=LoanCheck.State.PROBLEM, loan__entry__inventory__in=self.get_accessible_inventories(),
        )
        return checks.select_related("loan__entry__inventory", "recorded_by").prefetch_related("loan__photos").order_by("-recorded_at", "position")

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        queryset = queryset.open_problems()
        for parameter, field in (("inventory", "loan__entry__inventory"), ("entry", "loan__entry")):
            value = validate_inventory_uuid_param(self.request.query_params.get(parameter), parameter)
            if value:
                queryset = queryset.filter(**{field: value})
        return queryset

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "access": self.access}

    @action(detail=True, methods=("post",))
    def resolve(self, request, pk=None):
        """Resolving it again keeps who did it first."""
        found = self.get_object()
        self.require_role(found.loan)
        self.get_queryset().open_problems().filter(pk=found.pk).update(
            resolved_by=request.user, resolved_at=timezone.now(),
        )
        return Response(status=204)


class CalendarView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """The loans and reservations of an inventory from one day to another, for all its members.

    Requests of members that wait for an answer are only there for them and for whoever decides.
    """

    api_key_scope = READ_WRITE
    required_action = "read"
    permission_classes = (IsAuthenticated,)

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        days = CalendarRangeSerializer(data=request.query_params)
        days.is_valid(raise_exception=True)
        period = days.validated_data["from"], days.validated_data["to"]
        items = in_order([*calendar_items(inventory, *period), *requested_items(request.user, inventory, *period)])
        return Response(CalendarItemSerializer(items, many=True, context={"request": request, "access": LoanAccess(request.user)}).data)


class CalendarFeedView(InventoryAccessMixin, APIView):
    """The member's own feed link of one inventory: GET tells whether there is one, POST makes a new one, DELETE revokes it.

    Not with an API key: the link would keep working after the key was revoked.
    """

    required_action = "read"
    permission_classes = (IsAuthenticated,)

    def get(self, request, inventory_uuid):
        feed = CalendarFeed.objects.filter(user=request.user, inventory=self.get_inventory(request, inventory_uuid)).first()
        return Response({"created_at": feed.created_at if feed else None})

    def post(self, request, inventory_uuid):
        token = CalendarFeed.issue(request.user, self.get_inventory(request, inventory_uuid))
        return Response({"path": reverse("loan-ical", args=(token,))}, status=201)

    def delete(self, request, inventory_uuid):
        CalendarFeed.objects.filter(user=request.user, inventory=self.get_inventory(request, inventory_uuid)).delete()
        return Response(status=204)


class ICalFeedView(APIView):
    """The iCal feed behind a secret link. Unknown, revoked and no longer valid links all get the same 404."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    # How long returned loans stay in the feed.
    PAST_DAYS = timedelta(days=90)

    def perform_content_negotiation(self, request, force=False):
        # Calendar apps ask for text/calendar, which no renderer of the API offers; they must not get a 406.
        return super().perform_content_negotiation(request, force=True)

    def get(self, request, token):
        feed = CalendarFeed.for_token(token)
        if feed is None:
            raise Http404
        items = calendar_items(feed.inventory, today(feed.inventory) - self.PAST_DAYS)
        response = HttpResponse(render_ical(feed.inventory, items), content_type="text/calendar; charset=utf-8")
        response["Cache-Control"] = "private, no-store"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex"
        return response
