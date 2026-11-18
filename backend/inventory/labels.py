"""Tape labels as images, drawn directly in printer dots.

A label printer prints whole dots, so every QR module is a whole number of dots: a module of
13.4 dots would come out as a mix of 13 and 14 and make the code harder to read. That's why the
label is drawn here dot by dot instead of being scaled from a vector drawing like the PDF.

The image covers the printable part of the tape and is oriented as the label lies on the tape:
the feed direction runs left to right, the tape width top to bottom.
"""

import re
import zipfile
from dataclasses import dataclass
from functools import cache
from io import BytesIO
from math import floor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.graphics.barcode import qrencoder

FONT_PATH = Path(__file__).resolve().parent / "fonts" / "JetBrainsMono-ExtraBold.ttf"
# JetBrains Mono metrics per em: every character advances 0.6 em, capitals are 0.73 em high.
# The fixed width makes identifiers of the same length come out the same size.
ADVANCE = 0.6
CAP_HEIGHT = 0.73
# Identifiers shorter than this are drawn as large as one of this length, not larger.
MIN_TEXT_CHARACTERS = 7
# Smallest capital height of the identifier below the QR code in the compact layout.
MIN_CAP_MM = 3.0
# Modules of blank space around the code that scanners need (ISO/IEC 18004).
QUIET_ZONE = 4


@dataclass(frozen=True)
class TapeProfile:
    """A tape width on a printer: how many dots fit across and how many of them it can print."""

    dpi: int
    tape_dots: int
    print_dots: int
    # Blank tape after the identifier in the large layout, on top of the printer's own feed margin.
    trailing_dots: int

    @property
    def offset(self) -> int:
        """Dots on each tape edge that the printer can't reach. Blank, so they count as quiet zone."""
        return (self.tape_dots - self.print_dots) // 2

    def dots(self, mm: float) -> int:
        return round(mm * self.dpi / 25.4)


# Brother TZe 36 mm on a P-touch with 360 dpi (PT-P900W Raster Command Reference, 2.3.2):
# 512 dots of tape, 454 of them printable.
TAPE_PROFILES = {
    "tze-36": TapeProfile(dpi=360, tape_dots=512, print_dots=454, trailing_dots=28),
}

# The error correction belongs to the layout. The large layout gets H for free: with the scan
# URL, version 3 at 13 dots per module is as large as version 2 at 15 dots, and survives about
# 30 % damage instead of 15 %. The compact layout shares the tape width with the identifier, so
# it stays at M, the smallest version for the URL.
LAYOUTS = {"large": "H", "compact": "M"}

# Room for the descender of the identifier below the QR code in the compact layout, so the tape
# edge doesn't cut off the tail of Q (in CODE_CHARACTERS) and make it look like 0.
# "when_needed" keeps the largest code and text and only makes room when the identifier has a
# descender, so identifiers with Q come out smaller. "always" makes every identifier the same
# size; together with MIN_CAP_MM = 3.5 the code drops to 12 dots per module for that.
DESCENDER_ROOM = "when_needed"


class LabelError(ValueError):
    pass


def qr_matrix(value: str, error_correction: str) -> list[list[bool]]:
    """The QR code's modules, encoded like the PDF's QrCodeWidget (alphanumeric mode when possible)."""
    code = qrencoder.QRCode(None, getattr(qrencoder.QRErrorCorrectLevel, error_correction))
    code.addData(value)
    code.make()
    count = code.getModuleCount()
    return [[bool(code.isDark(row, col)) for col in range(count)] for row in range(count)]


@cache
def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def descender(text: str) -> float:
    """How far the text reaches below its baseline, in em."""
    return max(font(1000).getbbox(text, anchor="ls")[3], 0) / 1000


def font_size_for_width(width: int, text: str) -> int:
    return floor(width / (max(len(text), MIN_TEXT_CHARACTERS) * ADVANCE))


