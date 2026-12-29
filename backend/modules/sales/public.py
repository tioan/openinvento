"""The sales page of an inventory, for people who aren't signed in.

Visitors only ever get what the serializers below list. The ones for members have notes and names, so nothing is
shared with them. Every request, also for a photo, looks the page up by its link again, so making it private or taking
an article off sale takes effect at once.
"""

from django.db.models import Prefetch
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from rest_framework.response import Response

from inventory.models import EntryPhoto, InventoryEntry
from inventory.public_images import public_entry_image_response, public_photo_response
from modules.availability import Availability, get_availability
from modules.member_things import MemberThing
from modules.public_filters import released_areas, released_values
from modules.public_groups import public_groups
from modules.public_links import PublicView
from modules.public_offers import PublicOffers
from openinvento.throttling import AnonRateThrottle

from .kits import kits_by_entry, listed_kits
from .models import KitOffer, Offer, SalesSettings
from .pieces import held_for_buyers

# For visitors who let their browser keep photos.
PHOTO_CACHE_DAYS = 7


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


def offered_entries(inventory_id):
    """All articles that are for sale, also those that visitors don't see at the moment."""
    return InventoryEntry.objects.filter(offer__in=Offer.objects.current().filter(inventory=inventory_id, ended_at=None))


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
    photos = Prefetch("entry__photos", EntryPhoto.objects.filter(is_public=True), to_attr="public_photos")
    offers = Offer.objects.current().filter(
        inventory=inventory_id, ended_at__isnull=True,
    ).select_related("entry").prefetch_related(photos)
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


def _image_address(address, image):
    """The address of an article's image. It changes with the image, so a browser that keeps photos loads the new one."""
    # Not the name of the file itself, which is nothing for visitors.
    version = salted_hmac("sales.public_image", image.name).hexdigest()[:12]
    return f"{reverse('sales-public-image', args=address)}?v={version}"


class PublicOfferSerializer(serializers.ModelSerializer):
    """One article. Everything listed here is visible to anyone with the link."""

    id = serializers.UUIDField(source="public_id")
    name = serializers.CharField(source="entry.name")
    # Addresses, the image of the article first. The further ones only if members made them public.
    photos = serializers.SerializerMethodField()
    # Null for an article that is only sold as part of a kit, like the other fields about its price.
    price = serializers.SerializerMethodField()
    pieces = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    kits = serializers.SerializerMethodField()
    # Only what the owner released, see modules/public_filters.py. A category that isn't looks the same as none.
    manufacturer = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    tags = serializers.SerializerMethodField()
    # The id of one of the areas of the page, the nearest released one above the article, or null.
    area = serializers.SerializerMethodField()

    class Meta:
        model = Offer
        fields = (
            "id", "name", "photos", "price", "negotiable", "note", "only_in_kits", "pieces", "state", "kits",
            "manufacturer", "category", "tags", "area",
        )
        read_only_fields = fields

    def _unheld(self, offer):
        return offer.pieces_for_sale() - self.context["held"].get(offer.pk, 0)

    def get_photos(self, offer):
        address = (self.context["token"], offer.public_id)
        first = [_image_address(address, offer.entry.image)] if offer.entry.image else []
        return first + [reverse("sales-public-photo", args=(*address, photo.pk)) for photo in offer.entry.public_photos]

    def get_price(self, offer):
        return None if offer.only_in_kits or offer.price is None else str(offer.price)

    def get_pieces(self, offer):
        return shown_pieces(offer.pieces_for_sale(), self._unheld(offer))

    def get_state(self, offer):
        return _state(self._unheld(offer), self.context["availability"].get(offer.pk))

    def get_kits(self, offer):
        return [{"id": str(kit.offer.public_id), "name": kit.name} for kit in self.context["kits"].get(offer.pk, [])]

    def get_manufacturer(self, offer):
        return self.context["manufacturers"].get(offer.pk)

    def get_category(self, offer):
        return self.context["categories"].get(offer.entry.category_id)

    def get_tags(self, offer):
        return self.context["tags"].get(offer.pk, [])

    def get_area(self, offer):
        # Collections show offers without their rooms, see offers_for_collections().
        return self.context.get("rooms", {}).get(offer.pk)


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


# What a public collection shows of an offer, next to its own name and photo of the entry.
OFFER_FIELDS = ("id", "price", "negotiable", "pieces", "state")


