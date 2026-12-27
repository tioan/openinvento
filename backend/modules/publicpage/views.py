from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import (
    READ_EDIT,
    InventoryAccessMixin,
    publishing_action,
)
from account_auth.roles import members_who_may
from account_auth.services import notify_users
from inventory.models import Inventory, InventoryEntry
from inventory.public_images import public_entry_image_response, public_photo_response
from inventory.views import CodeLookupView
from openinvento.changed_fields import ChangedFieldsMixin
from openinvento.throttling import AnonRateThrottle

from .models import PublicPage


class PublicPageSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = PublicPage
        fields = ("show_name", "show_photo", "allow_contact", "note")


class PublicPageSettingsView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """Settings for one entry: GET reads them, PUT turns the public page on or updates it, DELETE turns it off."""

    api_key_scope = READ_WRITE
    required_action = READ_EDIT
    permission_classes = (IsAuthenticated,)

    def get_entry(self, request, entry_uuid):
        inventories = self.get_accessible_inventories()
        return self.require_role(get_object_or_404(InventoryEntry.with_archived, uuid=entry_uuid, inventory__in=inventories))

    def get(self, request, entry_uuid):
        page = get_object_or_404(PublicPage, entry=self.get_entry(request, entry_uuid))
        return Response(PublicPageSerializer(page).data)

    def put(self, request, entry_uuid):
        entry = self.get_entry(request, entry_uuid)
        page = PublicPage.objects.filter(entry=entry).first()
        serializer = PublicPageSerializer(page, data=request.data)
        serializer.is_valid(raise_exception=True)
        changed = {name: value for name, value in serializer.validated_data.items() if getattr(page, name, None) != value}
        self.require_role(entry, publishing_action(changed) if page else "publish")
        serializer.save(entry=entry)
        return Response(serializer.data)

    def delete(self, request, entry_uuid):
        PublicPage.objects.filter(entry=self.get_entry(request, entry_uuid)).delete()
        return Response(status=204)


def get_public_entry(inventory=None, identifier=None, code=None):
    """The opted-in entry for a scan URL, /i/<inventory>/<identifier> or /i/<code> with a label code.

    Unknown codes and entries without opt-in get the same 404.
    """
    if code is not None:
        entry = CodeLookupView.find_by_label_code(code, Inventory.objects.all())
    else:
        entry = CodeLookupView.find_by_inventory_and_identifier(identifier, inventory, Inventory.objects.all())
    if entry is None or not entry.is_present:
        raise Http404
    page = PublicPage.objects.filter(entry=entry).select_related("entry__inventory").first()
    if page is None:
        raise Http404
    return page


class PublicView(APIView):
    # DRF views are exempt from LoginRequiredMiddleware. No session: the page looks the same to everybody, and anonymous POSTs need no CSRF token.
    authentication_classes = ()
    permission_classes = (AllowAny,)


class PublicPageView(PublicView):
    def get(self, request, **scan):
        page = get_public_entry(**scan)
        return Response({
            "name": page.entry.name if page.show_name else None,
            "has_photo": bool(page.show_photo and page.entry.image),
            # The further photos that members made public, in their order.
            "photos": [photo.pk for photo in page.entry.photos.all() if photo.is_public] if page.show_photo else [],
            "allow_contact": page.allow_contact,
            "note": page.note,
        })


class PublicImageThrottle(AnonRateThrottle):
    # The overview loads all photos of the article at once, so the general anonymous rate would leave some of them out.
    scope = "publicpage_image"
    rate = "600/minute"


def wants_small(request):
    """?small=1 gets the version of a photo for tiles."""
    return request.query_params.get("small") == "1"


class PublicPhotoView(PublicView):
    throttle_classes = (PublicImageThrottle,)

    def get(self, request, **scan):
        page = get_public_entry(**scan)
        if not (page.show_photo and page.entry.image):
            raise Http404
        return public_entry_image_response(page.entry, small=wants_small(request))


class PublicFurtherPhotoView(PublicView):
    throttle_classes = (PublicImageThrottle,)

    def get(self, request, photo, **scan):
        page = get_public_entry(**scan)
        if not page.show_photo:
            raise Http404
        return public_photo_response(get_object_or_404(page.entry.photos, pk=photo), small=wants_small(request))


class ContactThrottle(AnonRateThrottle):
    # Every message notifies every member who may edit, so keep it far below the general anonymous rate.
    scope = "publicpage_contact"
    rate = "5/hour"


class ContactSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=1000)
    contact = serializers.CharField(max_length=200, required=False, allow_blank=True)


class PublicContactView(PublicView):
    throttle_classes = (ContactThrottle,)

    def post(self, request, **scan):
        page = get_public_entry(**scan)
        if not page.allow_contact:
            raise Http404
        serializer = ContactSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry = page.entry
        message = serializer.validated_data["message"]
        contact = serializer.validated_data.get("contact", "")
        if contact:
            message = f"{message}\n\nContact: {contact}"
        notify_users(
            members_who_may("edit", entry.inventory),
            kind="publicpage",
            title=f"New message about {entry.name}",
            message=message,
            # Resolves to the entry's page for signed-in members, whatever its type.
            link=f"/i/{entry.inventory.identifier}/{entry.identifier}",
            metadata={"entry_uuid": str(entry.uuid), "inventory_uuid": str(entry.inventory.uuid)},
            inventory=entry.inventory,
            entry=entry,
        )
        return Response(status=204)