def module_size_across(count: int, profile: TapeProfile) -> int:
    """Largest dots per module for a code centred across the whole tape width.

    The code stays in the printable part, and the blank tape edge counts towards its quiet zone.
    """
    best = 0
    for dots in range(1, profile.print_dots // count + 1):
        size = count * dots
        start = (profile.tape_dots - size) // 2
        if start >= profile.offset and start >= QUIET_ZONE * dots and profile.tape_dots - start - size >= QUIET_ZONE * dots:
            best = dots
    if not best:
        raise LabelError("The code doesn't fit on this tape.")
    return best


def module_size_with_text_below(count: int, profile: TapeProfile, text_room: int) -> int:
    """Largest dots per module that leaves text_room dots below the code's quiet zone on the tape."""
    best = 0
    for dots in range(1, profile.print_dots // count + 1):
        top = max(QUIET_ZONE * dots, profile.offset)
        if top + count * dots + QUIET_ZONE * dots + text_room <= profile.offset + profile.print_dots:
            best = dots
    if not best:
        raise LabelError("The code and identifier don't fit on this tape.")
    return best


def draw_modules(draw: ImageDraw.ImageDraw, matrix: list[list[bool]], dots: int, left: int, top: int) -> None:
    for row, cells in enumerate(matrix):
        for col, dark in enumerate(cells):
            if dark:
                x, y = left + col * dots, top + row * dots
                draw.rectangle([x, y, x + dots - 1, y + dots - 1], fill=0)


def render_large(value: str, identifier: str, profile: TapeProfile) -> Image.Image:
    """The code across the whole tape width, the identifier next to it along the tape."""
    matrix = qr_matrix(value, LAYOUTS["large"])
    dots = module_size_across(len(matrix), profile)
    size = len(matrix) * dots
    # Drawn with the tape running top to bottom, then turned, so the identifier reads along the tape.
    left = (profile.tape_dots - size) // 2
    top = QUIET_ZONE * dots
    font_size = font_size_for_width(size, identifier)
    baseline = top + size + QUIET_ZONE * dots + CAP_HEIGHT * font_size
    length = round(baseline + max(profile.trailing_dots, descender(identifier) * font_size))
    image = Image.new("L", (profile.tape_dots, length), 255)
    draw = ImageDraw.Draw(image)
    draw_modules(draw, matrix, dots, left, top)
    draw.text((profile.tape_dots / 2, baseline), identifier, font=font(font_size), fill=0, anchor="ms")
    printable = image.crop((profile.offset, 0, profile.offset + profile.print_dots, length))
    return printable.rotate(90, expand=True)


def render_compact(value: str, identifier: str, profile: TapeProfile) -> Image.Image:
    """The code at the start of the label, the identifier below it."""
    matrix = qr_matrix(value, LAYOUTS["compact"])
    count = len(matrix)
    always = descender("Q") if DESCENDER_ROOM == "always" else 0
    reserved = descender(identifier) if DESCENDER_ROOM == "when_needed" else always
    # The module size mustn't depend on the identifier, so all compact labels share one code size.
    min_cap = profile.dots(MIN_CAP_MM)
    dots = module_size_with_text_below(count, profile, round(min_cap * (CAP_HEIGHT + always) / CAP_HEIGHT))
    size = count * dots
    top = max(QUIET_ZONE * dots, profile.offset)
    text_top = top + size + QUIET_ZONE * dots
    # One dot of air to the edge of the printable part, so even a descender ends on the tape.
    room = profile.offset + profile.print_dots - text_top - 1
    font_size = min(font_size_for_width(size, identifier), floor(room / (CAP_HEIGHT + reserved)))
    cap = CAP_HEIGHT * font_size
    baseline = text_top + cap + (room - cap - reserved * font_size) / 2
    length = size + 2 * QUIET_ZONE * dots
    image = Image.new("L", (length, profile.tape_dots), 255)
    draw = ImageDraw.Draw(image)
    draw_modules(draw, matrix, dots, QUIET_ZONE * dots, top)
    draw.text((length / 2, baseline), identifier, font=font(font_size), fill=0, anchor="ms")
    return image.crop((0, profile.offset, length, profile.offset + profile.print_dots))


RENDERERS = {"large": render_large, "compact": render_compact}


def render_label(value: str, identifier: str, layout: str, tape: str) -> Image.Image:
    """One label as a black and white image: value in the QR code, identifier printed next to it."""
    image = RENDERERS[layout](value, identifier, TAPE_PROFILES[tape])
    # Anti-aliased text edges become black or white: the printer has no grey.
    return image.point(lambda level: 255 if level >= 128 else 0).convert("1")


def label_png(value: str, identifier: str, layout: str, tape: str) -> bytes:
    profile = TAPE_PROFILES[tape]
    buffer = BytesIO()
    render_label(value, identifier, layout, tape).save(buffer, format="PNG", dpi=(profile.dpi, profile.dpi))
    return buffer.getvalue()


def labels_zip(labels: list[tuple[str, str]], layout: str, tape: str) -> bytes:
    """Several labels as PNG files in one ZIP archive, one file per (value, identifier)."""
    buffer = BytesIO()
    names: set[str] = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for value, identifier in labels:
            stem = re.sub(r"[^0-9A-Za-z_-]+", "_", identifier) or "label"
            name, number = f"{stem}.png", 2
            while name in names:
                name, number = f"{stem}-{number}.png", number + 1
            names.add(name)
            archive.writestr(name, label_png(value, identifier, layout, tape))
    return buffer.getvalue()
