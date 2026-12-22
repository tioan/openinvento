"""The public view of a collection, for people who aren't signed in.

Visitors only ever get what the two serializers below list. Every request, also for an image, looks
the collection up by its public link again, so switching the public view off, hiding an entry or
removing it takes effect at once.
"""

import io

from django.http import Http404, HttpResponse
from django.urls import reverse
from PIL import Image, ImageOps
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.availability import get_availability
from openinvento.throttling import AnonRateThrottle

from .kits import collection_kits, kit_contents
from .loan_requests import (
    RequestStatusSerializer,
    accepts_requests,
    busy_days,
    create_request,
    create_request_for_several,
    get_request_by_token,
    kit_busy_days,
    load_states,
    withdraw_request,
)
from .models import Collection, CollectionEntry, PeriodInfo

# Longest side in pixels of the images visitors get; the web app scales entry photos to the same size.
MAX_IMAGE_SIZE = 1600


class PublicEntrySerializer(serializers.ModelSerializer):
    """One entry of a public collection. Everything listed here is visible to anyone with the link."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    name = serializers.CharField(source="entry.name", read_only=True)
    image = serializers.SerializerMethodField()
    # "available" or "lent_out", or null while the loans module is disabled.
    availability = serializers.SerializerMethodField()
    # Whether a request can be for several pieces; false while visitors can't ask to borrow entries.
    can_choose_quantity = serializers.SerializerMethodField()

    class Meta:
        model = CollectionEntry
        fields = ("id", "name", "image", "availability", "can_choose_quantity")
        read_only_fields = fields

    def get_image(self, item):
        if not item.entry.image:
            return None
        return reverse("collection-public-entry-image", args=(item.collection.public_token, item.public_id))

    def get_availability(self, item):
        return self.context["availability"].get(item.entry_id)

    def get_can_choose_quantity(self, item):
        return self.context["accepts_requests"] and item.entry.type == "article"


class PublicCollectionSerializer(serializers.ModelSerializer):
    """A public collection. Everything listed here is visible to anyone with the link."""

    cover = serializers.SerializerMethodField()
    entries = serializers.SerializerMethodField()
    # With the names of what is in them. Empty while the loans module is disabled.
    kits = serializers.SerializerMethodField()
    # What the request form needs to know, or null while visitors can't ask to borrow entries.
    requests = serializers.SerializerMethodField()

    class Meta:
        model = Collection
        fields = ("name", "description", "cover", "entries", "kits", "requests")
        read_only_fields = fields

    def get_cover(self, collection):
        return reverse("collection-public-cover", args=(collection.public_token,)) if collection.cover else None

    def get_entries(self, collection):
        items = list(collection.public_items().select_related("entry", "collection"))
        availability = get_availability(item.entry for item in items)
        context = {
            **self.context, "availability": availability, "accepts_requests": accepts_requests(collection),
        }
        return PublicEntrySerializer(items, many=True, context=context).data

    def get_kits(self, collection):
        return [
            {
                "id": str(row.public_id),
                "name": kit.name,
                "items": kit_contents(kit),
                "availability": kit.availability,
            }
            for row, kit in collection_kits(collection, public=True)
        ]

    def get_requests(self, collection):
        if not accepts_requests(collection):
            return None
        return {
            "members_decide": collection.members_decide,
            "period_info": collection.period_info,
            "retention_days": collection.request_retention_days,
        }


def image_response(image_file):
    """The picture alone: a photo's metadata can hold the coordinates of where it was taken."""
    try:
        with image_file.open("rb") as source, Image.open(source) as original:
            image_format = "PNG" if original.format == "PNG" else "JPEG"
            icc_profile = original.info.get("icc_profile")
            # Loads large JPEGs at a reduced size, which is faster.
            original.draft(None, (MAX_IMAGE_SIZE, MAX_IMAGE_SIZE))
            image = ImageOps.exif_transpose(original)
            image.thumbnail((MAX_IMAGE_SIZE, MAX_IMAGE_SIZE))
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise Http404 from None
    # Pillow writes some of these back into the new file.
    transparency = image.info.get("transparency")
    image.info = {} if transparency is None else {"transparency": transparency}
    options = {"icc_profile": icc_profile} if icc_profile else {}
    if image_format == "JPEG":
        options["quality"] = 85
    output = io.BytesIO()
    image.save(output, format=image_format, **options)
    return HttpResponse(output.getvalue(), content_type=f"image/{image_format.lower()}")


