import re
from datetime import date
from typing import ClassVar

from django.db.models import F, Q
from rest_framework import serializers

from inventory.models import ArticleFieldValue

from .access import Level, can_name_owner, can_take_over, level_of, member_rows
from .costs import exact_shares, price_per_piece, rounded_shares, total
from .models import (
    CURRENCY_PATTERN,
    MAX_PIECES,
    MemberAccess,
    Purchase,
    PurchaseReturn,
    Receipt,
)

MAX_LINES = 200
# The core's own field for the date an article was bought (inventory/category_defaults.py).
DATE_FIELD_KEY = "purchase_date"


class SetUpSerializer(serializers.Serializer):
    currency = serializers.RegexField(CURRENCY_PATTERN)


class MemberAccessSerializer(serializers.Serializer):
    user = serializers.UUIDField()
    access = serializers.ChoiceField(choices=MemberAccess.choices)


class SettingsSerializer(serializers.Serializer):
    """What the owner can change. members only holds the members whose access changes."""

    currency = serializers.RegexField(CURRENCY_PATTERN, required=False)
    all_members = serializers.ChoiceField(choices=MemberAccess.choices, required=False)
    members = MemberAccessSerializer(many=True, required=False)


class NewOwnerSerializer(serializers.Serializer):
    user = serializers.UUIDField()


class PurchaseFieldsSerializer(serializers.ModelSerializer):
    """What is on the receipt apart from the lines."""

    currency = serializers.RegexField(CURRENCY_PATTERN, required=False)

    class Meta:
        model = Purchase
        fields = ("shop", "purchased_on", "order_number", "currency", "postage", "discount", "note")


class AmountField(serializers.DecimalField):
    """The price of a whole line. Null means unknown and has to be said, so a forgotten price isn't taken for one."""

    def __init__(self, **kwargs):
        super().__init__(max_digits=10, decimal_places=2, min_value=0, allow_null=True, **kwargs)


class NewArticleSerializer(serializers.Serializer):
    """The start of a new article. The core's serializer checks the values when it is created."""

    name = serializers.CharField(max_length=255)
    parent = serializers.UUIDField(allow_null=True, default=None)
    category = serializers.UUIDField(allow_null=True, default=None)


class NewLineSerializer(serializers.Serializer):
    """new creates an article, stock adds pieces to one, document leaves its quantity as it is."""

    kind = serializers.ChoiceField(choices=("new", "stock", "document"))
    entry = serializers.UUIDField(required=False)
    article = NewArticleSerializer(required=False)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_PIECES)
    amount = AmountField()

    def validate(self, attrs):
        needed, other = ("article", "entry") if attrs["kind"] == "new" else ("entry", "article")
        if needed not in attrs:
            raise serializers.ValidationError({needed: "This field is required for this kind of line."})
        if other in attrs:
            raise serializers.ValidationError({other: "This field is not allowed for this kind of line."})
        return attrs


class LineAmountSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    amount = AmountField()


class NewPurchaseSerializer(PurchaseFieldsSerializer):
    lines = NewLineSerializer(many=True, allow_empty=False, max_length=MAX_LINES)

    class Meta(PurchaseFieldsSerializer.Meta):
        fields = (*PurchaseFieldsSerializer.Meta.fields, "lines")


class ChangedPurchaseSerializer(PurchaseFieldsSerializer):
    """What isn't sent stays. Lines keep their article and quantity, only their price can change.

    Not partial=True: that would also let a line without its price through.
    """

    lines = LineAmountSerializer(many=True, required=False, max_length=MAX_LINES)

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

    class Meta:
        model = PurchaseReturn
        fields = ("quantity", "refund", "returned_on", "note", "remove_stock")


class ReceiptSerializer(serializers.ModelSerializer):
    class Meta:
        model = Receipt
        fields = ("file", "link")

    def validate(self, attrs):
        if bool(attrs.get("file")) == bool(attrs.get("link")):
            raise serializers.ValidationError("Send either a file or a link.")
        return attrs


def access_data(user, inventory, settings):
    """What the user may do, and for the owner also what the others may do. Nothing else is for everybody."""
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
    if level == Level.OWNER:
        data["all_members"] = settings.all_members
        data["members"] = [
            {"uuid": str(row.user.uuid), "name": row.user.name or row.user.username, "access": row.access}
            for row in member_rows(settings)
        ]
    return data


def _money(value):
    return None if value is None else f"{value:.2f}"


def receipt_data(receipt):
    return {"uuid": str(receipt.uuid), "link": receipt.link or None, "created_at": receipt.created_at}


def return_data(returned):
    return {
        "id": returned.pk,
        "quantity": returned.quantity,
        "refund": _money(returned.refund),
        "returned_on": returned.returned_on,
        "stock_removed": returned.stock_removed,
        "note": returned.note,
    }


def line_data(purchase):
    """The lines of a purchase with their share of postage and discount."""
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
            "returns": [return_data(row) for row in returns],
        })
    return result


def purchase_data(purchase):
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
        "lines": line_data(purchase),
        "receipts": [receipt_data(receipt) for receipt in purchase.receipts.all()],
    }


def date_in_article(entry):
    """The date in the article's own field, which every member sees. The one of its category wins.

    A value in the field of a former category can still be there, but the article page doesn't show it.
    """
    values = ArticleFieldValue.objects.filter(
        Q(field__category=None) | Q(field__category=entry.category_id), entry=entry, field__key=DATE_FIELD_KEY,
    ).order_by(F("field__category").asc(nulls_last=True))
    for value in values.values_list("value", flat=True):
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            try:
                return date.fromisoformat(value)
            except ValueError:
                continue
    return None


def entry_data(entry, purchases):
    """What the card of an article shows: its lines, each with what is needed from the purchase."""
    article_date = date_in_article(entry)
    dates = {purchase.purchased_on for purchase in purchases if purchase.purchased_on}
    return {
        "name": entry.name,
        "quantity": entry.quantity,
        "article_date": article_date,
        # The purchase counts, but somebody may want to correct one of the two.
        "date_differs": bool(article_date and dates and article_date not in dates),
        "lines": [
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
        ],
    }
