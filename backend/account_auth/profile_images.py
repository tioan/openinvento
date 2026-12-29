"""Pictures of users: how they are stored, and who sees them.

A picture shows who somebody is, just like the name. So whoever leaves out a name for a reader leaves out the picture
too, and nobody gets one without signing in.
"""

import io
import uuid
from functools import cached_property

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.urls import reverse
from PIL import Image, ImageOps

from inventory.models import delete_after_commit, validate_pure_image
from inventory.public_images import rgb_profile
from inventory.serializers import trusted_media_url
from openinvento.api_errors import ApiError, api_error

from .models import CustomUser
from .permissions import is_instance_admin
from .roles import memberships_for

# Width and height in pixels. Sharp up to 100 pixels on a phone.
PROFILE_IMAGE_SIZE = 320


# region Storing

def clean_picture(file):
    """The middle of a JPEG or PNG as a small square JPEG without metadata, or an error for the client."""
    if not isinstance(file, UploadedFile):
        raise api_error(ApiError.FILE_REQUIRED)
    if file.size > settings.MAX_FILE_SIZE:
        raise api_error(ApiError.FILE_TOO_LARGE)
    try:
        validate_pure_image(file)
        with Image.open(file) as original:
            color_profile = rgb_profile(original)
            # Loads large JPEGs at a reduced size, which is faster.
            original.draft(None, (PROFILE_IMAGE_SIZE, PROFILE_IMAGE_SIZE))
            image = ImageOps.exif_transpose(original).convert("RGBA")
        size = min(PROFILE_IMAGE_SIZE, *image.size)
        image = ImageOps.fit(image, (size, size), Image.Resampling.LANCZOS)
        picture = Image.new("RGB", image.size, "white")
        picture.paste(image, mask=image.getchannel("A"))
        output = io.BytesIO()
        picture.save(output, format="JPEG", quality=85, icc_profile=color_profile)
    except (ValidationError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise api_error(ApiError.INVALID_IMAGE) from None
    return ContentFile(output.getvalue(), name=f"{uuid.uuid4()}.jpg")


def set_picture(user, file):
    """Store an uploaded picture in place of the one the user has."""
    picture = clean_picture(file)
    storage = CustomUser._meta.get_field("image").storage
    name = storage.save(f"profile_images/{picture.name}", picture)
    try:
        _replace(user, name)
    except BaseException:
        storage.delete(name)
        raise


def remove_picture(user):
    _replace(user, None)


@transaction.atomic
def _replace(user, name):
    stored = CustomUser.objects.select_for_update().only("image").get(pk=user.pk)
    delete_after_commit(stored.image)
    user.image = name
    user.save(update_fields=["image"])


@receiver(post_delete, sender=CustomUser)
def delete_picture_file(sender, instance, **kwargs):
    delete_after_commit(instance.image)

# endregion Storing


# region Seeing

def visible_people(viewer):
    """Whose picture somebody may see: their own, those of people in the same inventories, and administrators all."""
    if is_instance_admin(viewer):
        return CustomUser.objects.all()
    shared = memberships_for("read").filter(customuser=viewer).values("inventory")
    return CustomUser.objects.filter(Q(pk=viewer.pk) | Q(inventories__in=shared))


def may_see_file(viewer, path):
    """Whether this file in the media folder is a picture the user may see."""
    return visible_people(viewer).filter(image=path).exists()


class ProfileImages:
    """The addresses of the pictures the user of a request may see. Asks the database once, and only if needed."""

    def __init__(self, request):
        self.request = request

    @cached_property
    def _files(self):
        people = visible_people(self.request.user).exclude(image=None).exclude(image="")
        return dict(people.values_list("pk", "image"))

    def address(self, user_id):
        """None without a picture, or if the user of the request may not see it."""
        file = self._files.get(user_id)
        return trusted_media_url(self.request, reverse("media", kwargs={"path": file})) if file else None


def images_in(context):
    """The ProfileImages of a serializer context with ``request``. Kept there, so that a list asks the database once."""
    return context.setdefault("profile_images", ProfileImages(context["request"]))

# endregion Seeing
