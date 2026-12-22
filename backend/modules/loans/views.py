from datetime import UTC, datetime, time

from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from inventory.params import validate_inventory_uuid_param
from openinvento.api_errors import ApiError, api_error

from .access import LoanAccess
from .availability import (
    DAY_TOLERANCE,
    Line,
    due_day,
    locked_entries,
    require_all_available,
    require_available,
    require_unreserved,
    today,
)
from .models import Loan, LoanSettings, Reservation
from .serializers import (
    LendSeveralSerializer,
    LoanSerializer,
    LoanSettingsSerializer,
    ReservationSerializer,
    ReserveSeveralSerializer,
    ReturnSeveralSerializer,
    SeveralReservationsSerializer,
)


class LoanViewSet(StandardOrAPIKeyAuthMixin, viewsets.ModelViewSet):
    serializer_class = LoanSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        return Loan.objects.filter(
            lent_by=self.request.user,
            entry__inventory__users=self.request.user,
        ).select_related("entry", "lent_by")

    def perform_create(self, serializer):
        entry = serializer.validated_data["entry"]
        with locked_entries([entry.pk]) as entries:
            self.require_unreserved(serializer.validated_data, entries[entry.pk])
            serializer.save(lent_by=self.request.user)

    def perform_update(self, serializer):
        loan = serializer.instance
        entry = serializer.validated_data.get("entry", loan.entry)
        with locked_entries([entry.pk]) as entries:
            # Notes can always be changed, also when a reservation came in after an overdue loan.
            data = serializer.validated_data
            takes_other_pieces = any(
                name in data and data[name] != getattr(loan, name) for name in ("entry", "quantity", "due_at")
            )
            if loan.returned_at is None and takes_other_pieces:
                self.require_unreserved(data, entries[entry.pk], loan)
            serializer.save()

    @staticmethod
    def require_unreserved(data, entry, loan=None):
        planned = Loan(
            quantity=data.get("quantity", loan.quantity if loan else 1),
            due_at=data.get("due_at", loan.due_at if loan else None),
        )
        require_unreserved(entry, due_day(planned), planned.quantity, without_loan=loan.pk if loan else None)

    @action(detail=True, methods=("post",), url_path="return")
    def return_loan(self, request, pk=None):
        loan = self.get_object()
        if loan.returned_at is None:
            loan.returned_at = timezone.now()
            loan.save(update_fields=("returned_at",))
        return Response(LoanSerializer(loan, context={"request": request}).data)

    @action(detail=False, methods=("post",))
    def lend(self, request):
        """Lend out several entries from today on, or none of them if one isn't free.

        Unlike a single loan, this also refuses entries that are only taken by other loans.
        """
        serializer = LendSeveralSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        common = serializer.validated_data
        items = common.pop("items")
        due = due_day(Loan(**common))
        end = max(due, today()) if due else None
        with locked_entries([item["entry"].pk for item in items]) as entries:
            lines = [Line(entries[item["entry"].pk], today(), end, item["quantity"]) for item in items]
            require_all_available(lines)
            lent_at = timezone.now()
            loans = [
                Loan.objects.create(
                    entry=line.entry, quantity=line.quantity, lent_by=request.user, lent_at=lent_at, **common,
                )
                for line in lines
            ]
        return Response(self.get_serializer(loans, many=True).data, status=201)

    @action(detail=False, methods=("post",), url_path="return")
    def return_several(self, request):
        """Mark several loans as returned, or none of them if one isn't found. Those that are back already stay as they are."""
        serializer = ReturnSeveralSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = set(serializer.validated_data["loans"])
        loans = self.get_queryset().filter(pk__in=ids)
        if len(loans) != len(ids):
            raise Http404
        Loan.objects.filter(pk__in=ids, returned_at__isnull=True).update(returned_at=timezone.now())
        return Response(self.get_serializer(loans.all(), many=True).data)


