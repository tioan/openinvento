"""Draw an ODL payload into the JPEG the OpenEPaperLink access point expects.

The access point decodes only non-progressive JPEG, at exactly the tag's resolution,
and does its own colour reduction (``dither``: 0 off, 1 error diffusion, 2 ordered).
We therefore render in full colour and only make sure the JPEG is lossy-friendly:
high quality, no chroma subsampling, so that nearest-colour matching on the access
point still lands on the pure black, white and red of text and rules.
"""

import asyncio
import io
import threading

from odl_layout import layout
from odl_renderer import generate_image
from PIL import Image

JPEG_QUALITY = 95


def render_payload(payload, width, height):
    """Lay out and draw ``payload`` on a white ``width`` x ``height`` canvas (RGB)."""
    elements = layout(payload, width, height)
    image = _run(
        generate_image(
            width=width,
            height=height,
            elements=elements,
            background="white",
            accent_color="red",
        )
    )
    flat = Image.new("RGB", image.size, "white")
    flat.paste(image, mask=image.getchannel("A") if image.mode == "RGBA" else None)
    return flat


def to_jpeg(image, rotate=0):
    """Encode as the access point wants it. ``rotate`` is a clockwise multiple of 90 degrees."""
    if rotate % 90:
        raise ValueError("rotate must be a multiple of 90 degrees.")
    if rotate % 360:
        image = image.rotate(-rotate, expand=True)
    buffer = io.BytesIO()
    image.convert("RGB").save(
        buffer,
        "JPEG",
        quality=JPEG_QUALITY,
        subsampling=0,
        progressive=False,
        optimize=False,
    )
    return buffer.getvalue()


def _run(coroutine):
    """Run a coroutine to completion from sync code, also when called under a running event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    outcome = {}

    def target():
        try:
            outcome["value"] = asyncio.run(coroutine)
        except BaseException as exc:  # re-raised in the caller's thread
            outcome["error"] = exc

    thread = threading.Thread(target=target)
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]
