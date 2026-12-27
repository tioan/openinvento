from typing import ClassVar

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import READ_EDIT, InventoryAccessMixin, publishing_action
from inventory.models import InventoryEntry
from inventory.pieces import locked_entries
from inventory.present import require_present
from modules import lending
from modules.public_filters import all_values
from modules.public_links import TakeOverSerializer, TransferSerializer
from openinvento.api_errors import ApiError, api_error

from .costs import may_see_costs, total
from .kits import kits_by_entry, listed_kits
from .models import Hold, KitOffer, Offer, Sale, SalesSettings
from .pieces import free_now, held_for_buyers
from .public import offered_entries
from .purchase_requests import require_can_decide
from .serializers import (
    ArticleCostSerializer,
    CostQuestionSerializer,
    EntryKitSerializer,
    HoldSerializer,
    KitOfferSerializer,
    ListedKitSerializer,
    ListedOfferSerializer,
    NewSaleSerializer,
    OfferSerializer,
    RecordedPiecesSerializer,
    SaleSerializer,
    SalesSettingsSerializer,
    cost_data,
)
from .stock import (
    calculate_costs_again,
    costs_to_sell,
    hold,
    hold_kit,
    locked_kit_offer,
    recorded_to_sell,
    require_currency,
    sell,
    sell_kit,
    settings_of,
    undo,
)
from .view_counts import delete_views, view_totals

# How the members work with it. The currency is needed for the first price, long before anything is public.
NOT_PUBLIC = ("currency", "members_offer", "members_decide", "request_retention_days", "count_views")


