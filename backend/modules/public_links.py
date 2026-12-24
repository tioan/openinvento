"""Shared by modules that show something to people without an account: a secret link, and the member who owns it.

Whoever has the link sees the page. Without a current owner, a member of the inventory, it counts as private.
"""

import secrets

from django.db import models
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from account_auth.models import CustomUser


def generate_public_token():
    return secrets.token_urlsafe(16)


class PublicLinkQuerySet(models.QuerySet):
    """For a model with OwnedPublicLink."""

    def publicly_visible(self):
        """Those whose public link works, see is_publicly_visible()."""
        members = CustomUser.inventories.through.objects.filter(
            inventory_id=models.OuterRef("inventory_id"), customuser_id=models.OuterRef("owner_id"),
        )
        return self.filter(models.Exists(members), is_public=True, public_token__isnull=False)


class OwnedPublicLink:
    """For a model with the fields inventory, owner, is_public, public_token and updated_at.

    public_token is null as long as there is no link. It is kept while the page is private, so the same link works
    again later. Only the fields that change are written: a full save could undo someone else's change.
    """

    def current_owner_id(self):
        """The owner's id, or None when there is none or they are no longer a member of the inventory."""
        if self.owner_id and self.inventory.users.filter(pk=self.owner_id).exists():
            return self.owner_id
        return None

    def is_publicly_visible(self):
        """Whether the public link works: without a current owner the page counts as private."""
        return bool(self.is_public and self.public_token and self.current_owner_id() is not None)

    def set_public(self, is_public):
        self.is_public = is_public
        if is_public:
            # Set only where there is none, so that a link replaced in the meantime never comes back.
            type(self).objects.filter(pk=self.pk, public_token=None).update(public_token=generate_public_token())
        self.save(update_fields=("is_public", "updated_at"))

    def replace_link(self):
        """The old link stops working at once."""
        self.public_token = generate_public_token()
        self.save(update_fields=("public_token", "updated_at"))

    def transfer_to(self, member_uuid):
        """Pass it on to another member. False if there is no such member."""
        new_owner = self.inventory.users.filter(uuid=member_uuid).first()
        if new_owner is None:
            return False
        self.owner = new_owner
        self.save(update_fields=("owner", "updated_at"))
        return True

    def take_over(self, user, keep_link, **changes):
        """Make the user the owner if the owner is gone, and the page private. False if there is an owner.

        The old link works again once the new owner makes the page public. Without keep_link, the next one is new.
        """
        changes |= {"owner": user, "is_public": False, "updated_at": timezone.now()}
        if not keep_link:
            changes["public_token"] = None
        if self.current_owner_id() is not None:
            return False
        # Only if nobody took it over in the meantime.
        return bool(type(self).objects.filter(pk=self.pk, owner_id=self.owner_id).update(**changes))


class TransferSerializer(serializers.Serializer):
    owner = serializers.UUIDField()


class TakeOverSerializer(serializers.Serializer):
    keep_link = serializers.BooleanField(default=False)


class PublicView(APIView):
    """A view for visitors, who are found by the link they have."""

    # DRF views are exempt from LoginRequiredMiddleware. No session: the page looks the same to everybody.
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        # No copies in browsers or proxies that outlive the public page, and none in search engines.
        response["Cache-Control"] = "private, no-store"
        response["X-Robots-Tag"] = "noindex"
        # The address holds the secret part of a link.
        response["Referrer-Policy"] = "no-referrer"
        return response
