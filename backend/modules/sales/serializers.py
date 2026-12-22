from rest_framework import serializers

from inventory.serializers import ProtectedImageField

from .models import CURRENCY_PATTERN, Hold, Offer, Sale, StockMode
from .stock import sellable_pieces


class SalesSettingsSerializer(serializers.Serializer):
    # Not blank: once there are prices, they need a currency.
    currency = serializers.RegexField(CURRENCY_PATTERN)


class HoldSerializer(serializers.ModelSerializer):
    held_by = serializers.CharField(source="created_by.username", default="", read_only=True)

    class Meta:
        model = Hold
        fields = ("id", "quantity", "note", "held_by", "created_at")


class OfferSerializer(serializers.ModelSerializer):
    pieces_for_sale = serializers.IntegerField(read_only=True)
    # Fewer than for sale while pieces are held, lent out or reserved.
    sellable_pieces = serializers.SerializerMethodField()
    holds = HoldSerializer(many=True, read_only=True)

    class Meta:
        model = Offer
        fields = (
            "price", "negotiable", "note", "stock_mode", "stock_number", "pieces_for_sale", "sellable_pieces", "holds",
            "ended_at", "created_at",
        )
        read_only_fields = ("ended_at", "created_at")

    def get_sellable_pieces(self, offer):
        return sellable_pieces(offer)

    def validate(self, attrs):
        # PUT replaces the offer, so what is missing gets its default.
        attrs = {
            "price": None, "negotiable": False, "note": "", "stock_mode": StockMode.KEEP, "stock_number": 0, **attrs,
        }
        if attrs["stock_mode"] == StockMode.FIXED and attrs["stock_number"] < 1:
            raise serializers.ValidationError({"stock_number": "At least one piece has to be for sale."})
        # Without a price, or for free, there is nothing to negotiate.
        attrs["negotiable"] = bool(attrs["negotiable"] and attrs["price"])
        return attrs


class ListedOfferSerializer(OfferSerializer):
    """An offer together with its article."""

    entry = serializers.UUIDField(source="entry_id", read_only=True)
    entry_name = serializers.CharField(source="entry.name", read_only=True)
    image = ProtectedImageField(source="entry.image", read_only=True)
    quantity = serializers.IntegerField(source="entry.quantity", read_only=True)

    class Meta(OfferSerializer.Meta):
        fields = ("entry", "entry_name", "image", "quantity", *OfferSerializer.Meta.fields)


class NewSaleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Sale
        fields = ("quantity", "price")


class SaleSerializer(serializers.ModelSerializer):
    can_restore = serializers.BooleanField(read_only=True)

    class Meta:
        model = Sale
        fields = ("id", "entry", "entry_name", "quantity", "price", "currency", "sold_at", "can_restore")
        read_only_fields = fields
