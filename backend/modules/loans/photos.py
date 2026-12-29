"""Photos of how something came back."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

from inventory.models import strip_image_metadata, validate_pure_image
from inventory.public_images import MAX_PUBLIC_IMAGE_SIZE
from openinvento.api_errors import ApiError, api_error

PNG_START = b"\x89PNG"


def clean_photo(uploaded):
    """The uploaded JPEG or PNG without metadata, scaled down like the photos of entries, or an error for the client."""
    if uploaded is None:
        raise api_error(ApiError.FILE_REQUIRED)
    if uploaded.size > settings.MAX_FILE_SIZE:
        raise api_error(ApiError.FILE_TOO_LARGE)
    try:
        validate_pure_image(uploaded)
        content = strip_image_metadata(uploaded, MAX_PUBLIC_IMAGE_SIZE).read()
    except (ValidationError, OSError, SyntaxError, ValueError):
        raise api_error(ApiError.INVALID_IMAGE) from None
    # The name of the upload may claim another format.
    return ContentFile(content, name="photo.png" if content.startswith(PNG_START) else "photo.jpg")
