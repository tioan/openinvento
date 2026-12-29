"""Text in PDF files that members entered, so it can be in any script.

PDF files bring their own fonts, and no single font has everything. DejaVu Sans has Latin, Greek and Cyrillic letters
and many symbols. WenQuanYi Micro Hei has Chinese, Japanese and Korean ones. It is large, so it isn't in the repository:
the container image has it as a package, and elsewhere CJK_FONT_PATH can name it.

Scripts that are written from right to left or join their letters would come out wrong, and emoji are in neither font.
Instead of drawing nonsense, Text says that something is missing, so the document can tell where to find it.
"""

import os
import re
import unicodedata
from functools import cache
from html import escape
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont

FONTS = Path(__file__).resolve().parent / "fonts"
CJK_FONT_PATH = os.getenv("CJK_FONT_PATH", "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")

REGULAR, BOLD, CJK = "DejaVuSans", "DejaVuSans-Bold", "WenQuanYi"
# Stands for characters that can't be drawn. DejaVu Sans has it.
MISSING = "□"
_RIGHT_TO_LEFT = {"R", "AL", "AN"}
_VARIATION_SELECTOR = re.compile("[\ufe00-\ufe0f]")


@cache
def _register(name, path):
    """The characters of a font that is ready to use, or nothing if there is no such font."""
    try:
        font = TTFont(name, str(path))
    except TTFError:
        return frozenset()
    pdfmetrics.registerFont(font)
    return frozenset(font.face.charToGlyph)


def register_fonts():
    """Has to run before a document uses REGULAR or BOLD."""
    _register(REGULAR, FONTS / "DejaVuSans.ttf")
    _register(BOLD, FONTS / "DejaVuSans-Bold.ttf")
    pdfmetrics.registerFontFamily(REGULAR, normal=REGULAR, bold=BOLD, italic=REGULAR, boldItalic=BOLD)


def _font_for(character):
    """The other font a character needs, "" for the one of the paragraph, or None if it can't be drawn."""
    if unicodedata.bidirectional(character) in _RIGHT_TO_LEFT:
        return None
    regular = ord(character) in _register(REGULAR, FONTS / "DejaVuSans.ttf")
    bold = ord(character) in _register(BOLD, FONTS / "DejaVuSans-Bold.ttf")
    if regular or bold:
        # Each of them has a few characters that the other one doesn't.
        return "" if regular and bold else REGULAR if regular else BOLD
    return CJK if ord(character) in _register(CJK, CJK_FONT_PATH) else None


def markup(text):
    """Text for a Paragraph in REGULAR or BOLD, and whether all of it can be drawn."""
    text = _VARIATION_SELECTOR.sub("", unicodedata.normalize("NFC", text))
    # Runs of characters in the same font.
    runs = []
    for character in text:
        category = unicodedata.category(character)
        if category == "Cf":
            # Invisible, like the joiners in emoji.
            continue
        if category in ("Cc", "Zl", "Zp"):
            character = " "
        # A space in the middle of a run doesn't end it.
        font = runs[-1][0] if character == " " and runs else _font_for(character)
        if runs and runs[-1][0] == font:
            runs[-1][1].append(character)
        else:
            runs.append((font, [character]))
    parts = []
    for font, characters in runs:
        run = "".join(characters)
        if font is None:
            parts.append(MISSING + (" " if run.endswith(" ") else ""))
        else:
            parts.append(f'<font name="{font}">{escape(run, quote=False)}</font>' if font else escape(run, quote=False))
    return "".join(parts), all(font is not None for font, _ in runs)
