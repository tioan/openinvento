from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework import serializers

from account_auth.profile_images import images_in
from account_auth.roles import inventories_for
from inventory.days import today, tolerance
from inventory.models import ArticleCategory, Inventory, InventoryEntry
from inventory.places import location_of, places_of
from inventory.serializers import InventoryField
from openinvento.api_errors import ApiError, api_error
from openinvento.changed_fields import ChangedFieldsMixin

from .calendar import REQUEST
from .models import (
    LENDABLE_TYPES,
    Checklist,
    ChecklistItem,
    ChecklistKind,
    Kit,
    KitItem,
    LendingNote,
    Loan,
    LoanCheck,
    LoanPhoto,
    LoanSettings,
    Reservation,
)

# How many entries and kits can be lent out or reserved in one step.
MAX_LINES = 20
# How many loans or reservations can be changed in one step. The items of a kit count one by one.
MAX_CHOSEN = 200
MAX_RETURN_NOTE = 2000


def person_image(context, user):
    """The picture of a member whose name is shown in any case."""
    return images_in(context).address(user.pk)


def visible_image(context, entry, user):
    """The picture of a member, only where their name is shown too."""
    return person_image(context, user) if context["access"].visible_name(entry, user) else None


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
            fields["entry"].queryset = InventoryEntry.objects.filter(
                inventory__in=inventories_for(request.user),
            ).select_related("inventory")
        return fields

    def validate_entry(self, entry):
        if entry.type not in LENDABLE_TYPES:
            raise serializers.ValidationError("Only articles and boxes can be loaned.")
        self.context["view"].require_role(entry)
        return entry


class LoanCheckSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanCheck
        fields = ("id", "kind", "text", "required", "state", "note", "recorded_at", "resolved_at")


class LoanPhotoSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = LoanPhoto
        fields = ("id", "url")

    def get_url(self, photo):
        return reverse("loan-photo", args=(photo.pk,))


class LoanSerializer(ChangedFieldsMixin, LendableEntrySerializer):
    # The loans of one kit share its kit_loan.
    kit_name = serializers.CharField(source="kit_loan.name", read_only=True, default=None)
    checks = LoanCheckSerializer(many=True, read_only=True)
    # Sent with the return, and can be changed later.
    return_note = serializers.CharField(max_length=MAX_RETURN_NOTE, allow_blank=True, required=False)
    photos = LoanPhotoSerializer(many=True, read_only=True)

    class Meta:
        model = Loan
        fields = (
            "id", "entry", "entry_name", "entry_type", "lent_by", "quantity", "lent_at", "due_at", "returned_at", "notes",
            "kit_loan", "kit_name", "checks", "return_note", "photos",
        )
        read_only_fields = ("id", "lent_by", "lent_at", "returned_at", "entry_name", "entry_type", "kit_loan")

    def validate_return_note(self, note):
        if note and not (self.instance and self.instance.is_returned):
            raise serializers.ValidationError("Only a returned loan can have a return note.")
        return note


class KitItemSerializer(LendableEntrySerializer):
    class Meta:
        model = KitItem
        fields = ("entry", "entry_name", "entry_type", "quantity")


class KitSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    inventory = InventoryField()
    items = KitItemSerializer(many=True, allow_empty=False)

    class Meta:
        model = Kit
        fields = ("id", "inventory", "name", "public_note", "internal_note", "items")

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


class LendingNoteSerializer(serializers.ModelSerializer):
    """The notes about borrowing an entry. Each can be left out, and stays as it is then."""

    class Meta:
        model = LendingNote
        fields = ("public_note", "internal_note")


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
            inventory__in=inventories_for(self.context["request"].user),
        ).select_related("inventory").prefetch_related("items__entry")
        return fields

    def validate_kits(self, kits):
        for kit in kits:
            self.context["view"].require_role(kit)
        return kits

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

    def validate(self, attrs):
        if attrs["ends_on"] < attrs["starts_on"]:
            raise serializers.ValidationError({"ends_on": "The last day must not be before the first day."})
        attrs = super().validate(attrs)
        entries = [attrs["entry"]] if "entry" in attrs else [item["entry"] for item in attrs["items"]]
        inventories = [entry.inventory for entry in entries] + [kit.inventory for kit in attrs.get("kits", [])]
        if any(attrs["starts_on"] < today(inventory) - tolerance(inventory) for inventory in inventories):
            raise serializers.ValidationError({"starts_on": "The reservation can't start in the past."})
        return attrs


