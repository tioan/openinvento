import re
from calendar import monthrange
from datetime import date
from decimal import Decimal
from typing import ClassVar

from django.db.models import F, Q
from rest_framework import serializers

from inventory.models import (
    SERIAL_NUMBER_MAX_LENGTH,
    ArticleFieldValue,
    InventoryEntry,
    Piece,
)
from inventory.pieces import MAX_PIECES_PER_REQUEST, field_serial_numbers
from modules.sold import sold_pieces
from openinvento.api_errors import ApiError, api_error

from .access import Level, can_name_owner, can_take_over, level_of, member_rows
from .changes import keeps_changes
from .costs import exact_shares, price_per_piece, rounded_shares, total
from .disposals import returned_pieces
from .models import (
    COMMERCIAL_FIELDS,
    COMMERCIAL_LINE_FIELDS,
    CURRENCY_PATTERN,
    MAX_PIECES,
    Disposal,
    InventoryKind,
    MemberAccess,
    Purchase,
    PurchaseReturn,
    Receipt,
    ReplacementValue,
)
from .report import Kind
from .report_texts import LANGUAGES

MAX_LINES = 200
MONEY_LIMITS = {"max_digits": 10, "decimal_places": 2, "min_value": 0}
# The core's own field for the date an article was bought (inventory/category_defaults.py).
DATE_FIELD_KEY = "purchase_date"
# And the one for the length of its warranty.
WARRANTY_FIELD_KEY = "warranty_months"


class SetUpSerializer(serializers.Serializer):
    currency = serializers.RegexField(CURRENCY_PATTERN)


class MemberAccessSerializer(serializers.Serializer):
    user = serializers.UUIDField()
    access = serializers.ChoiceField(choices=MemberAccess.choices)


class SettingsSerializer(serializers.Serializer):
    """What the owner can change. members only holds the members whose access changes."""

    currency = serializers.RegexField(CURRENCY_PATTERN, required=False)
    all_members = serializers.ChoiceField(choices=MemberAccess.choices, required=False)
    kind = serializers.ChoiceField(choices=InventoryKind.choices, required=False)
    members = MemberAccessSerializer(many=True, required=False)


class NewOwnerSerializer(serializers.Serializer):
    user = serializers.UUIDField()


class PurchaseFieldsSerializer(serializers.ModelSerializer):
    """What is on the receipt apart from the lines."""

    currency = serializers.RegexField(CURRENCY_PATTERN, required=False)

    class Meta:
        model = Purchase
        fields = (
            "shop", "purchased_on", "order_number", "currency", "postage", "discount", "note", *COMMERCIAL_FIELDS,
        )


class AmountField(serializers.DecimalField):
    """The price of a whole line. Null means unknown and has to be said, so a forgotten price isn't taken for one."""

    def __init__(self, **kwargs):
        super().__init__(allow_null=True, **MONEY_LIMITS, **kwargs)


class CommercialLineSerializer(serializers.Serializer):
    """Null means that it isn't on the invoice or nobody has entered it. What isn't sent stays."""

    tax_rate = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100, allow_null=True, required=False)
    net_amount = AmountField(required=False)


class NewArticleSerializer(serializers.Serializer):
    """The start of a new article. The core's serializer checks the values when it is created."""

    name = serializers.CharField(max_length=255)
    parent = serializers.UUIDField(allow_null=True, default=None)
    category = serializers.UUIDField(allow_null=True, default=None)


class LinePieceSerializer(serializers.Serializer):
    """A piece of a line: a recorded one by its id, or a new one with a serial number or a note."""

    piece = serializers.UUIDField(required=False)
    serial_number = serializers.CharField(max_length=SERIAL_NUMBER_MAX_LENGTH, allow_blank=True, default="")
    note = serializers.CharField(max_length=200, allow_blank=True, default="")
    warranty_until = serializers.DateField(allow_null=True, default=None)

    def validate(self, attrs):
        named = bool(attrs["serial_number"] or attrs["note"])
        if "piece" in attrs and named:
            raise serializers.ValidationError("Send either a recorded piece or a new one.")
        if "piece" not in attrs and not named:
            raise api_error(ApiError.PIECE_INCOMPLETE)
        return attrs


