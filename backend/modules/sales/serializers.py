from rest_framework import serializers

from account_auth.profile_images import images_in
from inventory.models import Piece
from inventory.present import RecordedEntryField
from inventory.serializers import ProtectedImageField
from modules.public_filters import PublicFiltersValidationMixin, filter_choices

from .costs import difference, total_cost
from .models import (
    CURRENCY_PATTERN,
    Hold,
    KitOffer,
    Offer,
    Sale,
    SaleItem,
    SalePiece,
    SalesSettings,
    StockMode,
)
from .pieces import held_for_buyers, sellable
from .public import linkable_collections, offered_entries


class SalesSettingsSerializer(PublicFiltersValidationMixin, serializers.ModelSerializer):
    # Not blank: once there are prices, they need a currency.
    currency = serializers.RegexField(CURRENCY_PATTERN)

    class Meta:
        model = SalesSettings
        fields = (
            "currency", "description", "members_offer", "requests_enabled", "members_decide", "request_retention_days",
            "count_views", "show_manufacturer", "public_categories", "public_tags",
        )

    def to_representation(self, sales):
        data = super().to_representation(sales)
        permissions = sales.permissions(self.context["request"].user)
        works = sales.is_publicly_visible()
        owner = sales.owner if sales.current_owner_id() is not None else None
        return data | {
            "owner": {
                "uuid": str(owner.uuid), "name": owner.name or owner.username, "image": images_in(self.context).address(owner.pk),
            } if owner else None,
            "is_public": works,
            # For every member while it works, otherwise only for the owner.
            "public_token": sales.public_token if works or permissions["is_owner"] else None,
            "has_public_link": sales.public_token is not None,
            # Those the page can be narrowed down to with a link.
            "collections": linkable_collections(sales) if works else [],
            "filter_choices": filter_choices(sales.inventory_id, offered_entries(sales.inventory_id)) if permissions["is_owner"] else None,
            "permissions": permissions,
        }


class HoldSerializer(serializers.ModelSerializer):
    held_by = serializers.CharField(source="created_by.username", default="", read_only=True)
    # Accepted for a buyer who asked for it. Who that is only stands in the request.
    is_requested = serializers.SerializerMethodField()

    class Meta:
        model = Hold
        fields = ("id", "quantity", "note", "held_by", "is_requested", "created_at")

    def get_is_requested(self, held):
        return hasattr(held, "request_item")


def with_price_defaults(attrs):
    """PUT replaces an offer, so what is missing gets its default."""
    attrs = {"price": None, "negotiable": False, "note": "", **attrs}
    # Without a price, or for free, there is nothing to negotiate.
    attrs["negotiable"] = bool(attrs["negotiable"] and attrs["price"])
    return attrs


class OfferSerializer(serializers.ModelSerializer):
    """For members only: the holds have notes and names."""

    pieces_for_sale = serializers.IntegerField(read_only=True)
    # On their own or in kits. Can be more than are for sale.
    held_pieces = serializers.SerializerMethodField()
    unheld_pieces = serializers.SerializerMethodField()
    # Fewer than for sale while pieces are held, lent out or reserved.
    sellable_pieces = serializers.SerializerMethodField()
    holds = HoldSerializer(many=True, read_only=True)

    class Meta:
        model = Offer
        fields = (
            "price", "negotiable", "note", "stock_mode", "stock_number", "only_in_kits", "pieces_for_sale", "held_pieces",
            "unheld_pieces", "sellable_pieces", "holds", "ended_at", "created_at",
        )
        read_only_fields = ("ended_at", "created_at")

    def _held(self, offer):
        # A list of offers asks once for all of them.
        held = self.context["held"] if "held" in self.context else held_for_buyers([offer.pk])
        return held.get(offer.pk, 0)

    def get_held_pieces(self, offer):
        return self._held(offer)

    def get_unheld_pieces(self, offer):
        return max(offer.pieces_for_sale() - self._held(offer), 0)

    def get_sellable_pieces(self, offer):
        return sellable(offer.entry, self.get_unheld_pieces(offer), self.context.get("free"))

    def validate(self, attrs):
        attrs = {"stock_mode": StockMode.KEEP, "stock_number": 0, "only_in_kits": False, **with_price_defaults(attrs)}
        if attrs["stock_mode"] == StockMode.FIXED and attrs["stock_number"] < 1:
            raise serializers.ValidationError({"stock_number": "At least one piece has to be for sale."})
        return attrs


class ListedOfferSerializer(OfferSerializer):
    """An offer together with its article."""

    entry = serializers.UUIDField(source="entry_id", read_only=True)
    entry_name = serializers.CharField(source="entry.name", read_only=True)
    image = ProtectedImageField(source="entry.image", read_only=True)
    quantity = serializers.IntegerField(source="entry.quantity", read_only=True)
    kits = serializers.SerializerMethodField()
    # For the filters, whether visitors may know them or not.
    manufacturer = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    tags = serializers.SerializerMethodField()

    class Meta(OfferSerializer.Meta):
        fields = (
            "entry", "entry_name", "image", "quantity", "kits", "manufacturer", "category", "tags",
            *OfferSerializer.Meta.fields,
        )

    def get_kits(self, offer):
        return EntryKitSerializer(self.context["kits"].get(offer.pk, []), many=True).data

    def get_manufacturer(self, offer):
        return self.context["manufacturers"].get(offer.pk)

    def get_category(self, offer):
        return self.context["categories"].get(offer.entry.category_id)

    def get_tags(self, offer):
        return self.context["tags"].get(offer.pk, [])


