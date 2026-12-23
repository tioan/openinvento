"""Photos for people who aren't signed in.

A stored photo can hold metadata, for example the coordinates of where it was taken. Views without a
login therefore only send a stored file that is known to be clean, otherwise the copy made here.
"""

import io

from django.http import Http404, HttpResponse
from PIL import Image, ImageOps

# Longest side in pixels; the web app scales entry photos to the same size.
MAX_PUBLIC_IMAGE_SIZE = 1600
# The same for the small version of a photo, for lists and cards. Sharp up to a width of 240 pixels on a phone.
SMALL_IMAGE_SIZE = 480


def _apply_orientation(image):
    """Turn the pixels the way the EXIF data says, as the copy no longer has that data."""
    try:
        return ImageOps.exif_transpose(image)
    except Exception:
        # Pillow raises all kinds of errors for damaged EXIF data. The picture itself is fine.
        return image


def rgb_profile(image):
    """The color profile of a picture, or None. Those for gray or CMYK pictures don't fit once it is stored as RGB."""
    profile = image.info.get("icc_profile")
    return profile if profile and profile[16:20] == b"RGB " else None


def public_entry_image_response(entry, small=False):
    """The photo of an entry: the stored file if it is clean, otherwise a copy without metadata."""
    if small and entry.image_small:
        try:
            return _stored_image_response(entry.image_small)
        except Http404:
            # Two changes at the same moment can leave the name of a deleted file. The photo itself is still there.
            pass
    if small or not entry.image_is_clean:
        return public_image_response(entry.image, SMALL_IMAGE_SIZE if small else MAX_PUBLIC_IMAGE_SIZE)
    return _stored_image_response(entry.image)


def public_photo_response(photo, small=False):
    """A further photo of an article (EntryPhoto), or a 404 if it isn't public."""
    if not photo.is_public:
        raise Http404
    return _stored_image_response(photo.image_small if small else photo.image)


def _stored_image_response(stored):
    try:
        with stored.open("rb") as image_file:
            content = image_file.read()
    except OSError:
        raise Http404 from None
    # Not a FileResponse, which would tell visitors the name of the stored file.
    image_format = "png" if content.startswith(b"\x89PNG") else "jpeg"
    return HttpResponse(content, content_type=f"image/{image_format}")


def public_image_response(image_file, max_size=MAX_PUBLIC_IMAGE_SIZE):
    """A new JPEG or PNG with only the picture and its color profile, or a 404 if the file can't be read."""
    try:
        with image_file.open("rb") as source, Image.open(source) as original:
            image_format = "PNG" if original.format == "PNG" else "JPEG"
            # Loads large JPEGs at a reduced size, which is faster.
            original.draft(None, (max_size, max_size))
            original.load()
            icc_profile = original.info.get("icc_profile")
            image = _apply_orientation(original)
            image.thumbnail((max_size, max_size))
            # Pillow writes some of these back into the new file.
            transparency = image.info.get("transparency")
            image.info = {} if transparency is None else {"transparency": transparency}
            options = {"icc_profile": icc_profile} if icc_profile else {}
            if image_format == "JPEG":
                options["quality"] = 85
            output = io.BytesIO()
            image.save(output, format=image_format, **options)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise Http404 from None
    return HttpResponse(output.getvalue(), content_type=f"image/{image_format.lower()}")