class LinePiecesSerializer(serializers.Serializer):
    """take_field also makes a piece of the serial number in the field of the article (inventory/pieces.py)."""

    pieces = LinePieceSerializer(many=True, max_length=MAX_PIECES_PER_REQUEST, default=list)
    take_field = serializers.BooleanField(default=False)

    def validate_pieces(self, pieces):
        known = [piece["piece"] for piece in pieces if "piece" in piece]
        if len(set(known)) != len(known):
            raise api_error(ApiError.PURCHASES_PIECE_LISTED)
        return pieces


class NewLineSerializer(CommercialLineSerializer, LinePiecesSerializer):
    """new creates an article, stock adds pieces to one, document leaves its quantity as it is."""

    kind = serializers.ChoiceField(choices=("new", "stock", "document"))
    entry = serializers.UUIDField(required=False)
    article = NewArticleSerializer(required=False)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_PIECES)
    amount = AmountField()
    warranty_until = serializers.DateField(allow_null=True, default=None)

    def validate(self, attrs):
        needed, other = ("article", "entry") if attrs["kind"] == "new" else ("entry", "article")
        if needed not in attrs:
            raise serializers.ValidationError({needed: "This field is required for this kind of line."})
        if other in attrs:
            raise serializers.ValidationError({other: "This field is not allowed for this kind of line."})
        if attrs["kind"] == "new" and any("piece" in piece for piece in attrs["pieces"]):
            raise serializers.ValidationError({"pieces": "A new article has no pieces yet."})
        return attrs


class ChangedLineSerializer(CommercialLineSerializer):
    """The price has to be sent, also if only the warranty changes. A warranty that isn't sent stays."""

    id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    amount = AmountField()
    warranty_until = serializers.DateField(allow_null=True, required=False)


class NewPurchaseSerializer(PurchaseFieldsSerializer):
    lines = NewLineSerializer(many=True, allow_empty=False, max_length=MAX_LINES)

    class Meta(PurchaseFieldsSerializer.Meta):
        fields = (*PurchaseFieldsSerializer.Meta.fields, "lines")


class ChangedPurchaseSerializer(PurchaseFieldsSerializer):
    """What isn't sent stays. Lines keep their article and quantity, only price and warranty can change.

    Not partial=True: that would also let a line without its price through.
    """

    lines = ChangedLineSerializer(many=True, required=False, max_length=MAX_LINES)

    class Meta(PurchaseFieldsSerializer.Meta):
        fields = (*PurchaseFieldsSerializer.Meta.fields, "lines")
        extra_kwargs: ClassVar = {"shop": {"required": False}}

    def validate_lines(self, lines):
        if len({line["id"] for line in lines}) != len(lines):
            raise serializers.ValidationError("A line is listed twice.")
        return lines


class ReturnSerializer(serializers.ModelSerializer):
    """Pieces that go back to the shop. They leave the stock unless they weren't counted there."""

    remove_stock = serializers.BooleanField(default=True)
    pieces = serializers.ListField(child=serializers.UUIDField(), max_length=MAX_PIECES_PER_REQUEST, default=list)

    class Meta:
        model = PurchaseReturn
        fields = ("quantity", "refund", "returned_on", "note", "remove_stock", "pieces")


class GonePiecesSerializer(serializers.Serializer):
    """The recorded pieces that go when a purchase or a line is undone."""

    pieces = serializers.ListField(child=serializers.UUIDField(), max_length=MAX_LINES * MAX_PIECES_PER_REQUEST, default=list)


class CancelSerializer(GonePiecesSerializer):
    reason = serializers.CharField(max_length=500)
    remove_stock = serializers.BooleanField(default=False)


class MarkedReceiptSerializer(serializers.Serializer):
    replaced = serializers.BooleanField()


class PieceWarrantySerializer(serializers.Serializer):
    """Null means the warranty of the line."""

    warranty_until = serializers.DateField(allow_null=True)


class ReplacementValueSerializer(serializers.ModelSerializer):
    currency = serializers.RegexField(CURRENCY_PATTERN, required=False)

    class Meta:
        model = ReplacementValue
        fields = ("amount", "currency")