class EntryKitSerializer(serializers.Serializer):
    """A kit an article is in."""

    id = serializers.IntegerField(source="pk")
    name = serializers.CharField()
    is_offered = serializers.BooleanField()


class KitOfferSerializer(serializers.ModelSerializer):
    """The offer of a kit, with the numbers of kits under the names an article has for its pieces."""

    pieces_for_sale = serializers.IntegerField(source="stock.for_sale", read_only=True)
    held_pieces = serializers.SerializerMethodField()
    sellable_pieces = serializers.IntegerField(source="stock.sellable", read_only=True)
    # Not held on their own or in other kits.
    unheld_pieces = serializers.IntegerField(source="stock.unheld", read_only=True)
    holds = HoldSerializer(many=True, read_only=True)

    class Meta:
        model = KitOffer
        fields = (
            "price", "negotiable", "note", "pieces_for_sale", "held_pieces", "unheld_pieces", "sellable_pieces", "holds",
            "ended_at", "created_at",
        )
        read_only_fields = ("ended_at", "created_at")

    def get_held_pieces(self, offer):
        return sum(hold.quantity for hold in offer.holds.all())

    def validate(self, attrs):
        return with_price_defaults(attrs)


class KitItemSerializer(serializers.Serializer):
    entry = serializers.UUIDField(source="entry.pk")
    entry_name = serializers.CharField(source="entry.name")
    quantity = serializers.IntegerField()


class ListedKitSerializer(serializers.Serializer):
    """A kit of the inventory, offered or not."""

    id = serializers.IntegerField(source="pk")
    name = serializers.CharField()
    exists = serializers.BooleanField()
    has_box = serializers.BooleanField()
    items = KitItemSerializer(source="lines", many=True)
    short = serializers.ListField(child=serializers.CharField())
    offer = KitOfferSerializer()


class NewSaleSerializer(serializers.ModelSerializer):
    # The recorded ones among what is sold. The others aren't recorded, or nobody knows which ones they were.
    pieces = serializers.ListField(child=serializers.UUIDField(), required=False)

    class Meta:
        model = Sale
        fields = ("quantity", "price", "pieces")


class CostQuestionSerializer(NewSaleSerializer):
    """A sale that isn't recorded yet, before there is a price."""

    class Meta(NewSaleSerializer.Meta):
        fields = ("quantity", "pieces")


class ChoosablePieceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Piece
        fields = ("uuid", "serial_number", "note")


class RecordedPiecesSerializer(serializers.Serializer):
    """See recorded_pieces()."""

    entry = serializers.UUIDField()
    entry_name = serializers.CharField()
    quantity = serializers.IntegerField()
    pieces = ChoosablePieceSerializer(many=True)


class SalePieceSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalePiece
        fields = ("serial_number", "note")


def _money(value):
    return None if value is None else f"{value:.2f}"


def cost_data(cost):
    """A Cost for whoever may see it."""
    return {"cost": _money(cost.amount), "cost_currency": cost.currency, "cost_basis": cost.basis}


class ArticleCostSerializer(serializers.Serializer):
    """See costs_to_sell()."""

    def to_representation(self, found):
        entry, quantity, cost = found
        prices = cost.prices and {
            "currency": cost.prices.currency,
            **{name: _money(getattr(cost.prices, name)) for name in ("average", "lowest", "highest", "last")},
            "known": cost.prices.known,
            "bought": cost.prices.bought,
        }
        return {
            "entry": str(entry.pk), "entry_name": entry.name, "quantity": quantity, **cost_data(cost),
            "own": cost.own, "prices": prices, "without_shares": cost.without_shares,
        }


class SaleItemSerializer(serializers.ModelSerializer):
    entry = RecordedEntryField()
    pieces = SalePieceSerializer(many=True, read_only=True)

    class Meta:
        model = SaleItem
        fields = ("entry", "entry_name", "quantity", "pieces")


class SaleSerializer(serializers.ModelSerializer):
    """For members only: buyers never see which piece they got.

    What it had cost is only there with can_see_costs in the context, see may_see_costs().
    """

    entry = RecordedEntryField()
    can_restore = serializers.BooleanField(read_only=True)
    # Only of kits.
    items = SaleItemSerializer(many=True, read_only=True)
    # The recorded ones. Those of a kit are in its items.
    pieces = serializers.SerializerMethodField()

    class Meta:
        model = Sale
        fields = (
            "id", "entry", "kit_id", "entry_name", "quantity", "price", "currency", "sold_at", "can_restore", "items",
            "pieces",
        )
        read_only_fields = fields

    def to_representation(self, sale):
        data = super().to_representation(sale)
        if self.context.get("can_see_costs") is True:
            cost = total_cost(sale)
            data |= {**cost_data(cost), "difference": _money(difference(sale, cost))}
        return data

    def get_pieces(self, sale):
        return SalePieceSerializer([piece for piece in sale.pieces.all() if piece.item_id is None], many=True).data