def public_collections(inventory_id, offers, kits):
    """The public collections with something that visitors see on the sales page: id, name and public ids of the offers.

    Nobody learns of any other collection, not even that there is one without an offer.
    """
    public_ids = {offer.pk: str(offer.public_id) for offer in offers}
    kit_ids = {kit.pk: str(kit.offer.public_id) for kit in kits}
    collections = []
    for group in public_groups(inventory_id):
        items = [public_id for pk, public_id in public_ids.items() if pk in group.entry_ids]
        items += [public_id for pk, public_id in kit_ids.items() if pk in group.kit_ids]
        if items:
            collections.append({"id": group.id, "name": group.name, "items": items})
    return collections


def linkable_collections(sales):
    """The same for members, who can link to the sales page with only the offers of one collection."""
    kits = visible_kits(sales.inventory_id)
    found = public_collections(sales.inventory_id, visible_offers(sales.inventory_id, kits), kits)
    return [{"id": collection["id"], "name": collection["name"]} for collection in found]


def offers_for_collections(inventory_id):
    """See modules/public_offers.py. While the sales page is private, there are none."""
    sales = SalesSettings.objects.filter(inventory=inventory_id, is_public=True).select_related("inventory").first()
    if sales is None or not sales.is_publicly_visible():
        return None
    offers, kits, context = _visible(sales)
    # An article that is only sold as part of a kit has no price and can't be asked for on its own.
    alone = [offer for offer in offers if not offer.only_in_kits]
    entries = PublicOfferSerializer(alone, many=True, context=context).data
    kit_offers = PublicKitSerializer([kit.offer for kit in kits], many=True, context=context).data
    return PublicOffers(
        page={"token": sales.public_token, "currency": sales.currency, "takes_requests": sales.requests_enabled},
        entries={offer.pk: {key: data[key] for key in OFFER_FIELDS} for offer, data in zip(alone, entries, strict=True)},
        kits={kit.pk: {key: data[key] for key in OFFER_FIELDS} for kit, data in zip(kits, kit_offers, strict=True)},
    )


def _visible(sales):
    """The offers and kits visitors see, and what the serializers need for them."""
    kits = visible_kits(sales.inventory_id)
    offers = visible_offers(sales.inventory_id, kits)
    manufacturers, categories, tags = released_values(sales, offered_entries(sales.inventory_id))
    context = {
        "manufacturers": manufacturers,
        "categories": categories,
        "tags": tags,
        "token": sales.public_token,
        "held": held_for_buyers([offer.pk for offer in offers]),
        "availability": get_availability(offer.entry for offer in offers),
        "kits": kits_by_entry(kits),
        "public_ids": {offer.pk: str(offer.public_id) for offer in offers},
    }
    for kit in kits:
        kit.offer.listed = kit
    return offers, kits, context


def public_page(sales):
    """What the public sales page shows."""
    offers, kits, context = _visible(sales)
    # Only what is on the page counts, so no area is named for what is sold out.
    shown = InventoryEntry.objects.filter(pk__in=[offer.pk for offer in offers])
    areas, context["rooms"] = released_areas(sales, shown)
    return {
        "areas": areas,
        "description": sales.description,
        "currency": sales.currency,
        # How long a browser keeps photos once the visitor switches that on.
        "photo_cache_days": PHOTO_CACHE_DAYS,
        "counts_views": sales.count_views,
        "offers": PublicOfferSerializer(offers, many=True, context=context).data,
        "kits": PublicKitSerializer([kit.offer for kit in kits], many=True, context=context).data,
        # To show only what is in one of them. The page treats any other id in its address like none.
        "collections": public_collections(sales.inventory_id, offers, kits),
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
    """The image of an article, or one of its further photos. ?small=1 gets the version for cards."""

    throttle_classes = (PublicImageThrottle,)

    def get(self, request, token, public_id, photo_id=None):
        offer = visible_offer(self.get_sales(token).inventory_id, public_id)
        if offer is None:
            raise Http404
        small = request.query_params.get("small") == "1"
        if photo_id is not None:
            return public_photo_response(get_object_or_404(offer.entry.photos, pk=photo_id), small=small)
        if not offer.entry.image:
            raise Http404
        return public_entry_image_response(offer.entry, small=small)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        # Only for visitors who switched it on. Everybody else's browser keeps no copy.
        if response.status_code == 200 and request.GET.get("keep") == "1":
            response["Cache-Control"] = f"private, max-age={PHOTO_CACHE_DAYS * 24 * 60 * 60}"
        return response


def public_things(inventory_id):
    """The sales page with its owner while it is public, see modules/member_things.py."""
    page = SalesSettings.objects.filter(inventory=inventory_id).first()
    return [MemberThing(page.owner_id, path="/app/inventory-settings/sales")] if page and page.is_publicly_visible() else []
