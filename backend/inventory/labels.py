"""Labels for label printers as images, drawn directly in printer dots.

A label printer prints whole dots, so every QR module is a whole number of dots: a module of
13.4 dots would come out as a mix of 13 and 14 and make the code harder to read. That's why the
label is drawn here dot by dot instead of being scaled from a vector drawing like the PDF.

The image covers the printable part of the tape and is oriented as the label lies on the tape:
the feed direction runs left to right, the tape width top to bottom.

Labels with a fixed size, like die-cut labels on a roll, give an image of exactly their printable
part, with the long side running left to right. Which side lies across the print head follows from
the medium: its width_mm is the side across the head, its length_mm the side along the feed.
"""

import re
import unicodedata
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from io import BytesIO
from math import ceil, floor
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont
from reportlab.graphics.barcode import qrencoder
from reportlab.pdfbase.ttfonts import TTFontFile

FONT_PATH = Path(__file__).resolve().parent / "fonts" / "JetBrainsMono-ExtraBold.ttf"
# JetBrains Mono metrics per em: every character advances 0.6 em, capitals are 0.73 em high.
# The fixed width makes identifiers of the same length come out the same size.
ADVANCE = 0.6
CAP_HEIGHT = 0.73
# Top of capitals with round letters like G or O, a little above CAP_HEIGHT, in em.
CAP_TOP = 0.74
# Two lines of the identifier: from one baseline to the next, in em. The identifier has no accents.
IDENTIFIER_PITCH = CAP_HEIGHT + 0.3
# Two lines of the name: room for accents above capitals (Ä reaches 1 em) and tails below the line.
NAME_ASCENT = 1.01
NAME_DESCENT = 0.2
NAME_PITCH = NAME_ASCENT + NAME_DESCENT
# Identifiers shorter than this are drawn as large as one of this length, not larger.
MIN_TEXT_CHARACTERS = 7
# Smallest capital height of the identifier below the QR code in the compact layout.
MIN_CAP_MM = 3.0
# Modules of blank space around the code that scanners need (ISO/IEC 18004).
QUIET_ZONE = 4
# On narrow tape the code fills the tape width, and the blank space up to the tape edge may be a
# little less than QUIET_ZONE: 3.5 modules read reliably in the test prints on 9 mm tape. With 3.3
# a URL fits on the 12 mm label of the Niimbot D110 with modules of 3 dots.
NARROW_EDGE_QUIET_ZONE = 3.3
# Blank tape before the code in the narrow layout, about the printer's 1 mm feed margin.
NARROW_LEAD_MM = 1.0
# The entry's name: at most two lines of this length, with capitals at most this high.
MAX_NAME_LINE_MM = 60.0
MAX_NAME_CAP_MM = 4.0
# A label with a fixed length can't grow with the name. The name gets smaller there instead, but
# its capitals stay at least this high, so it can still be read.
MIN_NAME_CAP_MM = 2.0
# A name that is cut off needs room for this many characters in a line. With less it is left off:
# one or two letters and an ellipsis don't tell which entry it is.
MIN_NAME_LINE_CHARACTERS = 3
# The least space between the code, the texts and the ends of a label with a fixed length.
MIN_FIXED_GAP_MM = 1.5
# The least space above the identifier and below the name when they are one below the other, so that a print that
# is a little off doesn't lose the top of the text.
MIN_STACK_EDGE_MM = 0.5
# The names of what is in a box, shelf or area: capitals at least this high, in columns that together are
# at most this long.
MIN_LINE_CAP_MM = 2.0
MAX_LINES_MM = 100.0
# The letter that reaches the highest and the one that reaches the deepest, for the edges of the tape.
HIGHEST_LETTER = "Ấ"
DEEPEST_LETTER = "ș"
# Characters of blank tape between two of these columns.
LINES_GAP = 2
# The line between the label and these names, which on narrow tape are as large as the name before them.
RULE_MM = 0.2
# Capitals of the identifier in the narrow layout at most this high, so on wider tape it stays
# about as large as on 36 mm instead of growing with the tape.
MAX_IDENTIFIER_CAP_MM = 4.0
# On labels with a fixed size, text keeps this far from the edge of the printable part.
LABEL_EDGE_MM = 1.0
# The smallest capitals on a label with a fixed size, where text shrinks until everything fits.
MIN_LABEL_CAP_MM = 2.0


@dataclass(frozen=True)
class Media:
    """What is in a printer: how many dots fit across it and how many of them the printer can print.

    Tape is cut after the content, so a label on it is as long as it needs to be. Labels with a
    fixed size also have a length.
    """

    system: str
    width_mm: int
    dpi: int
    tape_dots: int
    print_dots: int
    # The layouts that fit on this tape, the first one is the default.
    layouts: tuple[str, ...]
    # Blank tape after the content, on top of the printer's own feed margin.
    trailing_dots: int = 28
    # Labels with a fixed size: their length along the feed, and how many dots of it the printer
    # can print. Not set for tape.
    length_mm: int | None = None
    length_dots: int | None = None
    # The smallest QR module in dots, where the prints of a printer set it. Without it
    # MIN_MODULE_MM decides, see min_module_dots.
    module_dots: int | None = None
    # Optional human-readable name for media that isn't described by the generic tape label.
    name: str | None = None

    @property
    def offset(self) -> int:
        """Dots on each tape edge that the printer can't reach. Blank, so they count as quiet zone."""
        return (self.tape_dots - self.print_dots) // 2

    @property
    def size(self) -> tuple[int, int] | None:
        """The image of a label with a fixed size in dots, long side first. None for tape."""
        if self.length_dots is None:
            return None
        return max(self.print_dots, self.length_dots), min(self.print_dots, self.length_dots)

    @property
    def kind(self) -> str:
        """What a sentence about this medium calls it."""
        return "tape" if self.length_dots is None else "label"

    @property
    def min_module_dots(self) -> int:
        """The smallest QR module on this printer in dots: MIN_MODULE_MM, in at least MIN_MODULE_DOTS."""
        if self.module_dots is not None:
            return self.module_dots
        return max(MIN_MODULE_DOTS, ceil(MIN_MODULE_MM * self.dpi / 25.4))

    def dots(self, mm: float) -> int:
        return round(mm * self.dpi / 25.4)