class ReportSerializer(serializers.Serializer):
    """What the insurance report is about, from the address. The disposals are a CSV file of their own."""

    file = serializers.ChoiceField(choices=("pdf", "csv", "disposals"))
    language = serializers.ChoiceField(choices=LANGUAGES, default="en")
    value = serializers.ChoiceField(choices=[kind.value for kind in Kind], default=Kind.PURCHASE.value)
    # Only what is in it. Without one, the whole inventory.
    area = serializers.UUIDField(default=None)
    lowest = serializers.DecimalField(default=Decimal(0), **MONEY_LIMITS)
    photos = serializers.BooleanField(default=True)
    # The disposals of these days, both included. Without them, there are none in the report.
    disposed_from = serializers.DateField(required=False)
    disposed_to = serializers.DateField(required=False)
    notes = serializers.BooleanField(default=False)
    recipients = serializers.BooleanField(default=False)

    def validate(self, attrs):
        first, last = attrs.get("disposed_from"), attrs.get("disposed_to")
        if (first is None) != (last is None) or (first and first > last):
            raise serializers.ValidationError("Send the first and the last day of the disposals, in this order.")
        if attrs["file"] == "disposals" and first is None:
            raise serializers.ValidationError("Send the days of the disposals.")
        attrs["period"] = None if first is None else (first, last)
        return attrs

    def validate_area(self, uuid):
        if uuid is None:
            return None
        area = InventoryEntry.objects.filter(
            pk=uuid, inventory=self.context["inventory"], type="area", parent=None,
        ).first()
        if area is None:
            raise serializers.ValidationError("This area isn't in the inventory.")
        return area


class ExportSerializer(serializers.Serializer):
    """Which purchases to export, from the address."""

    file = serializers.ChoiceField(choices=("csv", "zip"))
    # Of the purchase, both included. Without them, everything is exported.
    first = serializers.DateField(required=False)
    last = serializers.DateField(required=False)
    cancelled = serializers.BooleanField(default=False)

    def validate(self, attrs):
        first, last = attrs.get("first"), attrs.get("last")
        if (first is None) != (last is None) or (first and first > last):
            raise serializers.ValidationError("Send the first and the last day, in this order.")
        attrs["period"] = None if first is None else (first, last)
        return attrs


class DisposalSerializer(serializers.ModelSerializer):
    """What can be entered about a disposal, and changed later."""

    received_currency = serializers.RegexField(CURRENCY_PATTERN, required=False)

    class Meta:
        model = Disposal
        fields = ("reason", "disposed_on", "recipient", "received", "received_currency", "note")


class NewDisposalSerializer(DisposalSerializer):
    entry = serializers.UUIDField()
    # Whether the pieces are still counted in the stock.
    remove_stock = serializers.BooleanField(default=True)
    pieces = serializers.ListField(child=serializers.UUIDField(), max_length=MAX_PIECES_PER_REQUEST, default=list)

    class Meta(DisposalSerializer.Meta):
        fields = (*DisposalSerializer.Meta.fields, "entry", "quantity", "remove_stock", "pieces")


class ReceiptSerializer(serializers.ModelSerializer):
    class Meta:
        model = Receipt
        fields = ("file", "link")

    def validate(self, attrs):
        if bool(attrs.get("file")) == bool(attrs.get("link")):
            raise serializers.ValidationError("Send either a file or a link.")
        return attrs


def access_data(user, inventory, settings, images=None):
    """What the user may do, and for the owner also what the others may do. Nothing else is for everybody.

    images: the ProfileImages of the request, needed where the members are used.
    """
    level = level_of(user, settings)
    data = {
        "inventory": str(inventory.pk),
        "set_up": settings is not None,
        "can_see": level >= Level.SEE,
        "can_record": level >= Level.RECORD,
        "is_owner": level == Level.OWNER,
        "can_take_over": can_take_over(user, settings),
        "can_name_owner": can_name_owner(user, settings),
    }
    if level >= Level.SEE:
        data["currency"] = settings.currency
        data["kind"] = settings.kind
        # Also true for a private inventory that was commercial before.
        data["has_changes"] = keeps_changes(inventory.pk)
    if level == Level.OWNER:
        data["all_members"] = settings.all_members
        data["members"] = [
            {
                "uuid": str(row.user.uuid), "name": row.user.name or row.user.username, "access": row.access,
                "image": images.address(row.user.pk) if images else None,
            }
            for row in member_rows(settings)
        ]
    return data


def _money(value):
    return None if value is None else f"{value:.2f}"


def receipt_data(receipt):
    return {
        "uuid": str(receipt.uuid), "link": receipt.link or None, "created_at": receipt.created_at,
        "replaced": receipt.replaced_at is not None,
    }


def _commercial_data(row, names):
    """The values that only commercial inventories show."""
    data = {}
    for name in names:
        value = getattr(row, name)
        data[name] = _money(value) if isinstance(value, Decimal) else value
    return data


def return_data(returned):
    return {
        "id": returned.pk,
        "quantity": returned.quantity,
        "refund": _money(returned.refund),
        "returned_on": returned.returned_on,
        "stock_removed": returned.stock_removed,
        "note": returned.note,
    }


