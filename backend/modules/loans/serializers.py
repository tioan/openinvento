from django.db import transaction
from rest_framework import serializers

from inventory.models import Inventory, InventoryEntry

from .availability import DAY_TOLERANCE, today
from .models import LENDABLE_TYPES, Kit, KitItem, Loan, LoanSettings, Reservation

# How many entries and kits can be lent out or reserved in one step.
MAX_LINES = 20
# How many loans or reservations can be changed in one step. The items of a kit count one by one.
MAX_CHOSEN = 200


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
    # The loans of one kit share its kit_loan.
    kit_name = serializers.CharField(source="kit_loan.name", read_only=True, default=None)

    class Meta:
        model = Loan
        fields = (
            "id", "entry", "entry_name", "entry_type", "lent_by", "quantity", "lent_at", "due_at", "returned_at", "notes",
            "kit_loan", "kit_name",
        )
        read_only_fields = ("id", "lent_by", "lent_at", "returned_at", "entry_name", "entry_type", "kit_loan")


class KitItemSerializer(LendableEntrySerializer):
    class Meta:
        model = KitItem
        fields = ("entry", "entry_name", "entry_type", "quantity")


class KitSerializer(serializers.ModelSerializer):
    inventory = serializers.PrimaryKeyRelatedField(queryset=Inventory.objects.none())
    items = KitItemSerializer(many=True, allow_empty=False)

    class Meta:
        model = Kit
        fields = ("id", "inventory", "name", "items")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["inventory"].queryset = self.context["request"].user.inventories.all()

    def validate_inventory(self, inventory):
        if self.instance and inventory != self.instance.inventory:
            raise serializers.ValidationError("A kit can't move to another inventory.")
        return inventory

    def validate(self, attrs):
        inventory = attrs.get("inventory") or self.instance.inventory
        entries = [item["entry"] for item in attrs.get("items", ())]
        if any(entry.inventory_id != inventory.pk for entry in entries):
            raise serializers.ValidationError({"items": "Every item must belong to the inventory of the kit."})
        if len({entry.pk for entry in entries}) != len(entries):
            raise serializers.ValidationError({"items": "An item can be in the kit only once. Use its quantity."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        items = validated_data.pop("items")
        kit = super().create(validated_data)
        self.save_items(kit, items)
        return kit

    @transaction.atomic
    def update(self, instance, validated_data):
        """The items are always sent as a whole and replace the old ones."""
        items = validated_data.pop("items", None)
        kit = super().update(instance, validated_data)
        if items is not None:
            kit.items.all().delete()
            self.save_items(kit, items)
        return kit

    @staticmethod
    def save_items(kit, items):
        KitItem.objects.bulk_create(KitItem(kit=kit, **item) for item in items)
        # The kit may still hold the items it was loaded with.
        getattr(kit, "_prefetched_objects_cache", {}).clear()

    def to_representation(self, kit):
        data = super().to_representation(kit)
        data["items"] = KitItemSerializer(kit.current_items(), many=True, context=self.context).data
        return data


class LendKitSerializer(serializers.ModelSerializer):
    """What the loans of all items of a kit have in common."""

    class Meta:
        model = Loan
        fields = ("due_at", "notes")


class LineSerializer(LendableEntrySerializer):
    """One entry of a step with several, with its quantity."""

    quantity = serializers.IntegerField(min_value=1, default=1)

    class Meta:
        model = Loan
        fields = ("entry", "quantity")


class SeveralSerializer(serializers.ModelSerializer):
    """Several entries and kits for one step."""

    items = LineSerializer(many=True, required=False)
    kits = serializers.PrimaryKeyRelatedField(many=True, queryset=Kit.objects.none(), required=False)

    def get_fields(self):
        fields = super().get_fields()
        fields["kits"].child_relation.queryset = Kit.objects.filter(
            inventory__users=self.context["request"].user,
        ).prefetch_related("items__entry")
        return fields

    def validate(self, attrs):
        attrs = super().validate(attrs)
        attrs.setdefault("items", [])
        attrs.setdefault("kits", [])
        if not 1 <= len(attrs["items"]) + len(attrs["kits"]) <= MAX_LINES:
            raise serializers.ValidationError(f"Choose between 1 and {MAX_LINES} items and kits.")
        return attrs


class LendSeveralSerializer(SeveralSerializer):
    """What to lend out in one step, and what the loans have in common."""

    class Meta:
        model = Loan
        fields = ("items", "kits", "due_at", "notes")


class ReturnSeveralSerializer(serializers.Serializer):
    loans = serializers.ListField(child=serializers.IntegerField(), allow_empty=False, max_length=MAX_CHOSEN)


class SeveralReservationsSerializer(serializers.Serializer):
    reservations = serializers.ListField(child=serializers.IntegerField(), allow_empty=False, max_length=MAX_CHOSEN)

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
        return super().validate(attrs)


class ReserveSeveralSerializer(PeriodMixin, SeveralSerializer):
    """What to reserve in one step, and what the reservations have in common."""

    class Meta:
        model = Reservation
        fields = ("items", "kits", "starts_on", "ends_on", "notes")


class ReservationSerializer(PeriodMixin, LendableEntrySerializer):
    """What a member sees of a reservation.

    Of another member's reservation only the entry and the days are shown, plus the name of the member if
    the inventory's loan settings allow it. Needs ``access`` in the context.
    """

    is_own = serializers.SerializerMethodField()
    can_change = serializers.SerializerMethodField()
    reserved_by_name = serializers.SerializerMethodField()
    # The reservations of one kit share its kit_loan.
    kit_name = serializers.CharField(source="kit_loan.name", read_only=True, default=None)

    class Meta:
        model = Reservation
        fields = (
            "id", "entry", "entry_name", "entry_type", "quantity", "starts_on", "ends_on", "notes",
            "is_own", "can_change", "reserved_by_name", "created_at", "kit_loan", "kit_name",
        )
        read_only_fields = ("id", "created_at", "kit_loan")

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


class CalendarRangeSerializer(serializers.Serializer):
    """The days a client asks for. "from" is a Python keyword, so the fields are declared by name."""

    MAX_DAYS = 100

    def get_fields(self):
        return {"from": serializers.DateField(), "to": serializers.DateField()}

    def validate(self, attrs):
        if attrs["to"] < attrs["from"]:
            raise serializers.ValidationError({"to": "The last day must not be before the first day."})
        if (attrs["to"] - attrs["from"]).days >= self.MAX_DAYS:
            raise serializers.ValidationError({"to": f"At most {self.MAX_DAYS} days can be shown at once."})
        return attrs


class CalendarItemSerializer(serializers.Serializer):
    """A loan or reservation in the calendar. Shows of other members what ReservationSerializer shows."""

    kind = serializers.CharField()
    id = serializers.IntegerField(source="pk")
    entry = serializers.UUIDField(source="entry.pk")
    entry_name = serializers.CharField(source="entry.name")
    entry_type = serializers.CharField(source="entry.type")
    quantity = serializers.IntegerField()
    starts_on = serializers.DateField(source="start")
    ends_on = serializers.DateField(source="end")
    last_day = serializers.DateField()
    returned = serializers.BooleanField()
    overdue = serializers.BooleanField()

    def to_representation(self, item):
        access = self.context["access"]
        user_id = item.user.pk if item.user else None
        is_own = access.is_own(user_id)
        return {
            **super().to_representation(item),
            "notes": item.notes if is_own else "",
            "is_own": is_own,
            "can_change": not item.returned and access.can_change(item.entry, user_id),
            "user_name": access.visible_name(item.entry, item.user),
        }


class LoanSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanSettings
        fields = ("show_names",)
