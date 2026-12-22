from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from inventory.models import Inventory, InventoryEntry
from modules import lending
from openinvento.api_errors import ApiError, api_error

from .kits import kits_by_entry, listed_kits
from .models import Hold, KitOffer, Offer, Sale, SalesSettings
from .pieces import held_for_buyers
from .serializers import (
    EntryKitSerializer,
    HoldSerializer,
    KitOfferSerializer,
    ListedKitSerializer,
    ListedOfferSerializer,
    NewSaleSerializer,
    OfferSerializer,
    SaleSerializer,
    SalesSettingsSerializer,
)
from .stock import (
    currency_of,
    hold,
    hold_kit,
    locked_entries,
    locked_kit_offer,
    require_currency,
    sell,
    sell_kit,
    undo,
)


class SalesView(StandardOrAPIKeyAuthMixin, APIView):
    """Every member of an inventory can offer and sell its articles."""

    permission_classes = (IsAuthenticated,)

    def get_inventory(self, inventory_uuid):
        return get_object_or_404(Inventory, uuid=inventory_uuid, users=self.request.user)

    def get_article(self, entry_uuid):
        entry = get_object_or_404(InventoryEntry, uuid=entry_uuid, inventory__users=self.request.user)
        if entry.type != "article":
            raise api_error(ApiError.SALES_ARTICLES_ONLY)
        return entry


class SettingsView(SalesView):
    """The currency of an inventory's prices. PATCH changes it and leaves the numbers as they are."""

    def get(self, request, inventory_uuid):
        return Response({"currency": currency_of(self.get_inventory(inventory_uuid).pk)})

    def patch(self, request, inventory_uuid):
        inventory = self.get_inventory(inventory_uuid)
        serializer = SalesSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        SalesSettings.objects.update_or_create(inventory=inventory, defaults=serializer.validated_data)
        return Response(serializer.data)


class OfferListView(SalesView):
    """The articles of an inventory that are for sale, without those a sale has ended."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(inventory_uuid)
        offers = Offer.objects.current().filter(inventory=inventory, ended_at__isnull=True)
        offers = offers.select_related("entry").prefetch_related("holds__created_by")
        context = {
            "request": request,
            "held": held_for_buyers([offer.pk for offer in offers]),
            "kits": kits_by_entry(listed_kits(inventory.pk)),
        }
        return Response(ListedOfferSerializer(offers, many=True, context=context).data)


class SaleListView(SalesView):
    """What was sold from an inventory, the latest first."""

    def get(self, request, inventory_uuid):
        sales = Sale.objects.filter(inventory=self.get_inventory(inventory_uuid))
        return Response(SaleSerializer(sales.select_related("entry").prefetch_related("items__entry"), many=True).data)


class EntryView(SalesView):
    """One article: GET reads its offer, PUT offers it or replaces the offer, DELETE takes it off sale."""

    def respond_with(self, entry):
        offer = Offer.objects.current().filter(entry=entry).select_related("entry").first()
        # On its own or in a kit. An article is in a sale only once, so nothing is found twice.
        last_sale = Sale.objects.filter(Q(entry=entry) | Q(items__entry=entry), inventory=entry.inventory_id).first()
        kits = kits_by_entry(listed_kits(entry.inventory_id)).get(entry.pk, [])
        return Response({
            "inventory": str(entry.inventory_id),
            "currency": currency_of(entry.inventory_id),
            "quantity": entry.quantity,
            "offer": OfferSerializer(offer).data if offer else None,
            "last_sale": SaleSerializer(last_sale).data if last_sale else None,
            "kits": EntryKitSerializer(kits, many=True).data,
        })

    def get(self, request, entry_uuid):
        return self.respond_with(self.get_article(entry_uuid))

    def put(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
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
        with locked_entries([entry.pk]):
            if Hold.objects.filter(offer=entry.pk, offer__inventory=entry.inventory).exists():
                raise api_error(ApiError.SALES_OFFER_HAS_HOLDS)
            Offer.objects.filter(entry=entry).delete()
        return Response(status=204)


class SellView(SalesView):
    """Pieces of an offered article were sold: {"quantity": 1, "price": "40.00"}, the price per piece."""

    def post(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        serializer = NewSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sale = sell(entry.pk, entry.inventory_id, request.user, **serializer.validated_data)
        return Response(SaleSerializer(sale).data, status=201)


class HoldsView(SalesView):
    """Keep pieces of an offered article for a buyer: {"quantity": 1, "note": "For the neighbours"}."""

    def post(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        serializer = HoldSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        held = hold(entry.pk, entry.inventory_id, request.user, **serializer.validated_data)
        return Response(HoldSerializer(held).data, status=201)


class HoldView(SalesView):
    """DELETE releases held pieces or kits."""

    def get_hold(self, hold_id):
        inventories = self.request.user.inventories.all()
        single = Offer.objects.current().filter(inventory__in=inventories)
        return get_object_or_404(
            Hold.objects.filter(Q(offer__in=single) | Q(kit_offer__inventory__in=inventories))
            .select_related("offer", "kit_offer"),
            pk=hold_id,
        )

    def delete(self, request, hold_id):
        self.get_hold(hold_id).delete()
        return Response(status=204)


class SellHoldView(HoldView):
    """What was held is sold, all or some of it, with the same data as SellView."""

    http_method_names = ("post", "options")

    def post(self, request, hold_id):
        held = self.get_hold(hold_id)
        serializer = NewSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        offer, sell_it = (held.offer, sell) if held.offer else (held.kit_offer, sell_kit)
        sale = sell_it(offer.pk, offer.inventory_id, request.user, hold_id=hold_id, **serializer.validated_data)
        return Response(SaleSerializer(sale).data, status=201)


class KitListView(SalesView):
    """The kits of an inventory with their offers. Empty while no enabled module lends kits."""

    def get(self, request, inventory_uuid):
        return Response(ListedKitSerializer(listed_kits(self.get_inventory(inventory_uuid).pk), many=True).data)


class KitView(SalesView):
    """One kit: PUT offers it or replaces its offer, DELETE takes it off sale."""

    def get_kit_inventory(self, kit_id):
        """The inventory of a kit, also of one that is gone but still has an offer."""
        kits = lending.kits(pks=[kit_id])
        offer = KitOffer.objects.filter(pk=kit_id).first()
        found = kits[0] if kits else offer
        return self.get_inventory(found.inventory_id if found else None)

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
    """Whole kits were sold: {"quantity": 1, "price": "40.00"}, the price per kit."""

    http_method_names = ("post", "options")

    def post(self, request, kit_id):
        inventory = self.get_kit_inventory(kit_id)
        serializer = NewSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sale = sell_kit(kit_id, inventory.pk, request.user, **serializer.validated_data)
        return Response(SaleSerializer(sale).data, status=201)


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
        undo(get_object_or_404(Sale, pk=sale_id, inventory__users=request.user))
        return Response(status=204)
