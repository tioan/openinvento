from rest_framework import serializers

from inventory.models import InventoryEntry

from .availability import DAY_TOLERANCE, today
from .models import LENDABLE_TYPES, Loan, LoanSettings, Reservation


class LendableEntrySerializer(serializers.ModelSerializer):
    """The entry of a loan or reservation: an article or box of an inventory of the user."""

    entry = serializers.PrimaryKeyRelatedField(queryset=InventoryEntry.objects.none())
    entry_name = serializers.CharField(source="entry.name", read_only=True)
    entry_type = serializers.CharField(source="entry.type", read_only=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            self.fields["entry"].queryset = InventoryEntry.objects.filter(inventory__users=request.user)

    def validate_entry(self, entry):
        if entry.type not in LENDABLE_TYPES:
            raise serializers.ValidationError("Only articles and boxes can be loaned.")
        return entry


class LoanSerializer(LendableEntrySerializer):
    class Meta:
        model = Loan
        fields = ("id", "entry", "entry_name", "entry_type", "lent_by", "quantity", "lent_at", "due_at", "returned_at", "notes")
        read_only_fields = ("id", "lent_by", "lent_at", "returned_at", "entry_name", "entry_type")


class ReservationSerializer(LendableEntrySerializer):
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

    def validate_starts_on(self, value):
        if value < today() - DAY_TOLERANCE:
            raise serializers.ValidationError("The reservation can't start in the past.")
        return value

    def validate(self, attrs):
        if attrs["ends_on"] < attrs["starts_on"]:
            raise serializers.ValidationError({"ends_on": "The last day must not be before the first day."})
        return attrs


class LoanSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanSettings
        fields = ("show_names",)
