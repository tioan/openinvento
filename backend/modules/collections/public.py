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

from .models import Collection, CollectionEntry

# Longest side in pixels of the images visitors get; the web app scales entry photos to the same size.
MAX_IMAGE_SIZE = 1600


class PublicEntrySerializer(serializers.ModelSerializer):
    """One entry of a public collection. Everything listed here is visible to anyone with the link."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    name = serializers.CharField(source="entry.name", read_only=True)
    image = serializers.SerializerMethodField()
    # "available" or "lent_out", or null while the loans module is disabled.
    availability = serializers.SerializerMethodField()

    class Meta:
        model = CollectionEntry
        fields = ("id", "name", "image", "availability")
        read_only_fields = fields

    def get_image(self, item):
        if not item.entry.image:
            return None
        return reverse("collection-public-entry-image", args=(item.collection.public_token, item.public_id))

    def get_availability(self, item):
        return self.context["availability"].get(item.entry_id)


class PublicCollectionSerializer(serializers.ModelSerializer):
    """A public collection. Everything listed here is visible to anyone with the link."""

    cover = serializers.SerializerMethodField()
    entries = serializers.SerializerMethodField()

    class Meta:
        model = Collection
        fields = ("name", "description", "cover", "entries")
        read_only_fields = fields

    def get_cover(self, collection):
        return reverse("collection-public-cover", args=(collection.public_token,)) if collection.cover else None

    def get_entries(self, collection):
        items = list(collection.public_items().select_related("entry", "collection"))
        availability = get_availability(item.entry for item in items)
        return PublicEntrySerializer(items, many=True, context={**self.context, "availability": availability}).data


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