def piece_data(purchased, entry):
    """A piece that was bought. entry is its article if that is still in the inventory of the purchase.

    Only then the piece itself is read. Somewhere else, its number and whether it is gone belong to other members.
    """
    piece = purchased.piece if entry is not None else None
    named = piece or purchased
    return {
        "id": purchased.pk,
        "piece": str(piece.pk) if piece else None,
        "serial_number": named.serial_number,
        "note": named.note,
        "gone": piece.gone_at is not None if piece else None,
        "returned": purchased.returned_id,
        # Null if it is the one of the line.
        "warranty_until": purchased.warranty_until,
    }


def line_data(purchase, commercial=False):
    """The lines of a purchase with their share of postage and discount, always of what was paid, with the tax."""
    lines = list(purchase.lines.all())
    shares = exact_shares(
        [line.amount for line in lines], [line.quantity for line in lines], purchase.postage, purchase.discount,
    )
    result = []
    for line, share, rounded in zip(lines, shares, rounded_shares(shares), strict=True):
        entry = line.current_entry
        returns = list(line.returns.all())
        refunds, left = sum(row.refund for row in returns), line.quantity - sum(row.quantity for row in returns)
        result.append({
            "id": line.pk,
            "entry": str(entry.pk) if entry else None,
            "entry_name": entry.name if entry else line.entry_name,
            # The article still exists, but in an inventory with other members.
            "moved": entry is None and line.entry_id is not None,
            "entry_created": line.entry_created,
            "quantity": line.quantity,
            "stock": entry.quantity if entry else None,
            "stock_added": line.stock_added,
            "amount": _money(line.amount),
            "share": _money(rounded),
            # Of the pieces that are left, after refunds.
            "price_per_piece": _money(price_per_piece(share, refunds, left)),
            "left": left,
            "warranty_until": line.warranty_until,
            "pieces": [piece_data(purchased, entry) for purchased in line.pieces.all()],
            "returns": [return_data(row) for row in returns],
            **(_commercial_data(line, COMMERCIAL_LINE_FIELDS) if commercial else {}),
        })
    return result


def purchase_data(purchase, commercial=False):
    amounts = [line.amount for line in purchase.lines.all()]
    return {
        "uuid": str(purchase.pk),
        "inventory": str(purchase.inventory_id),
        "shop": purchase.shop,
        "purchased_on": purchase.purchased_on,
        "order_number": purchase.order_number,
        "currency": purchase.currency,
        "postage": _money(purchase.postage),
        "discount": _money(purchase.discount),
        "note": purchase.note,
        # Null if a price is unknown. Postage and discount aren't split among the lines then.
        "total": _money(total(amounts, purchase.postage, purchase.discount)),
        "lines": line_data(purchase, commercial),
        "receipts": [receipt_data(receipt) for receipt in purchase.receipts.all()],
        # Also in a private inventory that was commercial before, or nobody would know why the purchase doesn't count.
        "cancelled": None if purchase.cancelled_at is None else {
            "at": purchase.cancelled_at, "reason": purchase.cancel_reason,
        },
        **(_commercial_data(purchase, COMMERCIAL_FIELDS) if commercial else {}),
    }


def change_data(change):
    return {
        "id": change.pk,
        # Null for a deleted purchase and for the inventory itself.
        "purchase": str(change.purchase_id) if change.purchase_id else None,
        "shop": change.shop,
        "purchased_on": change.purchased_on,
        "action": change.action,
        "user": change.user_name,
        "created_at": change.created_at,
        "values": change.values,
    }


def disposal_data(disposal):
    entry = disposal.current_entry
    return {
        "id": disposal.pk,
        "entry": str(entry.pk) if entry else None,
        "entry_name": entry.name if entry else disposal.entry_name,
        # Of the article now, for pages that show it.
        "stock": entry.quantity if entry else None,
        "place": disposal.place,
        "quantity": disposal.quantity,
        "reason": disposal.reason,
        "disposed_on": disposal.disposed_on,
        "recipient": disposal.recipient,
        "received": _money(disposal.received),
        "received_currency": disposal.received_currency,
        "note": disposal.note,
        "stock_removed": disposal.stock_removed,
        "purchase": [{"currency": currency, "amount": amount} for currency, amount in disposal.amounts.items()],
        "notes": disposal.notes,
        "replacement": None if disposal.replacement is None else {
            "currency": disposal.replacement_currency, "amount": _money(disposal.replacement),
        },
        "pieces": [
            {"serial_number": piece.serial_number, "note": piece.note} for piece in disposal.pieces.all()
        ],
    }