WIDE_LAYOUTS = ("large", "compact")
MEDIUM_LAYOUTS = ("large", "narrow")
NARROW_LAYOUTS = ("narrow",)
FIXED_LAYOUTS = ("beside",)

# Brother TZe tape on a P-touch with a 360 dpi head, like the PT-P900W (Raster Command Reference,
# 2.3.2). The IDs name the tape, its width and the printer's resolution, so the same tape on a
# 180 dpi P-touch would be another entry. On 24 and 18 mm an identifier below or beside the code
# gets smaller than 3 mm, so these tapes offer the narrow layout instead of compact. On 12 and 9 mm
# the code needs the whole tape width, so the identifier goes next to it.
MEDIA = {
    "tze-36-360": Media("tze", 36, 360, tape_dots=512, print_dots=454, layouts=WIDE_LAYOUTS),
    "tze-24-360": Media("tze", 24, 360, tape_dots=340, print_dots=320, layouts=MEDIUM_LAYOUTS),
    "tze-18-360": Media("tze", 18, 360, tape_dots=255, print_dots=234, layouts=MEDIUM_LAYOUTS),
    "tze-12-360": Media("tze", 12, 360, tape_dots=170, print_dots=150, layouts=NARROW_LAYOUTS),
    "tze-9-360": Media("tze", 9, 360, tape_dots=128, print_dots=106, layouts=NARROW_LAYOUTS),
    # Labels with a fixed size. The ID names the system, width x length in mm and the resolution.
    # Brother DK labels on a QL with a 300 dpi head (Raster Command Reference, print area).
    "dk-62x29-300": Media("dk", 62, 300, tape_dots=732, print_dots=696, layouts=FIXED_LAYOUTS, length_mm=29, length_dots=271),
    "dk-29x90-300": Media("dk", 29, 300, tape_dots=342, print_dots=306, layouts=FIXED_LAYOUTS, length_mm=90, length_dots=991),
    "dk-17x54-300": Media("dk", 17, 300, tape_dots=201, print_dots=165, layouts=FIXED_LAYOUTS, length_mm=54, length_dots=566),
    # Niimbot labels at 203 dpi, 8 dots per mm. The head of the B1 has 384 dots, so it prints 48 mm
    # of a label that is 50 mm wide.
    "niimbot-50x30-203": Media("niimbot", 50, 203, tape_dots=400, print_dots=384, layouts=FIXED_LAYOUTS, length_mm=30, length_dots=240),
    # The 12 x 40 mm label of the Niimbot D110, as upstream PRs #363 and #388 have it: the narrow
    # layout of tape on a fixed length. Modules of 3 dots leave room for 47 characters in the code
    # on its 96 dots, a longer URL doesn't fit.
    "niimbot-d110-12-203": Media(
        "niimbot", 12, 203, tape_dots=96, print_dots=96, layouts=NARROW_LAYOUTS, length_mm=40, length_dots=320, module_dots=3,
        name="Niimbot 12 mm × 40 mm (203 dpi)",
    ),
}
DEFAULT_MEDIA = "tze-36-360"
# Labels in one request, so a download stays a few megabytes and a few seconds.
MAX_LABELS = 200

# Error correction levels from the most to the least robust. Each label gets the first one whose
# code still fits with modules of at least Media.min_module_dots: labels get scratched and partly
# covered, and on tape a higher level often costs nothing. On 36 mm, for example, version 3 with
# H is as large as version 2 with M.
ERROR_CORRECTIONS = ("H", "Q", "M", "L")
# Smallest module that phone cameras read reliably in the test prints: 0.28 mm, 4 dots at 360 dpi.
# A printer with a coarser head needs fewer dots for that size, but never fewer than three, so a
# dot that prints a little wide or thin doesn't change a module by half.
MIN_MODULE_MM = 0.28
MIN_MODULE_DOTS = 3


@dataclass(frozen=True)
class LabelContent:
    # What the QR code holds, see qr_code_value().
    value: str
    # The code as printed: the label code in its grouping, or the identifier, see printed_code().
    identifier: str
    # The entry's name, printed after the code and identifier when set.
    name: str = ""
    # The printed code is a label code: its hyphens only group it, see identifier_lines().
    label_code: bool = False
    # Names below each other after everything else, and how many more there are, printed as "+12".
    lines: tuple[str, ...] = ()
    more: int = 0


class LabelError(ValueError):
    """A label that can't be rendered. A code names the reason for clients; characters lists what the font can't draw."""

    def __init__(self, message: str, code: str | None = None, characters: str | None = None):
        super().__init__(message)
        self.code = code
        self.characters = characters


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


