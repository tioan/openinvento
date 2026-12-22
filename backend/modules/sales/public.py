"""The sales page of an inventory, for people who aren't signed in.

Visitors only ever get what the serializers below list. The ones for members have notes and names, so nothing is
shared with them. Every request, also for a photo, looks the page up by its link again, so making it private or taking
an article off sale takes effect at once.
"""

from django.http import Http404
from django.urls import reverse
from rest_framework import serializers
from rest_framework.response import Response

from inventory.public_images import public_image_response
from modules.availability import Availability, get_availability
from modules.public_links import PublicView
from openinvento.throttling import AnonRateThrottle

from .kits import kits_by_entry, listed_kits
from .models import KitOffer, Offer, SalesSettings
from .pieces import held_for_buyers


class PublicState:
    AVAILABLE = "available"
    # Everything that is for sale is held for a buyer.
    RESERVED = "reserved"
    # Not there at the moment, but nobody holds it for a buyer.
    LENT_OUT = "lent_out"
    UNAVAILABLE = "unavailable"


def visible_kits(inventory_id):
    """The kits visitors see: offered, and at least one is for sale. No other kit is ever named to them."""
    return [kit for kit in listed_kits(inventory_id) if kit.is_offered() and kit.offer.stock.for_sale]


def visible_offer(inventory_id, public_id):
    """One of the visible offers, or None. Looks up only what it needs: a page asks for each photo on its own."""
    offer = Offer.objects.current().filter(
        inventory=inventory_id, public_id=public_id, ended_at__isnull=True,
    ).select_related("entry").first()
    if offer is None or not offer.pieces_for_sale():
        return None
    if offer.only_in_kits and offer.pk not in kits_by_entry(visible_kits(inventory_id)):
        return None
    return offer


def visible_offers(inventory_id, kits):
    """The articles visitors see. One that is only sold as part of a kit shows up as long as they see such a kit."""
    offers = Offer.objects.current().filter(inventory=inventory_id, ended_at__isnull=True).select_related("entry")
    in_kits = kits_by_entry(kits)
    return [offer for offer in offers if offer.pieces_for_sale() and (not offer.only_in_kits or offer.pk in in_kits)]


def shown_pieces(for_sale, unheld):
    """Those that aren't held for a buyer. While all of them are, how many there will be once they are released."""
    return unheld if unheld > 0 else for_sale


def _state(unheld, availability):
    if unheld <= 0:
        return PublicState.RESERVED
    if availability in (Availability.LENT_OUT, Availability.UNAVAILABLE):
        return str(availability)
    return PublicState.AVAILABLE


class PublicOfferSerializer(serializers.ModelSerializer):
    """One article. Everything listed here is visible to anyone with the link."""

    id = serializers.UUIDField(source="public_id")
    name = serializers.CharField(source="entry.name")
    image = serializers.SerializerMethodField()
    # Null for an article that is only sold as part of a kit, like the other fields about its price.
    price = serializers.SerializerMethodField()
    pieces = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    kits = serializers.SerializerMethodField()

    class Meta:
        model = Offer
        fields = ("id", "name", "image", "price", "negotiable", "note", "only_in_kits", "pieces", "state", "kits")
        read_only_fields = fields

    def _unheld(self, offer):
        return offer.pieces_for_sale() - self.context["held"].get(offer.pk, 0)

    def get_image(self, offer):
        if not offer.entry.image:
            return None
        return reverse("sales-public-image", args=(self.context["token"], offer.public_id))

    def get_price(self, offer):
        return None if offer.only_in_kits or offer.price is None else str(offer.price)

    def get_pieces(self, offer):
        return shown_pieces(offer.pieces_for_sale(), self._unheld(offer))

    def get_state(self, offer):
        return _state(self._unheld(offer), self.context["availability"].get(offer.pk))

    def get_kits(self, offer):
        return [{"id": str(kit.offer.public_id), "name": kit.name} for kit in self.context["kits"].get(offer.pk, [])]


class PublicKitSerializer(serializers.ModelSerializer):
    """A kit with the names of all its articles, also of those that aren't for sale on their own."""

    id = serializers.UUIDField(source="public_id")
    name = serializers.CharField(source="listed.name")
    pieces = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    items = serializers.SerializerMethodField()

    class Meta:
        model = KitOffer
        fields = ("id", "name", "price", "negotiable", "note", "pieces", "state", "items")
        read_only_fields = fields

    def get_pieces(self, offer):
        return shown_pieces(offer.stock.for_sale, offer.stock.unheld)

    def get_state(self, offer):
        return _state(offer.stock.unheld, offer.listed.availability)

    def get_items(self, offer):
        """offer is the id of the article on this page, or null if it isn't there itself."""
        return [
            {
                "name": line.entry.name,
                "quantity": line.quantity,
                "offer": self.context["public_ids"].get(line.entry.pk),
            }
            for line in offer.listed.lines
        ]


def public_page(sales):
    """What the public sales page shows."""
    kits = visible_kits(sales.inventory_id)
    offers = visible_offers(sales.inventory_id, kits)
    context = {
        "token": sales.public_token,
        "held": held_for_buyers([offer.pk for offer in offers]),
        "availability": get_availability(offer.entry for offer in offers),
        "kits": kits_by_entry(kits),
        "public_ids": {offer.pk: str(offer.public_id) for offer in offers},
    }
    for kit in kits:
        kit.offer.listed = kit
    return {
        "description": sales.description,
        "currency": sales.currency,
        "offers": PublicOfferSerializer(offers, many=True, context=context).data,
        "kits": PublicKitSerializer([kit.offer for kit in kits], many=True, context=context).data,
        # What the request form needs to know, or null while visitors can't ask.
        "requests": {
            "members_decide": sales.members_decide, "retention_days": sales.request_retention_days,
        } if sales.requests_enabled else None,
    }


class PublicImageThrottle(AnonRateThrottle):
    # A page loads one image per article, so the general anonymous rate would leave some of them out.
    scope = "sales_public_image"
    rate = "600/minute"


class PublicSalesView(PublicView):
    def get_sales(self, token):
        """The settings behind a link. Unknown links and private pages get the same 404."""
        sales = SalesSettings.objects.filter(is_public=True, public_token=token).select_related("inventory").first()
        if sales is None or not sales.is_publicly_visible():
            raise Http404
        return sales

    def get(self, request, token):
        return Response(public_page(self.get_sales(token)))


class PublicImageView(PublicSalesView):
    throttle_classes = (PublicImageThrottle,)

    def get(self, request, token, public_id):
        sales = self.get_sales(token)
        offer = visible_offer(sales.inventory_id, public_id)
        if offer is None or not offer.entry.image:
            raise Http404
        return public_image_response(offer.entry.image)
