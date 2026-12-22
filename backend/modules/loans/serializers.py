from rest_framework import serializers

from inventory.models import InventoryEntry

from .availability import DAY_TOLERANCE, today
from .models import LENDABLE_TYPES, Loan, LoanSettings, Reservation

# How many entries can be lent out or reserved in one step.
MAX_LINES = 20


class LendableEntrySerializer(serializers.ModelSerializer):
    """The entry of a loan or reservation: an article or box of an inventory of the user."""

    entry = serializers.PrimaryKeyRelatedField(queryset=InventoryEntry.objects.none())
    entry_name = serializers.CharField(source="entry.name", read_only=True)
    entry_type = serializers.CharField(source="entry.type", read_only=True)

    def get_fields(self):
        # Not in __init__: as part of another serializer the context is only there later.
        fields = super().get_fields()
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            fields["entry"].queryset = InventoryEntry.objects.filter(inventory__users=request.user)
        return fields

    def validate_entry(self, entry):
        if entry.type not in LENDABLE_TYPES:
            raise serializers.ValidationError("Only articles and boxes can be loaned.")
        return entry


class LoanSerializer(LendableEntrySerializer):
    class Meta:
        model = Loan
        fields = ("id", "entry", "entry_name", "entry_type", "lent_by", "quantity", "lent_at", "due_at", "returned_at", "notes")
        read_only_fields = ("id", "lent_by", "lent_at", "returned_at", "entry_name", "entry_type")


class LineSerializer(LendableEntrySerializer):
    """One entry of a step with several, with its quantity."""

    quantity = serializers.IntegerField(min_value=1, default=1)

    class Meta:
        model = Loan
        fields = ("entry", "quantity")


class LendSeveralSerializer(serializers.ModelSerializer):
    """Several entries to lend out in one step, and what their loans have in common."""

    items = LineSerializer(many=True, allow_empty=False, max_length=MAX_LINES)

    class Meta:
        model = Loan
        fields = ("items", "due_at", "notes")


class ReturnSeveralSerializer(serializers.Serializer):
    MAX_LOANS = 200

    loans = serializers.ListField(child=serializers.IntegerField(), allow_empty=False, max_length=MAX_LOANS)


class SeveralReservationsSerializer(serializers.Serializer):
    reservations = serializers.ListField(child=serializers.IntegerField(), allow_empty=False, max_length=MAX_LINES)

    def validate_reservations(self, ids):
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("Name every reservation only once.")
        return ids


class PeriodMixin:
    """Checks the first and the last day of a reservation."""

    def validate_starts_on(self, value):
        if value < today() - DAY_TOLERANCE:
            raise serializers.ValidationError("The reservation can't start in the past.")
        return value

    def validate(self, attrs):
        if attrs["ends_on"] < attrs["starts_on"]:
            raise serializers.ValidationError({"ends_on": "The last day must not be before the first day."})
        return attrs


class ReserveSeveralSerializer(PeriodMixin, serializers.ModelSerializer):
    """Several entries to reserve in one step, and what their reservations have in common."""

    items = LineSerializer(many=True, allow_empty=False, max_length=MAX_LINES)

    class Meta:
        model = Reservation
        fields = ("items", "starts_on", "ends_on", "notes")


class ReservationSerializer(PeriodMixin, LendableEntrySerializer):
    """What a member sees of a reservation.

    Of another member's reservation only the entry and the days are shown, plus the name of the member if
    the inventory's loan settings allow it. Needs ``access`` in the context.
    """

    is_own = serializers.SerializerMethodField()
    can_change = serializers.SerializerMethodField()
    reserved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Reservation
        fields = (
            "id", "entry", "entry_name", "entry_type", "quantity", "starts_on", "ends_on", "notes",
            "is_own", "can_change", "reserved_by_name", "created_at",
        )
        read_only_fields = ("id", "created_at")

    def get_is_own(self, reservation):
        return self.context["access"].is_own(reservation.reserved_by_id)

    def get_can_change(self, reservation):
        return self.context["access"].can_change(reservation.entry, reservation.reserved_by_id)

    def get_reserved_by_name(self, reservation):
        return self.context["access"].visible_name(reservation.entry, reservation.reserved_by)

    def to_representation(self, reservation):
        data = super().to_representation(reservation)
        if not data["is_own"]:
            data["notes"] = ""
        return data


class LoanSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanSettings
        fields = ("show_names",)