def accent(text: str, font_size: int = 1000) -> float:
    """How far the text reaches above its capitals, like the accent of Á, in dots at font_size.

    Without a font size in thousandths of an em, to size a font before it is known.
    """
    above = -font(font_size).getbbox(text, anchor="ls")[1] - CAP_TOP * font_size
    # A dot of hinting is no accent. An accent gets a dot of air for the anti-aliased edge.
    return ceil(above) + 1 if above > 1 else 0


def font_size_for_width(width: int, text: str) -> int:
    return floor(width / (max(len(text), MIN_TEXT_CHARACTERS) * ADVANCE))


def module_size_across(count: int, profile: Media, quiet_zone: float = QUIET_ZONE) -> int:
    """Largest dots per module for a code centred across the whole tape width.

    The code stays in the printable part, and the blank tape edge counts towards its quiet zone.
    """
    best = 0
    for dots in range(1, profile.print_dots // count + 1):
        size = count * dots
        start = (profile.tape_dots - size) // 2
        if start >= profile.offset and start >= quiet_zone * dots and profile.tape_dots - start - size >= quiet_zone * dots:
            best = dots
    return best


def module_size_with_text_below(count: int, profile: Media, text_room: int) -> int:
    """Largest dots per module that leaves text_room dots below the code's quiet zone on the tape."""
    best = 0
    for dots in range(1, profile.print_dots // count + 1):
        top = max(QUIET_ZONE * dots, profile.offset)
        if top + count * dots + QUIET_ZONE * dots + text_room <= profile.offset + profile.print_dots:
            best = dots
    return best


def module_size_on_label(count: int, profile: Media) -> int:
    """Largest dots per module for a code across the short side of a label with a fixed size.

    The whole quiet zone lies inside the image: where the printable part sits on a label differs
    from printer to printer, so the blank edge isn't counted on.
    """
    _, height = profile.size
    return height // (count + 2 * QUIET_ZONE)


def fit_code(value: str, profile: Media, module_size) -> tuple[list[list[bool]], int, str]:
    """The QR code with the highest error correction whose modules get at least profile.min_module_dots.

    module_size gives the largest dots per module for a code of that many modules on the label.
    """
    for level in ERROR_CORRECTIONS:
        matrix = qr_matrix(value, level)
        dots = module_size(len(matrix))
        if dots >= profile.min_module_dots:
            return matrix, dots, level
    raise LabelError(f"The code doesn't fit on this {profile.kind}.")


def draw_modules(draw: ImageDraw.ImageDraw, matrix: list[list[bool]], dots: int, left: int, top: int) -> None:
    for row, cells in enumerate(matrix):
        for col, dark in enumerate(cells):
            if dark:
                x, y = left + col * dots, top + row * dots
                draw.rectangle([x, y, x + dots - 1, y + dots - 1], fill=0)


def render_large(content: LabelContent, profile: Media) -> tuple[Image.Image, str]:
    """The code across the whole tape width, the identifier next to it along the tape."""
    value, identifier = content.value, content.identifier
    matrix, dots, level = fit_code(value, profile, lambda count: module_size_across(count, profile))
    size = len(matrix) * dots
    # Drawn with the tape running top to bottom, then turned, so the identifier reads along the tape.
    left = (profile.tape_dots - size) // 2
    top = QUIET_ZONE * dots
    font_size = font_size_for_width(size, identifier)
    # Accents above the capitals stay out of the quiet zone too.
    baseline = top + size + QUIET_ZONE * dots + CAP_HEIGHT * font_size + accent(identifier, font_size)
    length = round(baseline + max(profile.trailing_dots, descender(identifier) * font_size))
    image = Image.new("L", (profile.tape_dots, length), 255)
    draw = ImageDraw.Draw(image)
    draw_modules(draw, matrix, dots, left, top)
    draw.text((profile.tape_dots / 2, baseline), identifier, font=font(font_size), fill=0, anchor="ms")
    printable = image.crop((profile.offset, 0, profile.offset + profile.print_dots, length))
    return printable.rotate(90, expand=True), level


def render_compact(content: LabelContent, profile: Media) -> tuple[Image.Image, str]:
    """The code at the start of the label, the identifier below it."""
    value, identifier = content.value, content.identifier
    # The module size mustn't depend on the identifier, so all compact labels share one code size.
    # It leaves room for the tail of Q (in CODE_CHARACTERS) below the baseline, so the tape edge
    # can't cut it off and make Q look like 0.
    text_room = round(profile.dots(MIN_CAP_MM) * (CAP_HEIGHT + descender("Q")) / CAP_HEIGHT)
    matrix, dots, level = fit_code(value, profile, lambda count: module_size_with_text_below(count, profile, text_room))
    size = len(matrix) * dots
    top = max(QUIET_ZONE * dots, profile.offset)
    text_top = top + size + QUIET_ZONE * dots
    # One dot of air to the edge of the printable part, so even a descender ends on the tape.
    room = profile.offset + profile.print_dots - text_top - 1
    # Every identifier is placed as if it had a Q, so labels side by side line up.
    reserved = max(descender(identifier), descender("Q"))
    above = CAP_HEIGHT + accent(identifier) / 1000
    font_size = min(font_size_for_width(size, identifier), floor(room / (above + reserved)))
    cap = CAP_HEIGHT * font_size + accent(identifier, font_size)
    baseline = text_top + cap + (room - cap - reserved * font_size) / 2
    length = size + 2 * QUIET_ZONE * dots
    image = Image.new("L", (length, profile.tape_dots), 255)
    draw = ImageDraw.Draw(image)
    draw_modules(draw, matrix, dots, QUIET_ZONE * dots, top)
    draw.text((length / 2, baseline), identifier, font=font(font_size), fill=0, anchor="ms")
    return image.crop((0, profile.offset, length, profile.offset + profile.print_dots)), level


def fit_lines(lines: list[str], font_size: int, pitch: float, height: int) -> tuple[int, float, float]:
    """Font size, first baseline and line pitch in dots for lines centred across height.

    Measures the real glyphs, so accents above capitals and tails below the baseline stay on the
    tape with a dot of air to its edge, and shrinks the font if they wouldn't.
    """
    while font_size > 1:
        top = max(-font(font_size).getbbox(lines[0], anchor="ls")[1], CAP_TOP * font_size)
        bottom = max(font(font_size).getbbox(lines[-1], anchor="ls")[3], descender("Q") * font_size)
        block = top + (len(lines) - 1) * pitch * font_size + bottom
        if block <= height - 2:
            return font_size, (height - block) / 2 + top, pitch * font_size
        font_size -= 1
    raise LabelError("The text doesn't fit on this tape.")


def draw_lines(draw: ImageDraw.ImageDraw, lines: list[str], font_size: int, pitch: float, centre_x: float, height: int) -> None:
    """Lines of text, each centred on centre_x, the block centred across the printable tape."""
    font_size, baseline, step = fit_lines(lines, font_size, pitch, height)
    for index, line in enumerate(lines):
        draw.text((centre_x, baseline + index * step), line, font=font(font_size), fill=0, anchor="ms")


def split_point(text: str, index: int) -> int:
    """The index to split the text at, moved so that a combining mark stays with its letter."""
    after = next((i for i in range(index, len(text)) if not unicodedata.combining(text[i])), None)
    if after is not None:
        return after
    return next((i for i in range(index, 0, -1) if not unicodedata.combining(text[i])), len(text))


def wrap_name(text: str, width: int, *, break_long_words: bool = True, break_on_hyphens: bool = True) -> list[str]:
    """Wrap words without ever putting a combining mark at the start of a line."""
    words = text.split()
    lines: list[str] = []
    line = ""
    for word in words:
        # Match textwrap's preferred hyphen boundaries, while keeping each resulting segment whole.
        segments: list[str] = []
        for part in re.findall(r".+?-(?=.)|.+", word) if break_on_hyphens else [word]:
            # A mark after a hyphen belongs to the hyphen, so there is no break between them.
            if segments and unicodedata.combining(part[0]):
                segments[-1] += part
            else:
                segments.append(part)
        for segment_index, segment in enumerate(segments):
            separator = " " if segment_index == 0 and line else ""
            if len(line) + len(separator) + len(segment) <= width:
                line = f"{line}{separator}{segment}"
                continue
            if line:
                lines.append(line)
                line = ""
            if len(segment) <= width:
                line = segment
            elif break_long_words:
                while len(segment) > width:
                    point = split_point(segment, width)
                    lines.append(segment[:point])
                    segment = segment[point:]
                line = segment
            else:
                line = segment
    if line:
        lines.append(line)
    return lines


def identifier_lines(identifier: str, label_code: bool = False) -> list[str]:
    """The identifier in two lines, which make the label shorter than one at the same size.

    A grouped label code breaks between its groups, as evenly as they allow: G65J-JKSX gives G65J
    above JKSX, G6-5J-JK-SX gives G6-5J above JK-SX. A hyphen in any other identifier is part of it,
    so it stays at the end of the first line: ABC-DE gives ABC- above DE, which a lookup still finds.
    Anything else breaks in the middle: G65J above JKS.
    """
    if len(identifier) <= 4:
        return [identifier]
    groups = identifier.split("-")
    if len(groups) > 1:
        end = "" if label_code else "-"
        splits = [("-".join(groups[:index]) + end, "-".join(groups[index:])) for index in range(1, len(groups))]
        return list(min(splits, key=lambda lines: max(len(line) for line in lines)))
    middle = split_point(identifier, ceil(len(identifier) / 2))
    return [identifier[:middle], identifier[middle:]]


def render_narrow(content: LabelContent, profile: Media) -> tuple[Image.Image, str]:
    """The code across the whole tape width, the identifier in two lines next to it."""
    value, identifier = content.value, content.identifier
    matrix, dots, level = fit_code(value, profile, lambda count: module_size_across(count, profile, NARROW_EDGE_QUIET_ZONE))
    size = len(matrix) * dots
    if profile.length_dots is not None:
        return render_fixed_narrow(content, profile, matrix, dots, level)
    left = max(QUIET_ZONE * dots, profile.dots(NARROW_LEAD_MM))
    text_x = left + size + QUIET_ZONE * dots
    lines = identifier_lines(identifier, content.label_code)
    # The size of two lines of capitals with the tail of Q, the same for every identifier.
    font_size = min(
        floor((profile.print_dots - 2) / (CAP_TOP + IDENTIFIER_PITCH + descender("Q"))),
        floor(profile.dots(MAX_IDENTIFIER_CAP_MM) / CAP_HEIGHT),
    )
    width = text_width(lines, font_size)
    length = round(text_x + width + profile.trailing_dots)
    image = Image.new("L", (length, profile.print_dots), 255)
    draw = ImageDraw.Draw(image)
    draw_modules(draw, matrix, dots, left, (profile.tape_dots - size) // 2 - profile.offset)
    draw_lines(draw, lines, font_size, IDENTIFIER_PITCH, text_x + width / 2, profile.print_dots)
    return image, level


def text_width(lines: list[str], font_size: int) -> float:
    """Measured: a character advances by whole dots, and in a long line the difference to ADVANCE adds up."""
    return max(font(font_size).getlength(line) for line in lines)


def shows_whole_words(lines: list[str], name: str) -> bool:
    """Whether the lines hold the whole name and end between words or after a hyphen."""
    return " ".join(lines) == name or (lines[0].endswith("-") and "".join(lines) == name)


def render_fixed_narrow(content: LabelContent, profile: Media, matrix: list[list[bool]], dots: int, level: str) -> tuple[Image.Image, str]:
    """The code, the identifier and the name, with the same space between them and to both ends.

    The label can't grow with its text, so long text gets smaller, a name down to MIN_NAME_CAP_MM. If it doesn't
    fit beside the identifier even then, it goes below it, where its lines are longer. An identifier without a
    name stays on one line while its capitals are at least MIN_CAP_MM high.
    """
    length, height = profile.length_dots, profile.print_dots
    if length is None:
        raise ValueError("The tape has no fixed length.")
    size = len(matrix) * dots
    minimum_gap = max(QUIET_ZONE * dots, profile.dots(MIN_FIXED_GAP_MM))
    largest = min(
        floor((height - 2) / (CAP_TOP + IDENTIFIER_PITCH + descender("Q"))),
        floor(profile.dots(MAX_IDENTIFIER_CAP_MM) / CAP_HEIGHT),
    )

    def largest_size(lines: list[str], room: float, limit: int = largest) -> int:
        return next((points for points in range(limit, 1, -1) if text_width(lines, points) <= room), 0)

    name = normalized_name(content.name)
    two_lines = identifier_lines(content.identifier, content.label_code)
    # Each column has texts one below the other: lines, font size, pitch, and the top and height of its part of the label.
    columns: list[list[tuple[list[str], int, float, int, int]]] = []
    if name:
        room = length - size - 4 * minimum_gap
        largest_name = min(
            floor((height - 2) / (NAME_ASCENT + NAME_PITCH + NAME_DESCENT)),
            floor(profile.dots(MAX_NAME_CAP_MM) / CAP_HEIGHT),
        )
        smallest = min(largest_name, ceil(profile.dots(MIN_NAME_CAP_MM) / CAP_HEIGHT))
        difference = largest - largest_name
        for name_size in range(largest_name, smallest - 1, -1):
            lines = name_lines(name, name_size, profile)
            if shows_whole_words(lines, name) and text_width(two_lines, name_size + difference) + text_width(lines, name_size) <= room:
                columns = [
                    [(two_lines, name_size + difference, IDENTIFIER_PITCH, 0, height)],
                    [(lines, name_size, NAME_PITCH, 0, height)],
                ]
                break
        if not columns:
            sizes = range(largest_name, smallest - 1, -1)
            below = name_below(content.identifier, name, profile, length - size - 3 * minimum_gap, sizes, difference)
            columns = [below] if below else []
        if not columns:
            # A long identifier needs two lines of its own, so the name is cut off beside it, or left off.
            left_over = room - text_width(two_lines, smallest + difference)
            if left_over >= MIN_NAME_LINE_CHARACTERS * ADVANCE * smallest:
                lines = name_lines(name, smallest, profile, floor(left_over))
                columns = [
                    [(two_lines, smallest + difference, IDENTIFIER_PITCH, 0, height)],
                    [(lines, smallest, NAME_PITCH, 0, height)],
                ]
    if not columns:
        room = length - size - 3 * minimum_gap
        lines = [content.identifier]
        if largest_size(lines, room) * CAP_HEIGHT < profile.dots(MIN_CAP_MM):
            lines = max(lines, two_lines, key=lambda candidate: largest_size(candidate, room))
        if not largest_size(lines, room):
            raise LabelError("The identifier doesn't fit on this label.")
        columns = [[(lines, largest_size(lines, room), IDENTIFIER_PITCH, 0, height)]]
    widths = [max(text_width(lines, font_size) for lines, font_size, *_ in column) for column in columns]
    gap = (length - size - sum(widths)) / (len(columns) + 2)
    image = Image.new("L", (length, height), 255)
    draw_modules(ImageDraw.Draw(image), matrix, dots, round(gap), (profile.tape_dots - size) // 2 - profile.offset)
    left = round(gap) + size + gap
    for column, width in zip(columns, widths, strict=True):
        for lines, font_size, pitch, top, part in column:
            text = Image.new("L", (length, part), 255)
            draw_lines(ImageDraw.Draw(text), lines, font_size, pitch, left + width / 2, part)
            image.paste(ImageChops.darker(image.crop((0, top, length, top + part)), text), (0, top))
        left += width + gap
    return image, level


def name_below(
    identifier: str, name: str, profile: Media, room: float, sizes: range, difference: int,
) -> list[tuple[list[str], int, float, int, int]] | None:
    """The identifier on one line and the name below it in the first of sizes that holds the whole name.

    In the last size the name is cut off if it has to be. None if the identifier doesn't fit on one line.
    """
    # draw_lines() keeps a dot of air above and below each text, which counts for the edge too.
    edge = profile.dots(MIN_STACK_EDGE_MM) - 1
    for name_size in sizes:
        identifier_size = name_size + difference
        while text_width([identifier], identifier_size) > room and identifier_size > sizes[-1]:
            identifier_size -= 1
        lines = [name] if text_width([name], name_size) <= room else name_lines(name, name_size, profile, floor(room))
        identifier_height = ceil((CAP_TOP + descender("Q")) * identifier_size) + 2
        name_height = ceil((NAME_ASCENT + (len(lines) - 1) * NAME_PITCH + NAME_DESCENT) * name_size) + 2
        # What is left after both edges is shared by them and the space between the texts.
        spare = profile.print_dots - identifier_height - name_height - 2 * edge
        if spare < 0 or name_size > identifier_size or max(text_width([identifier], identifier_size), text_width(lines, name_size)) > room:
            continue
        if shows_whole_words(lines, name) or name_size == sizes[-1]:
            top = edge + (spare - spare // 3) // 2
            return [
                ([identifier], identifier_size, IDENTIFIER_PITCH, top, identifier_height),
                (lines, name_size, NAME_PITCH, top + identifier_height + spare // 3, name_height),
            ]
    return None


def name_lines(name: str, font_size: int, profile: Media, room: int | None = None) -> list[str]:
    """The name in one or two lines, wrapped so the label gets as short as possible.

    A name longer than two lines of MAX_NAME_LINE_MM ends in an ellipsis. On a label with a fixed
    length the lines are at most room dots long, if that is less.
    """
    # Compose supported sequences before measuring and wrapping.
    name = normalized_name(name)
    if not name:
        return []
    limit = profile.dots(MAX_NAME_LINE_MM) if room is None else min(room, profile.dots(MAX_NAME_LINE_MM))
    return two_lines(name, max(floor(limit / (ADVANCE * font_size)), 1))[0]


def two_lines(name: str, characters: int) -> tuple[list[str], bool]:
    """A name in one or two lines of at most characters, and whether it fits without breaking a word."""
    for width in range(1, characters + 1):
        lines = wrap_name(name, width, break_long_words=False)
        if len(lines) <= 2 and max(len(line) for line in lines) <= width:
            return lines, True
    # Words longer than a line are broken; only what doesn't fit in two lines is cut off.
    lines = wrap_name(name, characters)
    if len(lines) <= 2:
        return lines, False
    # Breaking at hyphens or between words can waste room that the whole name needs.
    whole = wrap_name(name, characters, break_on_hyphens=False)
    if len(whole) <= 2:
        return whole, False
    middle = split_point(name, characters)
    whole = [name[:middle].rstrip(), name[middle:].lstrip()]
    if max(len(line) for line in whole) <= characters:
        return whole, False
    rest = " ".join(lines[1:])
    end = split_point(rest, characters - 1)
    return [lines[0], rest[:end].rstrip() + "…"], False


def one_line(name: str, characters: int) -> tuple[list[str], bool]:
    """A name in one line of at most characters, cut off if it is longer, and whether it fits whole."""
    if len(name) <= characters:
        return [name], True
    return [name[: split_point(name, max(characters - 1, 0))].rstrip() + "…"], False


def normalized_name(name: str) -> str:
    """Normalize whitespace and compose supported character sequences in a name."""
    return unicodedata.normalize("NFC", " ".join(name.split()))


def append_name(image: Image.Image, name: str, profile: Media) -> Image.Image:
    """The label with the name after it, in one or two lines along the tape."""
    # The same size for every name on this tape, whether it has accents or not.
    font_size = min(
        floor((profile.print_dots - 2) / (NAME_ASCENT + NAME_PITCH + NAME_DESCENT)),
        floor(profile.dots(MAX_NAME_CAP_MM) / CAP_HEIGHT),
    )
    lines = name_lines(name, font_size, profile)
    if not lines:
        return image
    width = max(len(line) for line in lines) * ADVANCE * font_size
    # The label already ends in blank tape; half a character more keeps the name apart from the identifier.
    left = image.width + round(ADVANCE * font_size / 2)
    length = round(left + width + profile.trailing_dots)
    labelled = Image.new("L", (length, image.height), 255)
    labelled.paste(image, (0, 0))
    draw_lines(ImageDraw.Draw(labelled), lines, font_size, NAME_PITCH, left + width / 2, image.height)
    return labelled


def render_beside(content: LabelContent, profile: Media) -> tuple[Image.Image, str]:
    """A label with a fixed size: the code at its start, beside it the identifier in two lines and the name below.

    The code is as large as the short side allows. The text shares what is left: the identifier
    keeps its size if the name fits below it. The name shrinks until its words fit whole, down to
    MIN_LABEL_CAP_MM; a name that is still too long is broken there and then cut off.
    """
    width, height = profile.size
    matrix, dots, level = fit_code(content.value, profile, lambda count: module_size_on_label(count, profile))
    size = len(matrix) * dots
    text_left = QUIET_ZONE * dots + size + QUIET_ZONE * dots
    edge = profile.dots(LABEL_EDGE_MM)
    room = width - edge - text_left
    rows = height - 2 * edge
    lines = identifier_lines(content.identifier, content.label_code)
    smallest = ceil(profile.dots(MIN_LABEL_CAP_MM) / CAP_HEIGHT)
    # In em: two lines of capitals with the tail of Q, whatever the identifier, so labels side by side match.
    identifier_em = CAP_TOP + IDENTIFIER_PITCH + descender("Q")
    longest = max(lines, key=len)

    def identifier_size(rows_left: float) -> int:
        """The font size of the identifier when it has rows_left dots of the label's height."""
        font_size = min(
            floor(room / (max(len(longest), 1) * ADVANCE)),
            floor(profile.dots(MAX_IDENTIFIER_CAP_MM) / CAP_HEIGHT),
            floor(rows_left / identifier_em),
        )
        # Whole dots make a character a little wider or narrower than ADVANCE, so the line is measured.
        while font_size > 1 and font(font_size).getlength(longest) > room:
            font_size -= 1
        return font_size

    def name_em(count: int) -> float:
        return NAME_ASCENT + (count - 1) * NAME_PITCH + NAME_DESCENT

    font_size = identifier_size(rows)
    if font_size < smallest:
        raise LabelError("The code doesn't fit on this label.")
    name: list[str] = []
    name_size = 0
    if content.name:
        # As many lines as fit below the smallest identifier.
        wrap = next((wrap for count, wrap in ((2, two_lines), (1, one_line)) if identifier_size(rows - name_em(count) * smallest) >= smallest), None)
        if wrap is None:
            raise LabelError("The name doesn't fit on this label.")
        for name_size in range(min(font_size, floor(profile.dots(MAX_NAME_CAP_MM) / CAP_HEIGHT)), smallest - 1, -1):
            name, whole = wrap(content.name, max(floor(room / font(name_size).getlength("0")), 1))
            if whole and identifier_size(rows - name_em(len(name)) * name_size) == font_size:
                break
        # At the smallest size the name is broken or cut, and the identifier makes room for it.
        font_size = identifier_size(rows - name_em(len(name)) * name_size)

    # The real glyphs are measured, as for the lines on tape, so an accent or a tail that reaches
    # further than the sizes above assume stays on the label.
    ascent = below = 0.0
    if name:
        ascent = max(-font(name_size).getbbox(name[0], anchor="ls")[1], NAME_ASCENT * name_size)
        descent = max(font(name_size).getbbox(name[-1], anchor="ls")[3], NAME_DESCENT * name_size)
        below = ascent + (len(name) - 1) * NAME_PITCH * name_size + descent

    def identifier_block(font_size: int) -> tuple[float, float]:
        """Dots above the first baseline of the identifier, and the height of all its lines."""
        top = max(-font(font_size).getbbox(lines[0], anchor="ls")[1], CAP_TOP * font_size)
        return top, top + (len(lines) - 1) * IDENTIFIER_PITCH * font_size + descender("Q") * font_size

    top, identifier = identifier_block(font_size)
    while identifier + below > rows and font_size > 1:
        font_size -= 1
        top, identifier = identifier_block(font_size)

    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    draw_modules(draw, matrix, dots, QUIET_ZONE * dots, (height - size) // 2)
    centre = text_left + room / 2
    start = (height - identifier - below) / 2
    for index, line in enumerate(lines):
        draw.text((centre, start + top + index * IDENTIFIER_PITCH * font_size), line, font=font(font_size), fill=0, anchor="ms")
    for index, line in enumerate(name):
        draw.text((centre, start + identifier + ascent + index * NAME_PITCH * name_size), line, font=font(name_size), fill=0, anchor="ms")
    return image, level


def line_rows(profile: Media) -> tuple[int, int]:
    """How many lines of names this tape has room for, and their font size, which is the same for every label."""
    smallest = ceil(MIN_LINE_CAP_MM * profile.dpi / 25.4 / CAP_HEIGHT)
    rows = floor((profile.print_dots - 2) / (NAME_PITCH * smallest))
    return rows, floor((profile.print_dots - 2) / (NAME_PITCH * rows))


def line_columns(cells: list[str], profile: Media) -> list[tuple[list[str], int]]:
    """The lines filled into columns, each with its width in dots."""
    rows, font_size = line_rows(profile)
    columns = [cells[start:start + rows] for start in range(0, len(cells), rows)]
    return [(column, ceil(max(font(font_size).getlength(cell) for cell in column))) for column in columns]


def fit_names(names: Sequence[str], more: int, media: str) -> tuple[tuple[str, ...], int]:
    """The first names that fit on this tape, and how many are left. more counts those that names doesn't have.

    What fits stays the same when it is asked again with the result, so it can be stored and drawn later.
    """
    profile = MEDIA[media]
    rows, font_size = line_rows(profile)
    advance = font(font_size).getlength("M")
    gap = LINES_GAP * advance
    longest = profile.dots(MAX_LINES_MM)
    # Two columns always fit, so one long name doesn't take the room of all others.
    characters = floor((longest - gap) / 2 / advance)

    def shortened(name):
        name = printable(name)
        if font(font_size).getlength(name) <= characters * advance:
            return name
        return name[:split_point(name, characters - 1)].rstrip() + "…"

    total = len(names) + more
    most = rows * floor((longest + gap) / (advance + gap))
    fitting = [shortened(name) for name in names[:most]]
    while fitting:
        left = total - len(fitting)
        columns = line_columns(line_cells(fitting, left), profile)
        if sum(width for _, width in columns) + gap * (len(columns) - 1) <= longest:
            break
        fitting.pop()
    return tuple(fitting), total - len(fitting)


def line_cells(names: Sequence[str], more: int) -> list[str]:
    return [*names, *([f"+{more}"] if more else [])]


def append_lines(image: Image.Image, names: Sequence[str], more: int, profile: Media) -> Image.Image:
    """The label with names below each other after it, in columns that are filled one after the other."""
    _, font_size = line_rows(profile)
    columns = line_columns(line_cells(names, more), profile)
    advance = font(font_size).getlength("M")
    rule = image.width + round(advance / 2)
    left = rule + profile.dots(RULE_MM) + round(advance)
    width = sum(width for _, width in columns) + LINES_GAP * advance * (len(columns) - 1)
    labelled = Image.new("L", (round(left + width + profile.trailing_dots), image.height), 255)
    labelled.paste(image, (0, 0))
    draw = ImageDraw.Draw(labelled)
    draw.rectangle([rule, 0, rule + profile.dots(RULE_MM) - 1, image.height - 1], fill=0)
    # The first column has the most lines. All start at its height, so that the lines of the columns are level.
    pitch = NAME_PITCH * font_size
    top = -font(font_size).getbbox(HIGHEST_LETTER, anchor="ls")[1]
    bottom = font(font_size).getbbox(DEEPEST_LETTER, anchor="ls")[3]
    baseline = (image.height - (top + (len(columns[0][0]) - 1) * pitch + bottom)) / 2 + top
    for column, column_width in columns:
        for index, line in enumerate(column):
            draw.text((left, baseline + index * pitch), line, font=font(font_size), fill=0, anchor="ls")
        left += column_width + LINES_GAP * advance
    return labelled


# File names Windows keeps for devices, with or without an extension.
RESERVED_FILE_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL", *(f"{device}{number}" for device in ("COM", "LPT") for number in range(10))]
)


RENDERERS = {"large": render_large, "compact": render_compact, "narrow": render_narrow, "beside": render_beside}


@dataclass(frozen=True)
class Label:
    image: Image.Image
    # The QR code's error correction level, chosen per label (see ERROR_CORRECTIONS).
    error_correction: str


@cache
def printable_characters() -> frozenset[int]:
    """The characters the label font has glyphs for, read from its character map."""
    return frozenset(TTFontFile(str(FONT_PATH)).charToGlyph)


def unprintable_characters(text: str) -> str:
    """The characters of text the label font can't draw, each once, in order of first use."""
    allowed = printable_characters()
    return "".join(dict.fromkeys(char for char in text if not char.isspace() and ord(char) not in allowed))


def printable(text: str) -> str:
    """The text in one line, with "?" for every character the label font can't draw."""
    text = normalized_name(text)
    return text.translate({ord(character): "?" for character in unprintable_characters(text)})


def check_printable(text: str, part: str, code: str | None = None) -> None:
    """Refuse text the font can't draw, like CJK, instead of printing empty boxes in its place."""
    missing = unprintable_characters(text)
    if missing:
        raise LabelError(f"The label font can't print these characters of the {part}: {missing}", code=code, characters=missing)


def render_label(content: LabelContent, layout: str, media: str) -> Label:
    """One label as a black and white image: the code, the identifier and optionally the name and further lines."""
    profile = MEDIA[media]
    if layout not in profile.layouts:
        raise LabelError(f"The layout {layout} doesn't fit on this {profile.kind}.")
    content = LabelContent(
        content.value,
        content.identifier,
        unicodedata.normalize("NFC", " ".join(content.name.split())),
        content.label_code,
        content.lines,
        content.more,
    )
    # The layouts have room for the code on one line, so a line break would push the rest off the tape.
    if "".join(content.identifier.splitlines()) != content.identifier:
        raise LabelError("The code has a line break, so it doesn't fit on one line of the label.")
    check_printable(content.identifier, "code")
    check_printable(content.name, "name", code="label_name_unprintable")
    image, level = RENDERERS[layout](content, profile)
    # Tape gets longer by the name. Labels with a fixed length have it on them already: in the room
    # that is left (narrow), or beside the code.
    if content.name and profile.length_dots is None:
        image = append_name(image, content.name, profile)
    # A layout of tape on a label with a fixed length: the image is as long as the label.
    if profile.length_dots is not None and layout != "beside":
        if image.width > profile.length_dots:
            raise LabelError("The label doesn't fit on this tape.")
        if image.width < profile.length_dots:
            labelled = Image.new("L", (profile.length_dots, image.height), 255)
            labelled.paste(image, (0, 0))
            image = labelled
    # Only tape gets longer by the names of what is inside. A label with a fixed size has no room for them.
    if profile.size is not None and (content.lines or content.more):
        raise LabelError("A list of contents only fits on tape.")
    names, more = fit_names(content.lines, content.more, media) if profile.size is None else ((), 0)
    if names:
        image = append_lines(image, names, more, profile)
    # Anti-aliased text edges become black or white: the printer has no grey.
    return Label(image.point(lambda grey: 255 if grey >= 128 else 0).convert("1"), level)


def check_label(content: LabelContent, layout: str, media: str) -> None:
    """Raise LabelError if this label can't be rendered, without keeping the image."""
    render_label(content, layout, media)


def png(label: Label, media: str) -> bytes:
    profile = MEDIA[media]
    buffer = BytesIO()
    label.image.save(buffer, format="PNG", dpi=(profile.dpi, profile.dpi))
    return buffer.getvalue()


def label_png(content: LabelContent, layout: str, media: str) -> bytes:
    return png(render_label(content, layout, media), media)


def labels_zip(contents: list[LabelContent], layout: str, media: str) -> bytes:
    """Several labels as PNG files in one ZIP archive, each named after its printed code."""
    buffer = BytesIO()
    names: set[str] = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for content in contents:
            stem = re.sub(r"[^0-9A-Za-z_-]+", "_", content.identifier) or "label"
            if stem.upper() in RESERVED_FILE_NAMES:
                stem += "_"
            name, number = f"{stem}.png", 2
            # Without regard to case, as Windows and macOS see file names.
            while name.casefold() in names:
                name, number = f"{stem}-{number}.png", number + 1
            names.add(name.casefold())
            try:
                archive.writestr(name, label_png(content, layout, media))
            except LabelError as error:
                # Several labels: say which one failed.
                raise LabelError(f"{content.identifier}: {error}", code=error.code, characters=error.characters) from error
    return buffer.getvalue()