class ReservationViewSet(
    StandardOrAPIKeyAuthMixin, mixins.CreateModelMixin, mixins.ListModelMixin, viewsets.GenericViewSet,
):
    """The open reservations in the inventories of the user, from the running ones on.

    Every member sees them, since they decide what is still free. ReservationSerializer limits what is
    shown of the reservations of others, and only LoanAccess.can_change() allows to cancel or lend.
    """

    serializer_class = ReservationSerializer
    permission_classes = (IsAuthenticated,)
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        reservations = Reservation.objects.open().filter(
            entry__inventory__users=self.request.user, ends_on__gte=today() - DAY_TOLERANCE,
        )
        inventory = validate_inventory_uuid_param(self.request.query_params.get("inventory"))
        if inventory:
            reservations = reservations.filter(entry__inventory=inventory)
        return reservations.select_related("entry__inventory", "reserved_by")

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "access": LoanAccess(self.request.user)}

    def perform_create(self, serializer):
        data = serializer.validated_data
        with locked_entries([data["entry"].pk]) as entries:
            require_available(
                entries[data["entry"].pk], data["starts_on"], data["ends_on"], data.get("quantity", 1),
            )
            serializer.save(reserved_by=self.request.user)

    @action(detail=False, methods=("post",))
    def reserve(self, request):
        """Reserve several entries for the same days, or none of them if one isn't free."""
        serializer = ReserveSeveralSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        common = serializer.validated_data
        items = common.pop("items")
        with locked_entries([item["entry"].pk for item in items]) as entries:
            lines = [
                Line(entries[item["entry"].pk], common["starts_on"], common["ends_on"], item["quantity"]) for item in items
            ]
            require_all_available(lines)
            reservations = [
                Reservation.objects.create(
                    entry=line.entry, quantity=line.quantity, reserved_by=request.user, **common,
                )
                for line in lines
            ]
        return Response(self.get_serializer(reservations, many=True).data, status=201)

    def get_changeable(self, pk):
        """The reservation, read again under the lock. Closed ones get their own error, foreign ones a 403."""
        reservation = get_object_or_404(
            Reservation.objects.select_related("entry__inventory"), pk=pk, entry__inventory__users=self.request.user,
        )
        if not LoanAccess(self.request.user).can_change(reservation.entry, reservation.reserved_by_id):
            self.permission_denied(self.request)
        if reservation.cancelled_at or reservation.loan_id or reservation.ends_on < today() - DAY_TOLERANCE:
            raise api_error(ApiError.RESERVATION_CLOSED)
        return reservation

    def lock_of(self, *pks):
        return locked_entries(Reservation.objects.filter(
            pk__in=pks, entry__inventory__users=self.request.user,
        ).values_list("entry_id", flat=True))

    def get_lendable(self, pk):
        reservation = self.get_changeable(pk)
        if reservation.starts_on > today() + DAY_TOLERANCE:
            raise api_error(ApiError.RESERVATION_NOT_DUE)
        return reservation

    def lend_reservation(self, reservation, lent_at):
        """The loan that a reservation becomes. It is due on the last reserved day."""
        reservation.loan = Loan.objects.create(
            entry=reservation.entry,
            lent_by=self.request.user,
            quantity=reservation.quantity,
            lent_at=lent_at,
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
        return Response(status=204)

    @action(detail=True, methods=("post",))
    def lend(self, request, pk=None):
        """Turn a due reservation into a loan."""
        with self.lock_of(pk):
            reservation = self.get_lendable(pk)
            # The entry may still be out on an overdue loan, or have fewer pieces than when it was reserved.
            require_available(
                reservation.entry,
                today(),
                max(reservation.ends_on, today()),
                reservation.quantity,
                without_reservations=[reservation.pk],
            )
            loan = self.lend_reservation(reservation, timezone.now())
        return Response(LoanSerializer(loan, context={"request": request}).data, status=201)

    def get_ids(self, request):
        serializer = SeveralReservationsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data["reservations"]

    @action(detail=False, methods=("post",), url_path="cancel")
    def cancel_several(self, request):
        """Cancel several reservations, or none of them if one can't be cancelled."""
        ids = self.get_ids(request)
        with self.lock_of(*ids):
            for pk in ids:
                self.get_changeable(pk)
            Reservation.objects.filter(pk__in=ids).update(cancelled_at=timezone.now())
        return Response(status=204)

    @action(detail=False, methods=("post",), url_path="lend")
    def lend_several(self, request):
        """Turn several due reservations into loans, or none of them if the pieces for one are missing."""
        ids = self.get_ids(request)
        with self.lock_of(*ids):
            reservations = [self.get_lendable(pk) for pk in ids]
            require_all_available(
                [Line(item.entry, today(), max(item.ends_on, today()), item.quantity) for item in reservations],
                without_reservations=ids,
            )
            lent_at = timezone.now()
            loans = [self.lend_reservation(item, lent_at) for item in reservations]
        return Response(LoanSerializer(loans, many=True, context={"request": request}).data, status=201)


class LoanSettingsView(StandardOrAPIKeyAuthMixin, APIView):
    """The loan settings of one inventory. Like its other settings, every member can change them."""

    permission_classes = (IsAuthenticated,)

    def get_settings(self, request, inventory_uuid):
        inventory = get_object_or_404(request.user.inventories.all(), uuid=inventory_uuid)
        return LoanSettings.objects.filter(inventory=inventory).first() or LoanSettings(inventory=inventory)

    def get(self, request, inventory_uuid):
        return Response(LoanSettingsSerializer(self.get_settings(request, inventory_uuid)).data)

    def patch(self, request, inventory_uuid):
        serializer = LoanSettingsSerializer(
            self.get_settings(request, inventory_uuid), data=request.data, partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