class SalesView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """Every member of an inventory sees its offers and sales.

    Who may change them depends on their role and on SalesSettings.
    """

    api_key_scope = READ_WRITE
    required_action = READ_EDIT
    permission_classes = (IsAuthenticated,)

    def require_can_offer(self, inventory):
        if not settings_of(inventory).permissions(self.request.user)["can_offer"]:
            raise api_error(ApiError.SALES_MEMBERS_CANT_OFFER)

    def sale_data(self, sales, inventory, **kwargs):
        """One sale of an inventory or, with many=True, several. What they had cost isn't for every member."""
        context = {"request": self.request, "can_see_costs": may_see_costs(self.request, inventory)}
        return SaleSerializer(sales, context=context, **kwargs).data

    def respond_with_costs(self, offer, held=None):
        """What would be saved as the cost if the offer, or what is held of it, was sold now, if the user may see it."""
        serializer = CostQuestionSerializer(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        if offer is None or not may_see_costs(self.request, offer.inventory):
            return Response({"can_see": False})
        found = costs_to_sell(offer, held=held, **serializer.validated_data)
        return Response({
            "can_see": True,
            **cost_data(total([cost for _, _, cost in found])),
            "items": ArticleCostSerializer(found, many=True).data,
        })

    def get_article(self, entry_uuid):
        entry = self.require_role(
            get_object_or_404(InventoryEntry.with_archived, uuid=entry_uuid, inventory__in=self.get_accessible_inventories()),
        )
        if entry.type != "article":
            raise api_error(ApiError.SALES_ARTICLES_ONLY)
        if self.request.method in ("POST", "PUT"):
            # What was offered of it can still be read and taken off sale.
            require_present(entry)
        return entry


class SettingsView(SalesView):
    """The currency of an inventory's prices, and its public page.

    PATCH changes the settings. Another currency leaves the numbers as they are.
    """

    def respond_with(self, inventory):
        return Response(SalesSettingsSerializer(settings_of(inventory), context={"request": self.request}).data)

    def get_managed(self, inventory_uuid):
        """The inventory and its saved settings, if the user may change them."""
        inventory = self.get_inventory(self.request, inventory_uuid)
        sales, _ = SalesSettings.objects.get_or_create(inventory=inventory)
        if not sales.permissions(self.request.user)["can_manage"]:
            raise api_error(ApiError.SALES_OWNER_ONLY)
        return inventory, sales

    def get(self, request, inventory_uuid):
        return self.respond_with(self.get_inventory(self.request, inventory_uuid))

    def patch(self, request, inventory_uuid):
        inventory, sales = self.get_managed(inventory_uuid)
        self.require_role(inventory, publishing_action(request.data, NOT_PUBLIC))
        serializer = SalesSettingsSerializer(sales, data=request.data, partial=True, context={"request": request})
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("requests_enabled") and not sales.requests_enabled:
            if not sales.is_publicly_visible():
                raise api_error(ApiError.SALES_REQUESTS_UNAVAILABLE)
            # Visitors name amounts.
            if not serializer.validated_data.get("currency", sales.currency):
                raise api_error(ApiError.SALES_CURRENCY_REQUIRED)
        # Only what was sent: a full save could undo what someone else changes at the same moment.
        changes = dict(serializer.validated_data)
        lists = {field: changes.pop(field) for field in ("public_categories", "public_tags") if field in changes}
        for field, value in changes.items():
            setattr(sales, field, value)
        with transaction.atomic():
            sales.save(update_fields=(*changes, "updated_at"))
            for field, value in lists.items():
                getattr(sales, field).set(value)
        return self.respond_with(inventory)


class PublicLinkView(SettingsView):
    """PUT makes the sales page public, DELETE private again. The link stays the same.

    Whoever makes it public first is its owner from then on.
    """

    http_method_names = ("put", "delete", "options")
    required_action: ClassVar[dict[str, str]] = {"PUT": "publish", "DELETE": "edit"}

    def put(self, request, inventory_uuid):
        inventory, sales = self.get_managed(inventory_uuid)
        if not sales.had_owner():
            # Only one of two people who do this at the same moment.
            SalesSettings.objects.filter(pk=sales.pk, owner=None, public_token=None).update(owner=request.user)
            _, sales = self.get_managed(inventory_uuid)
        sales.set_public(True)
        return self.respond_with(inventory)

    def delete(self, request, inventory_uuid):
        inventory, sales = self.get_managed(inventory_uuid)
        sales.set_public(False)
        return self.respond_with(inventory)


class OwnerView(SettingsView):
    """For the owner of a page, which there has to be already."""

    http_method_names = ("post", "options")

    def get_owned(self, inventory_uuid):
        inventory, sales = self.get_managed(inventory_uuid)
        if not sales.permissions(self.request.user)["is_owner"]:
            raise api_error(ApiError.SALES_OWNER_ONLY)
        return inventory, sales


class NewLinkView(OwnerView):
    """Replaces the public link; the old one stops working at once."""

    required_action = "publish"

    def post(self, request, inventory_uuid):
        inventory, sales = self.get_owned(inventory_uuid)
        sales.replace_link()
        return self.respond_with(inventory)


class TransferView(OwnerView):
    """Passes the page on to another member: {"owner": <user uuid>}."""

    def post(self, request, inventory_uuid):
        inventory, sales = self.get_owned(inventory_uuid)
        serializer = TransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not sales.transfer_to(serializer.validated_data["owner"]):
            raise api_error(ApiError.SALES_OWNER_NOT_MEMBER)
        return self.respond_with(inventory)


class TakeOverView(SettingsView):
    """Makes the user the owner of a page whose owner is gone, and the page private: {"keep_link": true}."""

    http_method_names = ("post", "options")

    def post(self, request, inventory_uuid):
        inventory = self.get_inventory(self.request, inventory_uuid)
        serializer = TakeOverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sales = settings_of(inventory)
        # Before the page was public for the first time, there is nothing to take over.
        can_take_over = sales.permissions(request.user)["can_take_over"]
        keep_link = serializer.validated_data["keep_link"]
        # The new owner has to allow requests again.
        if not can_take_over or not sales.take_over(request.user, keep_link, requests_enabled=False):
            raise api_error(ApiError.SALES_HAS_OWNER)
        return self.respond_with(inventory)


class ViewCountsView(SettingsView):
    """How often the public page was looked at. DELETE forgets it, for whoever manages the page."""

    http_method_names = ("get", "delete", "head", "options")
    required_action: ClassVar[dict[str, str]] = {"GET": "read", "DELETE": "publish"}

    def get(self, request, inventory_uuid):
        return Response(view_totals(self.get_inventory(self.request, inventory_uuid).pk))

    def delete(self, request, inventory_uuid):
        inventory, _ = self.get_managed(inventory_uuid)
        delete_views(inventory.pk)
        return Response(status=204)


class OfferListView(SalesView):
    """The articles of an inventory that are for sale, without those a sale has ended."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(self.request, inventory_uuid)
        offers = Offer.objects.current().filter(inventory=inventory, ended_at__isnull=True)
        offers = offers.select_related("entry").prefetch_related("holds__created_by", "holds__request_item")
        manufacturers, categories, tags = all_values(inventory.pk, offered_entries(inventory.pk))
        context = {
            "request": request,
            "manufacturers": manufacturers,
            "categories": categories,
            "tags": tags,
            "held": held_for_buyers([offer.pk for offer in offers]),
            "free": free_now(offer.entry for offer in offers),
            "kits": kits_by_entry(listed_kits(inventory.pk)),
        }
        return Response(ListedOfferSerializer(offers, many=True, context=context).data)


class SaleListView(SalesView):
    """What was sold from an inventory, the latest first."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(self.request, inventory_uuid)
        sales = Sale.objects.filter(inventory=inventory).select_related("entry")
        return Response(self.sale_data(sales.prefetch_related("items__entry", "items__pieces", "pieces"), inventory, many=True))


class EntryView(SalesView):
    """One article: GET reads its offer, PUT offers it or replaces the offer, DELETE takes it off sale."""

    def respond_with(self, entry):
        offer = Offer.objects.current().filter(entry=entry).select_related("entry").first()
        # On its own or in a kit. An article is in a sale only once, so nothing is found twice.
        last_sale = Sale.objects.filter(Q(entry=entry) | Q(items__entry=entry), inventory=entry.inventory_id).first()
        kits = kits_by_entry(listed_kits(entry.inventory_id)).get(entry.pk, [])
        sales = settings_of(entry.inventory)
        return Response({
            "inventory": str(entry.inventory_id),
            "currency": sales.currency,
            "is_public": sales.is_publicly_visible(),
            "can_offer": sales.permissions(self.request.user)["can_offer"],
            "quantity": entry.quantity,
            "offer": OfferSerializer(offer).data if offer else None,
            "last_sale": self.sale_data(last_sale, entry.inventory) if last_sale else None,
            "kits": EntryKitSerializer(kits, many=True).data,
        })

    def get(self, request, entry_uuid):
        return self.respond_with(self.get_article(entry_uuid))

    def put(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        self.require_can_offer(entry.inventory)
        serializer = OfferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        require_currency(entry.inventory_id, fields["price"])
        # Saving an offer that a sale has ended starts it again.
        fields = {**fields, "inventory": entry.inventory, "ended_at": None}
        # A sale at the same moment is recorded before or after it, not in between.
        with locked_entries([entry.pk]):
            # Of another inventory, whose members held them.
            Hold.objects.filter(offer=entry.pk).exclude(offer__inventory=entry.inventory).delete()
            Offer.objects.update_or_create(
                entry=entry, defaults=fields, create_defaults={**fields, "created_by": request.user},
            )
        return self.respond_with(entry)

    def delete(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        self.require_can_offer(entry.inventory)
        with locked_entries([entry.pk]):
            if Hold.objects.filter(offer=entry.pk, offer__inventory=entry.inventory).exists():
                raise api_error(ApiError.SALES_OFFER_HAS_HOLDS)
            Offer.objects.filter(entry=entry).delete()
        return Response(status=204)


class SellView(SalesView):
    """Pieces of an offered article were sold: {"quantity": 1, "price": "40.00", "pieces": [<uuid>]}, the price per piece.

    ``pieces`` are the recorded ones among them, if there are any. GET lists those to choose from.
    """

    required_action = "edit"

    def get(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        self.require_can_offer(entry.inventory)
        offer = Offer.objects.current().select_related("entry").filter(entry=entry).first()
        return Response(RecordedPiecesSerializer(recorded_to_sell(offer) if offer else [], many=True).data)

    def post(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        self.require_can_offer(entry.inventory)
        serializer = NewSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sale = sell(entry.pk, entry.inventory_id, request.user, **serializer.validated_data)
        return Response(self.sale_data(sale, entry.inventory), status=201)


class SellCostView(SalesView):
    """What pieces of an offered article had cost, before they are sold: the same data as for SellView without a price."""

    def post(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        self.require_can_offer(entry.inventory)
        return self.respond_with_costs(Offer.objects.current().select_related("entry").filter(entry=entry).first())


class HoldsView(SalesView):
    """Keep pieces of an offered article for a buyer: {"quantity": 1, "note": "For the neighbours"}."""

    def post(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        self.require_can_offer(entry.inventory)
        serializer = HoldSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        held = hold(entry.pk, entry.inventory_id, request.user, **serializer.validated_data)
        return Response(HoldSerializer(held).data, status=201)


class HoldView(SalesView):
    """DELETE releases held pieces or kits."""

    required_action = "edit"

    def get_hold(self, hold_id):
        inventories = self.get_accessible_inventories()
        single = Offer.objects.current().filter(inventory__in=inventories)
        held = get_object_or_404(
            Hold.objects.filter(Q(offer__in=single) | Q(kit_offer__inventory__in=inventories))
            .select_related("offer__inventory", "kit_offer__inventory", "request_item"),
            pk=hold_id,
        )
        inventory = self.require_role((held.offer or held.kit_offer).inventory)
        # The buyer was told who decides about the request.
        if hasattr(held, "request_item"):
            require_can_decide(inventory, self.request.user)
        else:
            self.require_can_offer(inventory)
        return held

    def delete(self, request, hold_id):
        self.get_hold(hold_id).delete()
        return Response(status=204)


class SellHoldView(HoldView):
    """What was held is sold, all or some of it, with the same data as SellView."""

    http_method_names = ("get", "post", "head", "options")

    def get(self, request, hold_id):
        held = self.get_hold(hold_id)
        return Response(RecordedPiecesSerializer(recorded_to_sell(held.offer or held.kit_offer, held), many=True).data)

    def post(self, request, hold_id):
        held = self.get_hold(hold_id)
        serializer = NewSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        offer, sell_it = (held.offer, sell) if held.offer else (held.kit_offer, sell_kit)
        sale = sell_it(offer.pk, offer.inventory_id, request.user, hold_id=hold_id, **serializer.validated_data)
        return Response(self.sale_data(sale, offer.inventory), status=201)


class SellHoldCostView(HoldView):
    """Like SellCostView, for what is held."""

    http_method_names = ("post", "options")

    def post(self, request, hold_id):
        held = self.get_hold(hold_id)
        return self.respond_with_costs(held.offer or held.kit_offer, held)


class KitListView(SalesView):
    """The kits of an inventory with their offers. Empty while no enabled module lends kits."""

    def get(self, request, inventory_uuid):
        return Response(ListedKitSerializer(listed_kits(self.get_inventory(self.request, inventory_uuid).pk), many=True).data)


class KitView(SalesView):
    """One kit: PUT offers it or replaces its offer, DELETE takes it off sale."""

    required_action = "edit"

    def get_kit_inventory(self, kit_id):
        """The inventory of a kit, also of one that is gone but still has an offer."""
        kits = lending.kits(pks=[kit_id])
        offer = KitOffer.objects.filter(pk=kit_id).first()
        found = kits[0] if kits else offer
        inventory = self.get_inventory(self.request, found.inventory_id if found else None)
        self.require_can_offer(inventory)
        return inventory

    def put(self, request, kit_id):
        inventory = self.get_kit_inventory(kit_id)
        serializer = KitOfferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        with locked_kit_offer(kit_id):
            kit = next(iter(lending.kits(pks=[kit_id], inventory=inventory.pk)), None)
            if kit is None:
                raise api_error(ApiError.SALES_NOT_OFFERED)
            if any(entry.type != "article" for entry, _ in kit.items):
                raise api_error(ApiError.SALES_KIT_HAS_BOX)
            require_currency(inventory.pk, fields["price"])
            fields = {**fields, "inventory": inventory, "name": kit.name, "ended_at": None}
            KitOffer.objects.update_or_create(
                kit_id=kit_id, defaults=fields, create_defaults={**fields, "created_by": request.user},
            )
        return Response(ListedKitSerializer(listed_kits(inventory.pk, [kit_id])[0]).data)

    def delete(self, request, kit_id):
        inventory = self.get_kit_inventory(kit_id)
        with locked_kit_offer(kit_id):
            if Hold.objects.filter(kit_offer=kit_id).exists():
                raise api_error(ApiError.SALES_OFFER_HAS_HOLDS)
            KitOffer.objects.filter(pk=kit_id, inventory=inventory).delete()
        return Response(status=204)


class SellKitView(KitView):
    """Whole kits were sold: the same data as for SellView, with the price per kit."""

    http_method_names = ("get", "post", "head", "options")

    def get(self, request, kit_id):
        self.get_kit_inventory(kit_id)
        offer = KitOffer.objects.filter(pk=kit_id).first()
        return Response(RecordedPiecesSerializer(recorded_to_sell(offer) if offer else [], many=True).data)

    def post(self, request, kit_id):
        inventory = self.get_kit_inventory(kit_id)
        serializer = NewSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sale = sell_kit(kit_id, inventory.pk, request.user, **serializer.validated_data)
        return Response(self.sale_data(sale, inventory), status=201)


class SellKitCostView(KitView):
    """Like SellCostView, for whole kits."""

    http_method_names = ("post", "options")

    def post(self, request, kit_id):
        self.get_kit_inventory(kit_id)
        return self.respond_with_costs(KitOffer.objects.filter(pk=kit_id).first())


class KitHoldsView(KitView):
    """Keep whole kits for a buyer, with the same data as HoldsView."""

    http_method_names = ("post", "options")

    def post(self, request, kit_id):
        inventory = self.get_kit_inventory(kit_id)
        serializer = HoldSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        held = hold_kit(kit_id, inventory.pk, request.user, **serializer.validated_data)
        return Response(HoldSerializer(held).data, status=201)


class UndoSaleView(SalesView):
    """Delete a sale and put the pieces back into the stock."""

    def post(self, request, sale_id):
        sales = Sale.objects.select_related("inventory")
        sale = self.require_role(
            get_object_or_404(sales, pk=sale_id, inventory__in=self.get_accessible_inventories()),
        )
        self.require_can_offer(sale.inventory)
        undo(sale)
        return Response(status=204)


class CostView(SalesView):
    """Calculate again what a sale had cost, with the purchases as they are now. For members who may see it."""

    def post(self, request, sale_id):
        sales = Sale.objects.select_related("inventory", "entry").filter(
            inventory__in=self.get_accessible_inventories(),
        )
        sale = self.require_role(get_object_or_404(sales, pk=sale_id))
        if not may_see_costs(request, sale.inventory):
            raise api_error(ApiError.SALES_COSTS_HIDDEN)
        calculate_costs_again(sale)
        return Response(self.sale_data(get_object_or_404(sales, pk=sale_id), sale.inventory))
