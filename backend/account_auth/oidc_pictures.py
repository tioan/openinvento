"""Profile pictures from the OpenID provider: which address may be asked, and when its picture is used.

The address comes from the provider, with some providers even from a profile that users edit themselves. Without
limits, it could make the server send requests to other systems of its network. So only the origin of OIDC_ISSUER is
asked, which the server talks to at every login anyway.

What the user does here wins: an uploaded picture stays, and a removed one only comes back when the provider has
another one. Both work by remembering at the identity what was fetched last, and the file it became.
"""

import hashlib
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction

from .models import CustomUser, OIDCIdentity
from .profile_images import remove_picture, set_picture

# Printable ASCII without space and backslash, which programs read in different ways.
_PLAIN_ADDRESS = re.compile(r"[!-\[\]-~]+")
_DEFAULT_PORTS = {"https": 443, "http": 80}


class PictureError(ValueError):
    """Why a picture isn't used, in words that say nothing about its address and may be logged."""


def _origin(address):
    parsed = urlsplit(address)
    return parsed.scheme, parsed.hostname, parsed.port or _DEFAULT_PORTS.get(parsed.scheme)


def require_provider_origin(address, name):
    """Refuse an address outside of the provider."""
    if not isinstance(address, str) or not _PLAIN_ADDRESS.fullmatch(address):
        raise PictureError(f"{name} is not a plain address")
    parsed = urlsplit(address)
    if parsed.username is not None or parsed.password is not None or _origin(address) != _origin(settings.OIDC_ISSUER):
        raise PictureError(f"{name} is not at the address of OIDC_ISSUER")


@transaction.atomic
def take_picture(user, subject, content):
    """Use what the provider has now, None for no picture, unless the user decided otherwise here."""
    # Both are locked and read again: a second login or an upload can run at the same time.
    user = CustomUser.objects.select_for_update().get(pk=user.pk)
    identity = OIDCIdentity.objects.select_for_update().get(issuer=settings.OIDC_ISSUER, subject=subject)
    content_hash = hashlib.sha256(content).hexdigest() if content else ""
    if content_hash == identity.picture_hash:
        return
    is_from_provider = bool(user.image) and user.image.name == identity.picture_file
    if content and (is_from_provider or not user.image):
        set_picture(user, SimpleUploadedFile("picture", content))
        identity.picture_file = user.image.name
    elif not content and is_from_provider:
        remove_picture(user)
        identity.picture_file = ""
    identity.picture_hash = content_hash
    identity.save(update_fields=["picture_hash", "picture_file"])