def pieces_in_stock(entry_ids):
    """The recorded pieces that could leave the stock, by the id of their article."""
    result = {}
    for piece in Piece.objects.filter(entry__in=entry_ids, gone_at=None):
        result.setdefault(str(piece.entry_id), []).append(
            {"uuid": str(piece.pk), "serial_number": piece.serial_number, "note": piece.note},
        )
    return result


def _field_values(entry, key):
    """The values of the article's own fields with this key, which every member sees. The one of its category wins.

    A value in the field of a former category can still be there, but the article page doesn't show it.
    """
    values = ArticleFieldValue.objects.filter(
        Q(field__category=None) | Q(field__category=entry.category_id), entry=entry, field__key=key,
    ).order_by(F("field__category").asc(nulls_last=True))
    return values.values_list("value", flat=True)


def date_in_article(entry):
    """The date the article was bought according to its own field."""
    for value in _field_values(entry, DATE_FIELD_KEY):
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            try:
                return date.fromisoformat(value)
            except ValueError:
                continue
    return None


def warranty_in_article(entry):
    """How many months of warranty the article has according to its own field."""
    for value in _field_values(entry, WARRANTY_FIELD_KEY):
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,4}", value.strip()):
            value = int(value)
        if isinstance(value, int | float) and not isinstance(value, bool) and 0 < value <= 1200 and value == int(value):
            return int(value)
    return None


def add_months(day, months):
    """The same day some months later, or the last day of a shorter month. None beyond the year 9999."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    if year > 9999:
        return None
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def entry_data(entry, purchases):
    """What the card of an article shows: its lines, each with what is needed from the purchase, and its pieces.

    The latest purchase comes first. It is the one that counts for a piece that was bought several times.
    """
    article_date = date_in_article(entry)
    dates = {purchase.purchased_on for purchase in purchases if purchase.purchased_on}
    months = warranty_in_article(entry)
    warranties = {
        (purchase.purchased_on, line.warranty_until)
        for purchase in purchases if purchase.purchased_on
        for line in purchase.lines.all() if line.entry_id == entry.pk and line.warranty_until
    }
    lines = [
        {
            **line,
            "purchase": str(purchase.pk),
            "shop": purchase.shop,
            "purchased_on": purchase.purchased_on,
            "currency": purchase.currency,
            "total": _money(total([row.amount for row in purchase.lines.all()], purchase.postage, purchase.discount)),
        }
        for purchase in purchases
        for line in line_data(purchase)
        if line["entry"] == str(entry.pk)
    ]
    bought = set()
    for line in lines:
        for piece in line["pieces"]:
            # Deleted pieces have no id any more, so nobody can tell whether two of them were the same.
            piece["bought_again"] = piece["piece"] is not None and piece["piece"] in bought
            bought.add(piece["piece"])
    field_numbers = field_serial_numbers(entry)
    disposals = list(entry.disposals.filter(inventory=entry.inventory_id).select_related("entry").prefetch_related("pieces"))
    disposed = {piece.piece_id for disposal in disposals for piece in disposal.pieces.all()}
    pieces = list(entry.pieces.all())
    gone = [piece.pk for piece in pieces if piece.gone_at is not None]
    returned, sold = returned_pieces(gone), sold_pieces(gone)
    return {
        "name": entry.name,
        "quantity": entry.quantity,
        "article_date": article_date,
        # The purchase counts, but somebody may want to correct one of the two.
        "date_differs": bool(article_date and dates and article_date not in dates),
        "article_warranty_months": months,
        "warranty_differs": bool(
            months and warranties and all(add_months(day, months) != until for day, until in warranties)
        ),
        "lines": lines,
        "disposals": [disposal_data(disposal) for disposal in disposals],
        # For the form: which recorded pieces there are to choose from, and the number the first piece takes over.
        "field_serial_number": field_numbers[0].serial_number if field_numbers else None,
        "pieces": [
            {
                "uuid": str(piece.pk), "serial_number": piece.serial_number, "note": piece.note,
                "gone": piece.gone_at is not None, "purchased": str(piece.pk) in bought,
                "disposed": piece.gone_at is not None and piece.pk in disposed,
                "returned": piece.pk in returned, "sold": piece.pk in sold,
            }
            for piece in pieces
        ],
    }
