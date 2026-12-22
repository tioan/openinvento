from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from inventory.models import Inventory, InventoryEntry
from openinvento.api_errors import ApiError, api_error

from .models import Offer, Sale, SalesSettings
from .serializers import (
    ListedOfferSerializer,
    NewSaleSerializer,
    OfferSerializer,
    SaleSerializer,
    SalesSettingsSerializer,
)
from .stock import currency_of, locked_entry, require_currency, sell, undo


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
        offers = Offer.objects.current().filter(inventory=self.get_inventory(inventory_uuid), ended_at__isnull=True)
        return Response(
            ListedOfferSerializer(offers.select_related("entry"), many=True, context={"request": request}).data
        )


class SaleListView(SalesView):
    """What was sold from an inventory, the latest first."""

    def get(self, request, inventory_uuid):
        sales = Sale.objects.filter(inventory=self.get_inventory(inventory_uuid)).select_related("entry")
        return Response(SaleSerializer(sales, many=True).data)


class EntryView(SalesView):
    """One article: GET reads its offer, PUT offers it or replaces the offer, DELETE takes it off sale."""

    def respond_with(self, entry):
        offer = Offer.objects.current().filter(entry=entry).select_related("entry").first()
        last_sale = Sale.objects.filter(entry=entry, inventory=entry.inventory_id).select_related("entry").first()
        return Response({
            "inventory": str(entry.inventory_id),
            "currency": currency_of(entry.inventory_id),
            "quantity": entry.quantity,
            "offer": OfferSerializer(offer).data if offer else None,
            "last_sale": SaleSerializer(last_sale).data if last_sale else None,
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
        with locked_entry(entry.pk):
            Offer.objects.update_or_create(
                entry=entry, defaults=fields, create_defaults={**fields, "created_by": request.user},
            )
        return self.respond_with(entry)

    def delete(self, request, entry_uuid):
        Offer.objects.filter(entry=self.get_article(entry_uuid)).delete()
        return Response(status=204)


class SellView(SalesView):
    """Pieces of an offered article were sold: {"quantity": 1, "price": "40.00"}, the price per piece."""

    def post(self, request, entry_uuid):
        entry = self.get_article(entry_uuid)
        serializer = NewSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sale = sell(entry.pk, entry.inventory_id, request.user, **serializer.validated_data)
        return Response(SaleSerializer(sale).data, status=201)


class UndoSaleView(SalesView):
    """Delete a sale and put the pieces back into the stock."""

    def post(self, request, sale_id):
        undo(get_object_or_404(Sale, pk=sale_id, inventory__users=request.user))
        return Response(status=204)