class ReserveSeveralSerializer(PeriodMixin, SeveralSerializer):
    """What to reserve in one step, and what the reservations have in common."""

    class Meta:
        model = Reservation
        fields = ("items", "kits", "starts_on", "ends_on", "notes")


class ReservationSerializer(PeriodMixin, LendableEntrySerializer):
    """What a member sees of a reservation.

    Of another member's reservation only the entry and the days are shown, plus the name of the member if
    the inventory's loan settings allow it. Needs ``access`` and ``request`` in the context.
    """

    is_own = serializers.SerializerMethodField()
    can_change = serializers.SerializerMethodField()
    can_lend = serializers.SerializerMethodField()
    hands_out = serializers.SerializerMethodField()
    reserved_by_name = serializers.SerializerMethodField()
    reserved_by_image = serializers.SerializerMethodField()
    # The reservations of one kit share its kit_loan.
    kit_name = serializers.CharField(source="kit_loan.name", read_only=True, default=None)
    # Which entry it is and where, to tell entries of the same name apart.
    identifier = serializers.CharField(source="entry.identifier", read_only=True)
    location = serializers.SerializerMethodField()

    class Meta:
        model = Reservation
        fields = (
            "id", "entry", "entry_name", "entry_type", "identifier", "location", "quantity", "starts_on", "ends_on", "notes",
            "is_own", "can_change", "can_lend", "hands_out", "reserved_by_name", "reserved_by_image", "created_at",
            "kit_loan", "kit_name",
        )
        read_only_fields = ("id", "created_at", "kit_loan")

    def get_location(self, reservation):
        entry = reservation.entry
        # In the context, which the serializers of a list share, so that the places are read once per inventory.
        places = self.context.setdefault("places", {})
        if entry.inventory_id not in places:
            places[entry.inventory_id] = places_of(entry.inventory_id)
        return location_of(entry, places[entry.inventory_id])

    def get_is_own(self, reservation):
        return self.context["access"].is_own(reservation.reserved_by_id)

    def get_can_change(self, reservation):
        return self.context["access"].can_change(reservation.entry, reservation.reserved_by_id)

    def get_can_lend(self, reservation):
        return self.context["access"].can_lend(reservation)

    def get_hands_out(self, reservation):
        return self.context["access"].hands_out(reservation)

    def get_reserved_by_name(self, reservation):
        return self.context["access"].reserved_by_name(reservation)

    def get_reserved_by_image(self, reservation):
        # Whoever hands it out sees the name also where names are hidden.
        shown = self.context["access"].reserved_by_name(reservation)
        return person_image(self.context, reservation.reserved_by) if shown else None

    def to_representation(self, reservation):
        data = super().to_representation(reservation)
        if not data["is_own"]:
            data["notes"] = ""
        return data


class EntryLoanSerializer(serializers.ModelSerializer):
    """What a member sees of an open loan of an entry. Needs ``access`` and ``request`` in the context.

    Like in the calendar, everybody sees the days. Notes are only for the member who lent it, the name depends on the
    loan settings of the inventory.
    """

    is_own = serializers.SerializerMethodField()
    can_change = serializers.SerializerMethodField()
    lent_by_name = serializers.SerializerMethodField()
    lent_by_image = serializers.SerializerMethodField()
    # Set when it was lent out as part of a kit.
    kit_name = serializers.CharField(source="kit_loan.name", read_only=True, default=None)

    class Meta:
        model = Loan
        fields = ("id", "quantity", "lent_at", "due_at", "notes", "is_own", "can_change", "lent_by_name", "lent_by_image", "kit_name")

    def get_is_own(self, loan):
        return self.context["access"].is_own(loan.lent_by_id)

    def get_can_change(self, loan):
        return self.context["access"].can_change(loan.entry, loan.lent_by_id)

    def get_lent_by_name(self, loan):
        return self.context["access"].visible_name(loan.entry, loan.lent_by)

    def get_lent_by_image(self, loan):
        return visible_image(self.context, loan.entry, loan.lent_by)

    def to_representation(self, loan):
        data = super().to_representation(loan)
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
    """A loan, reservation or request in the calendar. Shows of other members what ReservationSerializer shows."""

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
            "can_change": item.kind != REQUEST and not item.returned and access.can_change(item.entry, user_id),
            # Requests are only shown to the member and to whoever decides, who has to know the name.
            "user_name": item.user.name or item.user.username if item.kind == REQUEST else access.visible_name(item.entry, item.user),
            "user_image": person_image(self.context, item.user) if item.kind == REQUEST else visible_image(self.context, item.entry, item.user),
        }


class LoanSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanSettings
        fields = (
            "show_names", "lending_checklists", "return_checklists", "ask_on_return", "only_own_returns", "reminder_days",
            "members_can_ask", "only_admins_decide", "only_editors_hand_out",
        )


class ChecklistItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChecklistItem
        fields = ("id", "text", "required", "blocks_lending")


class ChecklistSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    """A checklist with its items. Where it applies is chosen once; the items are always sent as a whole."""

    MAX_ITEMS = 30
    PLACES = ("inventory", "category", "entry")

    inventory = serializers.PrimaryKeyRelatedField(queryset=Inventory.objects.none(), required=False, allow_null=True)
    category = serializers.PrimaryKeyRelatedField(
        queryset=ArticleCategory.objects.none(), required=False, allow_null=True,
    )
    entry = serializers.PrimaryKeyRelatedField(
        queryset=InventoryEntry.objects.none(), required=False, allow_null=True,
    )
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    entry_name = serializers.CharField(source="entry.name", read_only=True, default=None)
    items = ChecklistItemSerializer(many=True, max_length=MAX_ITEMS)

    class Meta:
        model = Checklist
        fields = ("id", "kind", "inventory", "category", "category_name", "entry", "entry_name", "add_general", "items")
        # The generated ones would make all three places required. The database refuses a second list.
        validators = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        inventories = inventories_for(self.context["request"].user)
        self.fields["inventory"].queryset = inventories
        self.fields["category"].queryset = ArticleCategory.objects.filter(inventory__in=inventories)
        self.fields["entry"].queryset = InventoryEntry.objects.filter(inventory__in=inventories, type__in=LENDABLE_TYPES)

    def validate_items(self, items):
        # Like every field, the text may be missing in a PATCH, but the items replace the old ones as a whole.
        if any("text" not in item for item in items):
            raise serializers.ValidationError("Every item needs a text.")
        return items

    def validate(self, attrs):
        if self.instance:
            if any(name in attrs and attrs[name] != getattr(self.instance, name) for name in ("kind", *self.PLACES)):
                raise serializers.ValidationError("A checklist can't move. Delete it and create another one.")
        elif sum(attrs.get(name) is not None for name in self.PLACES) != 1:
            raise serializers.ValidationError("Choose either an inventory, a category or an item.")
        kind = self.instance.kind if self.instance else attrs["kind"]
        if kind == ChecklistKind.LEND and any(item.get("blocks_lending") for item in attrs.get("items", ())):
            raise serializers.ValidationError({"items": "Only items for returning can block lending."})
        return attrs

    def create(self, validated_data):
        items = validated_data.pop("items")
        try:
            with transaction.atomic():
                checklist = super().create(validated_data)
                self.save_items(checklist, items)
        except IntegrityError:
            raise api_error(ApiError.CHECKLIST_EXISTS) from None
        return checklist

    @transaction.atomic
    def update(self, instance, validated_data):
        items = validated_data.pop("items", None)
        checklist = super().update(instance, validated_data)
        if items is not None:
            checklist.items.all().delete()
            self.save_items(checklist, items)
        return checklist

    @staticmethod
    def save_items(checklist, items):
        """New rows every time: their new ids tell clients that show the old list."""
        ChecklistItem.objects.bulk_create(
            ChecklistItem(checklist=checklist, position=position, **item) for position, item in enumerate(items)
        )
        getattr(checklist, "_prefetched_objects_cache", {}).clear()


class ApplicableParamsSerializer(serializers.Serializer):
    """What a client is about to lend out or return: entries and kits, loans, or a kit that was lent out."""

    kind = serializers.ChoiceField(choices=ChecklistKind.choices)
    entry = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=MAX_CHOSEN)
    kit = serializers.ListField(child=serializers.IntegerField(), required=False, max_length=MAX_CHOSEN)
    loan = serializers.ListField(child=serializers.IntegerField(), required=False, max_length=MAX_CHOSEN)
    kit_loan = serializers.IntegerField(required=False)
    # Only for returning: also name what has no checklist, to ask for a note.
    include_all = serializers.BooleanField(default=False)

    def validate(self, attrs):
        chosen = {name for name in ("entry", "kit", "loan", "kit_loan") if attrs.get(name)}
        if len(chosen) != 1 and chosen != {"entry", "kit"}:
            raise serializers.ValidationError("Send either entries and kits, loans or a kit loan.")
        return {"kind": attrs["kind"], "include_all": attrs["include_all"], **{name: attrs[name] for name in chosen}}


class AnswerSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    state = serializers.ChoiceField(choices=LoanCheck.State.choices)
    note = serializers.CharField(max_length=500, allow_blank=True, default="")


class AnswersSerializer(serializers.Serializer):
    """The answers to a checklist in the body of a request that lends or returns something. They can be left out."""

    checklist = AnswerSerializer(many=True, required=False)

    @classmethod
    def read(cls, request, **common):
        """The answers, each with the values in ``common``, like the entry when it is only one."""
        serializer = cls(data=request.data)
        serializer.is_valid(raise_exception=True)
        return [{**answer, **common} for answer in serializer.validated_data.get("checklist", [])]


class EntryAnswerSerializer(AnswerSerializer):
    entry = serializers.UUIDField()


class EntryAnswersSerializer(AnswersSerializer):
    checklist = EntryAnswerSerializer(many=True, required=False)


class LoanAnswerSerializer(AnswerSerializer):
    loan = serializers.IntegerField()


class LoanAnswersSerializer(AnswersSerializer):
    checklist = LoanAnswerSerializer(many=True, required=False)


class OnlyFreeSerializer(serializers.Serializer):
    """Whether a request that lends one entry is refused when its pieces are only taken by other loans."""

    only_free = serializers.BooleanField(default=False)

    @classmethod
    def read(cls, request):
        serializer = cls(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data["only_free"]


class ReturnNoteSerializer(serializers.Serializer):
    """The note in the body of a request that returns one loan. It can be left out."""

    return_note = serializers.CharField(max_length=MAX_RETURN_NOTE, allow_blank=True, default="")

    @classmethod
    def read(cls, request):
        serializer = cls(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data["return_note"]


class NoteSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=MAX_RETURN_NOTE, allow_blank=True)


class ReturnNotesSerializer(serializers.Serializer):
    """The notes in the body of a request that returns several loans, each with the id that ``key`` names."""

    key = None

    @classmethod
    def read(cls, request, known):
        """The notes by their ids. ``known`` holds the ids that the request returns."""
        serializer = cls(data=request.data)
        serializer.is_valid(raise_exception=True)
        notes = {item[cls.key]: item["note"] for item in serializer.validated_data.get("return_notes", [])}
        if notes.keys() - set(known):
            raise serializers.ValidationError({"return_notes": ["A note belongs to nothing that is returned."]})
        return notes


class EntryNoteSerializer(NoteSerializer):
    entry = serializers.UUIDField()


class EntryNotesSerializer(ReturnNotesSerializer):
    key = "entry"
    return_notes = EntryNoteSerializer(many=True, required=False)


class LoanNoteSerializer(NoteSerializer):
    loan = serializers.IntegerField()


class LoanNotesSerializer(ReturnNotesSerializer):
    key = "loan"
    return_notes = LoanNoteSerializer(many=True, required=False)


class ProblemSerializer(serializers.ModelSerializer):
    """A problem found on return, as every member of the inventory sees it. Needs ``access`` and ``request`` in the context."""

    entry = serializers.UUIDField(source="loan.entry_id")
    entry_name = serializers.CharField(source="loan.entry.name")
    quantity = serializers.IntegerField(source="loan.quantity")
    is_own = serializers.SerializerMethodField()
    recorded_by_name = serializers.SerializerMethodField()
    recorded_by_image = serializers.SerializerMethodField()
    # What else was noted on that return. Other members see it only as long as the problem is open.
    return_note = serializers.CharField(source="loan.return_note")
    photos = LoanPhotoSerializer(source="loan.photos", many=True)

    class Meta:
        model = LoanCheck
        fields = (
            "id", "loan", "entry", "entry_name", "quantity", "text", "note", "blocks_lending", "recorded_at", "is_own",
            "recorded_by_name", "recorded_by_image", "return_note", "photos",
        )

    def get_is_own(self, check):
        return self.context["access"].is_own(check.recorded_by_id)

    def get_recorded_by_name(self, check):
        return self.context["access"].visible_name(check.loan.entry, check.recorded_by)

    def get_recorded_by_image(self, check):
        return visible_image(self.context, check.loan.entry, check.recorded_by)