class PublicImageThrottle(AnonRateThrottle):
    # A page loads one image per entry, so the general anonymous rate would leave some of them out.
    scope = "collections_public_image"
    rate = "600/minute"


class RequestThrottle(AnonRateThrottle):
    # Every request notifies the people who decide. Failed attempts count too, and a form with dates fails now and then.
    scope = "collections_loan_request"
    rate = "10/hour"


class PublicView(APIView):
    # DRF views are exempt from LoginRequiredMiddleware. No session: the page looks the same to everybody.
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def get_collection(self, token):
        """The public collection of a link. Unknown links and private collections get the same 404."""
        collection = Collection.objects.filter(is_public=True, public_token=token).select_related("inventory").first()
        if collection is None or not collection.is_publicly_visible():
            raise Http404
        return collection

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        # No copies in browsers or proxies that outlive the public view, and none in search engines.
        response["Cache-Control"] = "private, no-store"
        response["X-Robots-Tag"] = "noindex"
        # The address holds the secret part of a link.
        response["Referrer-Policy"] = "no-referrer"
        return response


class PublicCollectionView(PublicView):
    def get(self, request, token):
        return Response(PublicCollectionSerializer(self.get_collection(token), context={"request": request}).data)


class PublicCoverView(PublicView):
    throttle_classes = (PublicImageThrottle,)

    def get(self, request, token):
        collection = self.get_collection(token)
        if not collection.cover:
            raise Http404
        return image_response(collection.cover)


class PublicEntryImageView(PublicView):
    throttle_classes = (PublicImageThrottle,)

    def get(self, request, token, public_id):
        item = self.get_collection(token).public_items().filter(public_id=public_id).select_related("entry").first()
        if item is None or not item.entry.image:
            raise Http404
        return image_response(item.entry.image)


class PublicEntryRequestView(PublicView):
    """A visitor asks to borrow an entry. The answer holds the token of their private link, only this once."""

    throttle_classes = (RequestThrottle,)

    def post(self, request, token, public_id):
        collection = self.get_collection(token)
        item = collection.public_items().filter(public_id=public_id).select_related("entry").first()
        if item is None or not accepts_requests(collection):
            raise Http404
        return Response({"token": create_request(collection, item.entry, request.data)}, status=201)


class PublicRequestsView(PublicView):
    """The same for several entries and kits at once: contact data once, and in ``items`` each with its period."""

    throttle_classes = (RequestThrottle,)

    def post(self, request, token):
        collection = self.get_collection(token)
        if not accepts_requests(collection):
            raise Http404
        return Response({"token": create_request_for_several(collection, request.data)}, status=201)


class PublicEntryBusyView(PublicView):
    """The days on which no piece of an entry is free, without a reason. Only if the owner shows them."""

    def get(self, request, token, public_id):
        collection = self.get_collection(token)
        item = collection.public_items().filter(public_id=public_id).select_related("entry").first()
        if item is None or collection.period_info != PeriodInfo.CALENDAR or not accepts_requests(collection):
            raise Http404
        return Response(busy_days(item.entry))


class PublicKitBusyView(PublicView):
    """The same for a kit: the days on which it isn't complete."""

    def get(self, request, token, public_id):
        collection = self.get_collection(token)
        if collection.period_info != PeriodInfo.CALENDAR or not accepts_requests(collection):
            raise Http404
        for row, kit in collection_kits(collection, public=True):
            if row.public_id == public_id:
                return Response(kit_busy_days(kit))
        raise Http404


class PublicRequestStatusView(PublicView):
    """The visitor's private link: GET shows what became of the request, DELETE withdraws it while it is open."""

    def get(self, request, token):
        return Response(RequestStatusSerializer(load_states([get_request_by_token(token)])[0]).data)

    def delete(self, request, token):
        withdraw_request(get_request_by_token(token))
        return Response(status=204)
