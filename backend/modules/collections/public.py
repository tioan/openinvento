"""The public view of a collection, for people who aren't signed in.

Visitors only ever get what the two serializers below list. Every request, also for an image, looks
the collection up by its public link again, so switching the public view off, hiding an entry or
removing it takes effect at once.
"""

from django.db.models import Prefetch
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from rest_framework import serializers
from rest_framework.response import Response

from inventory.days import today
from inventory.models import EntryPhoto, InventoryEntry
from inventory.public_images import (
    public_entry_image_response,
    public_image_response,
    public_photo_response,
)
from modules import lending, visitor_requests
from modules.availability import get_availability
from modules.public_filters import released_areas, released_values
from modules.public_links import PublicView
from modules.public_offers import public_offers
from modules.visitor_requests import get_request_by_token, withdraw_request
from openinvento.api_errors import ApiError
from openinvento.throttling import AnonRateThrottle

from .identical import public_groups
from .kits import collection_kits
from .loan_requests import (
    RequestStatusSerializer,
    accepts_requests,
    busy_days,
    create_request,
    create_request_for_several,
    kit_busy_days,
    load_states,
)
from .models import Collection, CollectionEntry, LoanRequest, PeriodInfo


class PublicEntrySerializer(serializers.ModelSerializer):
    """One entry of a public collection. Everything listed here is visible to anyone with the link."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    name = serializers.CharField(source="entry.name", read_only=True)
    # Addresses, the image of the entry first. The further ones only if members made them public.
    photos = serializers.SerializerMethodField()
    # "available" or "lent_out", or null while the loans module is disabled.
    availability = serializers.SerializerMethodField()
    # Whether a request can be for several pieces; false while visitors can't ask to borrow entries.
    can_choose_quantity = serializers.SerializerMethodField()
    # What another module offers it for, or null. Only if the owner shows it.
    offer = serializers.SerializerMethodField()
    # Only what the owner released, see modules/public_filters.py. A category that isn't looks the same as none.
    manufacturer = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    tags = serializers.SerializerMethodField()
    # The id of one of the areas of the page, the nearest released one above the entry, or null.
    area = serializers.SerializerMethodField()
    # Only while the owner lets identical entries appear once, see identical.py; otherwise all three are null.
    quantity = serializers.SerializerMethodField()
    # Only of an entry that has a twin, to tell them apart.
    identifier = serializers.SerializerMethodField()
    # The same text for identical entries, null without a twin.
    group = serializers.SerializerMethodField()
    # What visitors should know about borrowing it: the note of the collection if it has its own, else the general one.
    note = serializers.SerializerMethodField()

    class Meta:
        model = CollectionEntry
        fields = (
            "id", "name", "photos", "availability", "can_choose_quantity", "offer", "manufacturer", "category", "tags",
            "area", "quantity", "identifier", "group", "note",
        )
        read_only_fields = fields

    def get_photos(self, item):
        # The link of the page, also for an entry of a collection below: that one's link is not for these visitors.
        address = (self.context["public_token"], item.public_id)
        first = [reverse("collection-public-entry-image", args=address)] if item.entry.image else []
        further = [reverse("collection-public-entry-photo", args=(*address, photo.pk)) for photo in item.entry.public_photos]
        return first + further

    def get_availability(self, item):
        return self.context["availability"].get(item.entry_id)

    def get_can_choose_quantity(self, item):
        return self.context["accepts_requests"] and item.entry.type == "article"

    def get_offer(self, item):
        offers = self.context["offers"]
        return offers.entries.get(item.entry_id) if offers else None

    def get_manufacturer(self, item):
        return self.context["manufacturers"].get(item.entry_id)

    def get_category(self, item):
        return self.context["categories"].get(item.entry.category_id)

    def get_tags(self, item):
        return self.context["tags"].get(item.entry_id, [])

    def get_area(self, item):
        return self.context["rooms"].get(item.entry_id)

    def get_quantity(self, item):
        return item.entry.quantity if self.context["groups"] is not None else None

    def get_identifier(self, item):
        return item.entry.identifier if self.get_group(item) else None

    def get_group(self, item):
        return (self.context["groups"] or {}).get(item.entry_id)

    def get_note(self, item):
        return item.visitor_note(self.context["notes"].get(item.entry_id, ""))


class PublicCollectionSerializer(serializers.ModelSerializer):
    """A public collection. Everything listed here is visible to anyone with the link."""

    cover = serializers.SerializerMethodField()
    entries = serializers.SerializerMethodField()
    # With the names of what is in them. Empty while the loans module is disabled.
    kits = serializers.SerializerMethodField()
    # What the request form needs to know, or null while visitors can't ask to borrow entries.
    requests = serializers.SerializerMethodField()
    # What all offers have in common, or null while there are none to show.
    offers = serializers.SerializerMethodField()
    # The released areas with something on the page, as a tree. See modules/public_filters.py.
    areas = serializers.SerializerMethodField()

    class Meta:
        model = Collection
        fields = ("name", "description", "cover", "entries", "kits", "requests", "offers", "areas", "start_view")
        read_only_fields = fields

    def get_cover(self, collection):
        return reverse("collection-public-cover", args=(collection.public_token,)) if collection.cover else None

    def _offers(self, collection):
        if not hasattr(self, "_loaded_offers"):
            self._loaded_offers = public_offers(collection.inventory_id) if collection.show_offers else None
        return self._loaded_offers

    def _areas(self, collection):
        if not hasattr(self, "_loaded_areas"):
            shown = InventoryEntry.objects.filter(collection_items__in=collection.public_items().order_by())
            self._loaded_areas = released_areas(collection, shown)
        return self._loaded_areas

    def get_areas(self, collection):
        return self._areas(collection)[0]

    def get_offers(self, collection):
        offers = self._offers(collection)
        return {**offers.page, "group": str(collection.public_id)} if offers else None

    def get_entries(self, collection):
        photos = Prefetch("entry__photos", EntryPhoto.objects.filter(is_public=True), to_attr="public_photos")
        items = list(collection.public_items().select_related("entry").prefetch_related(photos))
        availability = get_availability(item.entry for item in items)
        shown = InventoryEntry.objects.filter(collection_items__in=collection.public_items().order_by())
        manufacturers, categories, tags = released_values(collection, shown)
        groups = public_groups(collection, items, shown)
        context = {
            **self.context, "public_token": collection.public_token, "manufacturers": manufacturers, "categories": categories,
            "tags": tags, "availability": availability, "accepts_requests": accepts_requests(collection),
            "offers": self._offers(collection), "rooms": self._areas(collection)[1], "groups": groups,
            "notes": lending.visitor_notes([item.entry_id for item in items]),
        }
        return PublicEntrySerializer(items, many=True, context=context).data

    def get_kits(self, collection):
        offers = self._offers(collection)
        kits = collection_kits(collection, collection.public_tree())
        public_ids = dict(collection.public_items().order_by().values_list("entry_id", "public_id")) if kits else {}
        return [
            {
                "id": str(row.public_id),
                "name": kit.name,
                # entry is the id of the entry on this page, or null if it isn't there itself. Then only its name is public.
                "items": [
                    {"name": entry.name, "quantity": quantity, "entry": public_ids.get(entry.pk)}
                    for entry, quantity in kit.items
                ],
                "availability": kit.availability,
                "offer": offers.kits.get(kit.pk) if offers else None,
                "note": row.visitor_note(kit.visitor_note),
            }
            for row, kit in kits
        ]

    def get_requests(self, collection):
        if not accepts_requests(collection):
            return None
        return {
            "members_decide": collection.members_decide,
            "period_info": collection.period_info,
            "retention_days": collection.request_retention_days,
            # The first day a visitor can choose.
            "today": today(collection.inventory).isoformat(),
        }


def published_about(collection, entry_ids):
    """What the public page says about these entries to tell identical ones apart: {id: (identifier, [room names])}.

    Nothing about an entry that isn't on the page, nor while there is no page.
    """
    if not entry_ids or not collection.is_publicly_visible():
        return {}
    items = list(collection.public_items().select_related("entry"))
    shown = InventoryEntry.objects.filter(collection_items__in=collection.public_items().order_by())
    groups = public_groups(collection, items, shown) or {}
    areas, rooms = released_areas(collection, shown)
    by_id = {area["id"]: area for area in areas}

    def names(area_id):
        return [*names(by_id[area_id]["parent"]), by_id[area_id]["name"]] if area_id else []

    return {
        item.entry_id: (item.entry.identifier if item.entry_id in groups else None, names(rooms.get(item.entry_id)))
        for item in items if item.entry_id in entry_ids
    }


class PublicImageThrottle(AnonRateThrottle):
    # A page loads one image per entry, so the general anonymous rate would leave some of them out.
    scope = "collections_public_image"
    rate = "600/minute"


class RequestThrottle(visitor_requests.RequestThrottle):
    scope = "collections_loan_request"


class PublicPageView(PublicView):
    def get_collection(self, token):
        """The public collection of a link. Unknown links and private collections get the same 404."""
        collection = Collection.objects.filter(is_public=True, public_token=token).select_related("inventory").first()
        if collection is None or not collection.is_publicly_visible():
            raise Http404
        return collection


class PublicCollectionView(PublicPageView):
    def get(self, request, token):
        return Response(PublicCollectionSerializer(self.get_collection(token), context={"request": request}).data)


class PublicCoverView(PublicPageView):
    throttle_classes = (PublicImageThrottle,)

    def get(self, request, token):
        collection = self.get_collection(token)
        if not collection.cover:
            raise Http404
        return public_image_response(collection.cover)


class PublicEntryImageView(PublicPageView):
    """The image of an entry, or one of its further photos. ?small=1 gets the version for cards."""

    throttle_classes = (PublicImageThrottle,)

    def get(self, request, token, public_id, photo_id=None):
        item = self.get_collection(token).public_items().filter(public_id=public_id).select_related("entry").first()
        if item is None:
            raise Http404
        small = request.query_params.get("small") == "1"
        if photo_id is not None:
            return public_photo_response(get_object_or_404(item.entry.photos, pk=photo_id), small=small)
        if not item.entry.image:
            raise Http404
        return public_entry_image_response(item.entry, small=small)


class PublicEntryRequestView(PublicPageView):
    """A visitor asks to borrow an entry. The answer holds the token of their private link, only this once."""

    throttle_classes = (RequestThrottle,)

    def post(self, request, token, public_id):
        collection = self.get_collection(token)
        item = collection.public_items().filter(public_id=public_id).select_related("entry").first()
        if item is None or not accepts_requests(collection):
            raise Http404
        return Response({"token": create_request(collection, item.entry, request.data)}, status=201)


class PublicRequestsView(PublicPageView):
    """The same for several entries and kits at once: contact data once, and in ``items`` each with its period."""

    throttle_classes = (RequestThrottle,)

    def post(self, request, token):
        collection = self.get_collection(token)
        if not accepts_requests(collection):
            raise Http404
        return Response({"token": create_request_for_several(collection, request.data)}, status=201)


class PublicEntryBusyView(PublicPageView):
    """The days on which no piece of an entry is free, without a reason. Only if the owner shows them."""

    def get(self, request, token, public_id):
        collection = self.get_collection(token)
        item = collection.public_items().filter(public_id=public_id).select_related("entry").first()
        if item is None or collection.period_info != PeriodInfo.CALENDAR or not accepts_requests(collection):
            raise Http404
        return Response(busy_days(item.entry, collection.inventory))


class PublicKitBusyView(PublicPageView):
    """The same for a kit: the days on which it isn't complete."""

    def get(self, request, token, public_id):
        collection = self.get_collection(token)
        if collection.period_info != PeriodInfo.CALENDAR or not accepts_requests(collection):
            raise Http404
        for row, kit in collection_kits(collection, collection.public_tree()):
            if row.public_id == public_id:
                return Response(kit_busy_days(kit, collection.inventory))
        raise Http404


class PublicRequestStatusView(PublicPageView):
    """The visitor's private link: GET shows what became of the request, DELETE withdraws it while it is open."""

    def get(self, request, token):
        [loan_request] = load_states([get_request_by_token(LoanRequest, token)])
        wanted = {item.entry_id for item in loan_request.items.all() if item.entry_id}
        published = published_about(loan_request.collection, wanted)
        return Response(RequestStatusSerializer(loan_request, context={"published": published}).data)

    def delete(self, request, token):
        withdraw_request(get_request_by_token(LoanRequest, token), ApiError.COLLECTION_REQUEST_CLOSED)
        return Response(status=204)
