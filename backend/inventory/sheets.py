"""Labels on sticker sheets, on rolls with one label per page and on plain paper to cut out, as vector PDF.

A format is data: where the labels are on the page, in mm from its top left corner. Every label gets a QR code as
large as it allows and the code to read, next to it on wide labels and below it on others. The PDF isn't tied to
a resolution, so modules are measured in mm here and not in dots like in labels.py.

This module knows what labels show (LabelContent), but nothing about entries or requests besides the sheet options.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from io import BytesIO
from math import floor
from typing import NamedTuple

from reportlab.graphics.barcode import qrencoder
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from openinvento.api_errors import invalid_parameter

from .code_utils import PDF_NAME_FONT_NAME, fit_name
from .labels import (
    ADVANCE,
    CAP_HEIGHT,
    CAP_TOP,
    ERROR_CORRECTIONS,
    IDENTIFIER_PITCH,
    NAME_ASCENT,
    NAME_DESCENT,
    NAME_PITCH,
    QUIET_ZONE,
    LabelContent,
    LabelError,
    accent,
    check_printable,
    normalized_name,
    qr_matrix,
    unprintable_characters,
    wrap_name,
)

OWN_FORMAT = "own"
MIN_PAGE_MM = 10
MAX_PAGE_MM = 450
MIN_LABEL_MM = 8
MAX_LABELS_PER_PAGE = 1000
# How far a print can be moved in each direction, in steps of a tenth of a mm.
MAX_SHIFT_MM = 10
SHIFT_STEPS_PER_MM = 10
# Makers round their measures: Herma 4346 has labels of 21.2 mm every 21.167 mm.
ROUNDING_MM = 0.05


@dataclass(frozen=True)
class SheetFormat:
    """Where the labels are on a page, in mm. pitch is the distance from the start of one label to the next."""

    id: str
    name: str
    # "sheet": sticker sheet, "roll": one label per page, "paper": plain paper with marks for cutting.
    kind: str
    page_width: float
    page_height: float
    columns: int
    rows: int
    label_width: float
    label_height: float
    left: float
    top: float
    pitch_x: float
    pitch_y: float
    # Formats of other makers with about the same measures.
    similar: tuple[str, ...] = ()
    # Whether somebody held a print against the real sheet. Until then the measures are only the maker's.
    measured: bool = False

    @property
    def labels(self) -> int:
        return self.columns * self.rows

    def position(self, index: int) -> tuple[float, float]:
        """The top left corner of a label on the page. The labels are counted by rows from 0."""
        row, column = divmod(index, self.columns)
        return self.left + column * self.pitch_x, self.top + row * self.pitch_y


A4_MM = (210, 297)
A5_MM = (148, 210)
LETTER_MM = (215.9, 279.4)


def _sheet(number, columns, rows, label, margins, pitch, similar=()):
    return SheetFormat(f"herma-{number}", f"Herma {number}", "sheet", *A4_MM, columns, rows, *label, *margins, *pitch, similar)


def _roll(format_id, name, width, height):
    return SheetFormat(f"roll-{format_id}", name, "roll", width, height, 1, 1, width, height, 0, 0, width, height)


def _paper(format_id, name, page, columns, rows, label):
    """Labels side by side in the middle of the page. The margins are wide enough for printers that need some."""
    width, height = label
    left, top = (page[0] - columns * width) / 2, (page[1] - rows * height) / 2
    return SheetFormat(
        f"paper-{format_id}", name, "paper", *page, columns, rows, width, height, round(left, 3), round(top, 3), width, height,
    )


FORMATS = {
    sheet_format.id: sheet_format
    for sheet_format in (
        # From the maker's drawings of the die cuts.
        _sheet(10107, 6, 11, (25.4, 25.4), (16.1, 8.8), (30.48, 25.4)),
        _sheet(10108, 4, 6, (40, 40), (15, 13.5), (46, 46)),
        _sheet(4346, 4, 12, (45.7, 21.2), (9.75, 21.5), (48.26, 21.167), ("Avery L4736",)),
        _sheet(10003, 5, 16, (35.6, 16.9), (11.02, 13.06), (38.1, 16.93), ("Avery L4732",)),
        _sheet(10001, 7, 27, (25.4, 10), (8.48, 13.5), (27.94, 10), ("Avery L4731",)),
        _roll("dk11209", "Brother DK-11209", 62, 29),
        _roll("dk11201", "Brother DK-11201", 90, 29),
        _roll("dk11221", "Brother DK-11221", 23, 23),
        _roll("57x32", "57 × 32 mm", 57, 32),
        _paper("a4-32", "A4, 4 × 8", A4_MM, 4, 8, (47.5, 34.5)),
        _paper("a4-8", "A4, 2 × 4", A4_MM, 2, 4, (95, 69)),
        _paper("a5-8", "A5, 2 × 4", A5_MM, 2, 4, (64, 47.5)),
        _paper("letter-32", "Letter, 4 × 8", LETTER_MM, 4, 8, (49, 32)),
    )
}

# The measures of an own format, each with its smallest and largest value.
OWN_LIMITS = {
    "page_width": (MIN_PAGE_MM, MAX_PAGE_MM),
    "page_height": (MIN_PAGE_MM, MAX_PAGE_MM),
    "columns": (1, MAX_LABELS_PER_PAGE),
    "rows": (1, MAX_LABELS_PER_PAGE),
    "label_width": (MIN_LABEL_MM, MAX_PAGE_MM),
    "label_height": (MIN_LABEL_MM, MAX_PAGE_MM),
    "left": (0, MAX_PAGE_MM),
    "top": (0, MAX_PAGE_MM),
    "pitch_x": (0, MAX_PAGE_MM),
    "pitch_y": (0, MAX_PAGE_MM),
}
COUNTS = ("columns", "rows")


@dataclass(frozen=True)
class SheetOptions:
    format: SheetFormat
    # The first free label of the first page, counted by rows from 1.
    start: int = 1
    # Moves everything on the page, in mm, for printers that are off by a bit.
    shift_right: float = 0
    shift_down: float = 0


def formats_data() -> dict:
    """The formats and limits for clients."""
    return {
        "formats": [{**asdict(sheet_format), "similar": list(sheet_format.similar)} for sheet_format in FORMATS.values()],
        "own": {name: {"min": low, "max": high} for name, (low, high) in OWN_LIMITS.items()},
        "max_shift": MAX_SHIFT_MM,
    }


# region Options


def _number(data, name, low, high, *, whole=False, parameter=None, default=None):
    """A number of a request within its limits. NaN and infinity are in no limits, and true is no number."""
    value = data.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int if whole else (int, float)) or not low <= value <= high:
        raise invalid_parameter(parameter or name, minimum=low, maximum=high)
    return value


def _own_format(data) -> SheetFormat:
    if not isinstance(data, Mapping):
        raise invalid_parameter("own")
    measures = {
        name: _number(data, name, low, high, whole=name in COUNTS, parameter=f"own.{name}")
        for name, (low, high) in OWN_LIMITS.items()
    }
    if measures["columns"] * measures["rows"] > MAX_LABELS_PER_PAGE:
        raise invalid_parameter("own.rows", minimum=1, maximum=MAX_LABELS_PER_PAGE // measures["columns"])
    for count, label, start, pitch, page in (
        ("columns", "label_width", "left", "pitch_x", "page_width"),
        ("rows", "label_height", "top", "pitch_y", "page_height"),
    ):
        # With a single column or row, nothing depends on the pitch.
        steps = measures[count] - 1
        if steps and measures[pitch] < measures[label] - ROUNDING_MM:
            raise invalid_parameter(f"own.{pitch}", minimum=measures[label], maximum=MAX_PAGE_MM)
        room = measures[page] + ROUNDING_MM - measures[label]
        if measures[start] > room:
            raise invalid_parameter(f"own.{start}" if measures[start] else f"own.{label}")
        if measures[start] + steps * measures[pitch] > room:
            raise invalid_parameter(f"own.{count}")
    return SheetFormat(OWN_FORMAT, "", "sheet", **measures)


def _shift(data, name) -> float:
    value = _number(data, name, -MAX_SHIFT_MM, MAX_SHIFT_MM, default=0)
    steps = value * SHIFT_STEPS_PER_MM
    if abs(steps - round(steps)) > 1e-6:
        raise invalid_parameter(name, minimum=-MAX_SHIFT_MM, maximum=MAX_SHIFT_MM)
    return round(steps) / SHIFT_STEPS_PER_MM


def read_sheet_options(data) -> SheetOptions:
    """The sheet options of a request, checked."""
    if not isinstance(data, Mapping):
        raise invalid_parameter("sheet")
    format_id = data.get("format")
    if not isinstance(format_id, str) or (format_id != OWN_FORMAT and format_id not in FORMATS):
        raise invalid_parameter("format", allowed=[*FORMATS, OWN_FORMAT])
    sheet_format = _own_format(data.get("own")) if format_id == OWN_FORMAT else FORMATS[format_id]
    return SheetOptions(
        sheet_format,
        _number(data, "start", 1, sheet_format.labels, whole=True, default=1),
        _shift(data, "shift_right"),
        _shift(data, "shift_down"),
    )


# endregion

# region Layout of a label, in mm from its top left corner

# Everything stays this far from the edge of the label, because prints and die cuts are off by a bit.
EDGE_MM = 1.0
# Text keeps a wider margin at the sides of larger labels: a part of their height, at most this much.
TEXT_MARGIN_PART = 0.06
MAX_TEXT_MARGIN_MM = 2.0
# Smaller modules aren't printed: phones don't read them reliably, and inkjet printers blur them.
MIN_MODULE_MM = 0.25
# Error correction is only worth smaller modules down to this size, about 0.5 mm. Below it, larger modules win.
GOOD_MODULE_MM = 0.45
# A tight label gives up part of the quiet zone for modules up to this size. Two modules still read reliably,
# and the label is blank up to its edge.
TIGHT_MODULE_MM = 0.4
TIGHT_QUIET_ZONE = 2
# From this ratio of width to height, the text goes next to the QR code.
WIDE_LABEL = 1.6
# Font sizes. Capitals are CAP_HEIGHT of them high.
MIN_CODE_FONT_MM = 1.8
MAX_CODE_FONT_MM = 4.0 / CAP_HEIGHT
# A code in one line that is at least this large isn't broken to get larger.
GOOD_CODE_FONT_MM = 2.5
MIN_NAME_FONT_MM = 1.8
MAX_NAME_FONT_MM = 4.0
# Font sizes below the QR code, as a part of the height of the label, so that the QR code gets most of it.
CODE_FONT_PART = 0.1
NAME_FONT_PART = 0.075
# Next to the QR code, a name is at most this part of the size of the code, so that the code stands out.
NAME_PART_OF_CODE = 0.75
MAX_NAME_LINES = 2
# A name with less room than this says nothing.
MIN_NAME_CHARACTERS = 6
# Error corrections that a name below the QR code may lead to.
NAME_ERROR_CORRECTIONS = ("H", "Q")


class Text(NamedTuple):
    """Lines of the same size below each other. The first baseline is ascent below the top, all in mm."""

    lines: tuple[str, ...]
    size: float
    ascent: float
    pitch: float
    descent: float

    @property
    def height(self) -> float:
        return self.ascent + (len(self.lines) - 1) * self.pitch + self.descent


class Layout(NamedTuple):
    module: float
    # The top left corner of the QR code, without its quiet zone.
    code_x: float
    code_y: float
    # The room for the text: left, top, width, height.
    text_box: tuple[float, float, float, float]
    text: Text
    # Largest font size of the name.
    name_size: float
    # Below the QR code, the lines are centred.
    centred: bool
    level: str = ""


def _limited(value, low, high):
    return min(max(value, low), high)


def _text_margin(sheet_format: SheetFormat) -> float:
    return _limited(sheet_format.label_height * TEXT_MARGIN_PART, EDGE_MM, MAX_TEXT_MARGIN_MM)


def _longest(lines) -> int:
    return max(len(line) for line in lines)


def _code_text(lines, size) -> Text:
    # Only identifiers can have accents. Label codes don't need the room.
    ascent = NAME_ASCENT if accent("".join(lines)) else CAP_TOP
    return Text(lines, size, ascent * size, (IDENTIFIER_PITCH + ascent - CAP_TOP) * size, NAME_DESCENT * size)


def _splits(identifier: str, label_code: bool) -> list[tuple[str, ...]]:
    """The code in one line, in two and so on, each as evenly as possible.

    A label code breaks between its groups and loses the hyphen there, like on tape. In an identifier, the hyphen is
    part of it. What has no hyphen breaks anywhere.
    """
    # In one line it is printed as it is, with every blank.
    best: dict[int, tuple[str, ...]] = {1: (identifier,)}
    grouped = label_code and "-" in identifier
    for width in range(len(identifier) - 1, 0, -1):
        lines = tuple(wrap_name(identifier, width, break_long_words=not grouped))
        if grouped:
            lines = tuple(line.rstrip("-") for line in lines)
        if len(lines) not in best or _longest(lines) < _longest(best[len(lines)]):
            best[len(lines)] = lines
    return [best[count] for count in sorted(best)]


def _largest_module(count: int, spans) -> tuple[float, int]:
    """The largest module for a code of count modules, and the modules of its quiet zone.

    A span is the room in one direction and how many of its two ends are edges of the label. The other end is text,
    which can start right after the quiet zone.
    """

    def with_quiet_zone(quiet):
        return min(
            min(room / (count + 2 * quiet), (room - edges * EDGE_MM) / (count + (2 - edges) * quiet)) for room, edges in spans
        )

    module = with_quiet_zone(QUIET_ZONE)
    tight = min(with_quiet_zone(TIGHT_QUIET_ZONE), TIGHT_MODULE_MM)
    return (module, QUIET_ZONE) if module >= tight else (tight, TIGHT_QUIET_ZONE)


def _text_below(sheet_format: SheetFormat, count: int, splits, name_lines: int) -> Layout | None:
    width, height = sheet_format.label_width, sheet_format.label_height
    margin = _text_margin(sheet_format)
    room = width - 2 * margin
    largest = _limited(height * CODE_FONT_PART, MIN_CODE_FONT_MM, MAX_CODE_FONT_MM)
    name_size = _limited(height * NAME_FONT_PART, MIN_NAME_FONT_MM, MAX_NAME_FONT_MM)
    best = None
    for lines in splits:
        size = min(largest, room / (_longest(lines) * ADVANCE))
        if size < MIN_CODE_FONT_MM:
            continue
        text = _code_text(lines, size)
        text_height = text.height + name_lines * NAME_PITCH * name_size
        module, quiet = _largest_module(count, ((width, 2), (height - EDGE_MM - text_height, 1)))
        if best and module <= best.module:
            continue
        side = count * module
        above = max(EDGE_MM, quiet * module)
        spare = height - above - side - quiet * module - text_height - EDGE_MM
        top = above + spare / 2
        best = Layout(
            module, (width - side) / 2, top,
            (margin, top + side + quiet * module, room, text_height), text, name_size if name_lines else 0, centred=True,
        )
    return best


def _text_beside(sheet_format: SheetFormat, count: int, splits, name_lines: int) -> Layout | None:
    width, height = sheet_format.label_width, sheet_format.label_height
    room = height - 2 * EDGE_MM
    best, needed = None, 0
    for lines in splits:
        if _code_text(lines, MIN_CODE_FONT_MM).height > room:
            continue
        text_width = _longest(lines) * ADVANCE * MIN_CODE_FONT_MM
        found = _largest_module(count, ((height, 2), (width - EDGE_MM - text_width, 1)))
        if best is None or found[0] > best[0]:
            best, needed = found, text_width
    if best is None:
        return None
    module, quiet = best
    side = count * module
    left = max(EDGE_MM, quiet * module)
    # The text keeps the full quiet zone if there is room.
    spare = width - EDGE_MM - needed - left - side - quiet * module
    text_left = left + side + quiet * module + _limited(spare, 0, (QUIET_ZONE - quiet) * module)
    text_room = max(needed, width - _text_margin(sheet_format) - text_left)

    def fitted(lines):
        return _code_text(lines, min(MAX_CODE_FONT_MM, text_room / (_longest(lines) * ADVANCE), room / _code_text(lines, 1).height))

    texts = [fitted(lines) for lines in splits]
    text = next((text for text in texts if text.size >= GOOD_CODE_FONT_MM), None) or max(texts, key=lambda text: text.size)
    name_size = _limited(text.size * NAME_PART_OF_CODE, MIN_NAME_FONT_MM, MAX_NAME_FONT_MM) if name_lines else 0
    return Layout(module, left, (height - side) / 2, (text_left, EDGE_MM, text_room, room), text, name_size, centred=False)


def _module_count(value: str, level: str) -> int:
    """How many modules the QR code has on each side, without drawing it."""
    code = qrencoder.QRCode(None, getattr(qrencoder.QRErrorCorrectLevel, level))
    code.addData(value)
    return code.calculate_version() * 4 + 17


def _best_level(arrangement, sheet_format, counts: Mapping[str, int], splits, name_lines: int) -> Layout | None:
    """The layout with the highest error correction that has good modules, or else with the largest modules."""
    best = None
    for level in ERROR_CORRECTIONS:
        layout = arrangement(sheet_format, counts[level], splits, name_lines)
        if layout is None:
            continue
        layout = layout._replace(level=level)
        if layout.module >= GOOD_MODULE_MM:
            return layout
        if best is None or layout.module > best.module:
            best = layout
    return best if best and best.module >= MIN_MODULE_MM else None


def label_layout(content: LabelContent, sheet_format: SheetFormat, named: bool) -> Layout:
    """Where the parts of a label go. named keeps room for a name, also if this label has none."""
    identifier = content.identifier
    # Like on tape: a line break would end up as a blank.
    if "".join(identifier.splitlines()) != identifier:
        raise LabelError("The code has a line break, so it can't be printed on the label.", code="label_not_printable")
    check_printable(identifier, "code", code="label_not_printable")
    counts = {level: _module_count(content.value, level) for level in ERROR_CORRECTIONS}
    splits = _splits(identifier, content.label_code)
    arrangements = [_text_below, _text_beside]
    if sheet_format.label_width >= WIDE_LABEL * sheet_format.label_height:
        arrangements.reverse()
    for arrangement in arrangements:
        for name_lines in range(MAX_NAME_LINES if named else 0, -1, -1):
            layout = _best_level(arrangement, sheet_format, counts, splits, name_lines)
            if layout is None:
                continue
            # Below the QR code, a name takes room from it. It gets none if the code would become hard to read.
            if name_lines and layout.centred and (
                layout.module < GOOD_MODULE_MM or layout.level not in NAME_ERROR_CORRECTIONS
            ):
                continue
            return layout
    raise LabelError("The code doesn't fit on this label.", code="label_not_printable")


def _name_text(name: str, width: float, height: float, largest: float) -> Text | None:
    """The name in up to two lines as large as they fit, shortened with an ellipsis if the smallest are too large."""

    def text(lines, size):
        return Text(tuple(lines), size, NAME_ASCENT * size, NAME_PITCH * size, NAME_DESCENT * size)

    def room(size):
        # A tiny bit more than the numbers say, so that rounding doesn't cost a character or a line.
        return floor(width / (ADVANCE * size) + 1e-6), min(MAX_NAME_LINES, floor(height / (NAME_PITCH * size) + 1e-6))

    size = largest
    while size > MIN_NAME_FONT_MM:
        characters, rows = room(size)
        lines = wrap_name(name, max(characters, 1), break_long_words=False)
        if len(lines) <= rows and _longest(lines) <= characters:
            return text(lines, size)
        size *= 0.95
    size = MIN_NAME_FONT_MM
    characters, rows = room(size)
    if rows < 1 or characters < MIN_NAME_CHARACTERS:
        return None
    lines = wrap_name(name, characters)
    if len(lines) > rows:
        kept = lines[:rows - 1]
        rest = name[len(kept[0]):] if kept else name
        lines = [*kept, fit_name(rest, PDF_NAME_FONT_NAME, size * mm, width * mm)]
    return text(lines, size)


# endregion

# region Drawing


class _Page:
    """A canvas with mm from the top left corner, where the shift applies to everything."""

    def __init__(self, pdf: canvas.Canvas, options: SheetOptions):
        self.pdf = pdf
        self.height = options.format.page_height
        self.right, self.down = options.shift_right, options.shift_down

    def x(self, x: float) -> float:
        return (x + self.right) * mm

    def y(self, y: float) -> float:
        return (self.height - y - self.down) * mm

    def line(self, x1, y1, x2, y2):
        self.pdf.line(self.x(x1), self.y(y1), self.x(x2), self.y(y2))

    def outline(self, x, y, width, height):
        self.pdf.rect(self.x(x), self.y(y + height), width * mm, height * mm)

    def modules(self, matrix, x, y, module):
        # One path for the whole code, so that no viewer shows seams between the modules.
        path = self.pdf.beginPath()
        for row, cells in enumerate(matrix):
            start = None
            for column, dark in enumerate([*cells, False]):
                if dark and start is None:
                    start = column
                elif not dark and start is not None:
                    path.rect(
                        self.x(x + start * module), self.y(y + (row + 1) * module), (column - start) * module * mm, module * mm,
                    )
                    start = None
        self.pdf.drawPath(path, stroke=0, fill=1)

    def text(self, text: Text, x, y, width, centred):
        """Lines with their top at y, and the y below them."""
        self.pdf.setFont(PDF_NAME_FONT_NAME, text.size * mm)
        for index, line in enumerate(text.lines):
            baseline = self.y(y + text.ascent + index * text.pitch)
            if centred:
                self.pdf.drawCentredString(self.x(x + width / 2), baseline, line)
            else:
                self.pdf.drawString(self.x(x), baseline, line)
        return y + text.height


def _new_pdf(options: SheetOptions, title: str) -> tuple[BytesIO, canvas.Canvas]:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(options.format.page_width * mm, options.format.page_height * mm))
    # Nothing about the instance or the user, only what the file is.
    pdf.setTitle(title)
    pdf.setAuthor("")
    pdf.setCreator("OpenInvento")
    # Viewers that follow it print at 100 % instead of fitting the page to the paper.
    pdf.setViewerPreference("PrintScaling", "None")
    return buffer, pdf


def _printable_name(name: str) -> str:
    """The name as printed. Nothing if the font can't draw all of it, like in generate_codes_pdf()."""
    name = normalized_name(name)
    return "" if unprintable_characters(name) else name


def _layouts(contents: Sequence[LabelContent], sheet_format: SheetFormat) -> list[tuple[LabelContent, str, Layout]]:
    names = [_printable_name(content.name) for content in contents]
    # With one name, all labels keep room for one, so that the QR codes of a sheet have the same size.
    named = any(names)
    layouts = []
    for content, name in zip(contents, names, strict=True):
        try:
            layouts.append((content, name, label_layout(content, sheet_format, named)))
        except LabelError as error:
            if len(contents) == 1:
                raise
            # Several labels: say which one failed.
            raise LabelError(f"{content.identifier}: {error}", code=error.code, characters=error.characters) from error
    return layouts


def check_sheet(contents: Sequence[LabelContent], options: SheetOptions) -> None:
    """Raise LabelError if one of these labels doesn't fit, without drawing them."""
    _layouts(contents, options.format)


def _draw_label(page: _Page, x: float, y: float, content: LabelContent, name: str, layout: Layout) -> None:
    page.modules(qr_matrix(content.value, layout.level), x + layout.code_x, y + layout.code_y, layout.module)
    left, top, width, height = layout.text_box
    name_text = _name_text(name, width, height - layout.text.height, layout.name_size) if name and layout.name_size else None
    if not layout.centred:
        # Next to the QR code, the text is in the middle of the height.
        top += (height - layout.text.height - (name_text.height if name_text else 0)) / 2
    below = page.text(layout.text, x + left, y + top, width, layout.centred)
    if name_text:
        page.text(name_text, x + left, below, width, layout.centred)


CUT_MARK_MM = 1.5


def _draw_cut_marks(page: _Page, sheet_format: SheetFormat) -> None:
    """A small cross on each corner of the labels, which lie side by side."""
    page.pdf.setStrokeColor(colors.grey)
    page.pdf.setLineWidth(0.1 * mm)
    for row in range(sheet_format.rows + 1):
        y = sheet_format.top + row * sheet_format.pitch_y
        for column in range(sheet_format.columns + 1):
            x = sheet_format.left + column * sheet_format.pitch_x
            page.line(x - CUT_MARK_MM, y, x + CUT_MARK_MM, y)
            page.line(x, y - CUT_MARK_MM, x, y + CUT_MARK_MM)


def sheet_pdf(contents: Sequence[LabelContent], options: SheetOptions) -> BytesIO:
    """The labels as PDF, by rows from the start position on, one page per sheet.

    A name the font can't draw is left out. Raises LabelError if a code doesn't fit on its label.
    """
    sheet_format = options.format
    layouts = _layouts(contents, sheet_format)
    buffer, pdf = _new_pdf(options, "OpenInvento labels")
    page = _Page(pdf, options)
    for number, (content, name, layout) in enumerate(layouts, start=options.start - 1):
        index = number % sheet_format.labels
        if index == 0 and number >= options.start:
            pdf.showPage()
        if sheet_format.kind == "paper" and (index == 0 or number == options.start - 1):
            _draw_cut_marks(page, sheet_format)
        x, y = sheet_format.position(index)
        pdf.saveState()
        _draw_label(page, x, y, content, name, layout)
        pdf.restoreState()
    pdf.save()
    buffer.seek(0)
    return buffer


RULER_LENGTHS_MM = (50, 40, 30, 20, 10, 5)


def _ruler_position(sheet_format: SheetFormat, highest: float, number_size: float, scale: float) -> float:
    """Where the ruler goes below the middle: under the numbers of a row and above its lower edge, if there is room."""
    for row in range(sheet_format.rows):
        top = sheet_format.top + row * sheet_format.pitch_y
        position = max(highest, top + 1.2 + number_size * CAP_HEIGHT + 2 * scale)
        if position + 3.2 * scale <= top + sheet_format.label_height:
            return position
    return highest


def sheet_test_pdf(options: SheetOptions) -> BytesIO:
    """A page to hold against a sheet: the outline and number of each label, the middle of the page and a ruler."""
    sheet_format = options.format
    buffer, pdf = _new_pdf(options, "OpenInvento test page")
    page = _Page(pdf, options)
    pdf.setLineWidth(0.1 * mm)
    number_size = min(3.0, sheet_format.label_height * 0.25)
    for index in range(sheet_format.labels):
        x, y = sheet_format.position(index)
        page.outline(x, y, sheet_format.label_width, sheet_format.label_height)
        pdf.setFont("Helvetica", number_size * mm)
        pdf.drawString(page.x(x + 0.8), page.y(y + 0.8 + CAP_HEIGHT * number_size), str(index + 1))

    # On a small page, everything in the middle gets smaller.
    middle_x, middle_y = sheet_format.page_width / 2, sheet_format.page_height / 2
    scale = min(1, sheet_format.page_width / 25, sheet_format.page_height / 25)
    arm = 4 * scale
    pdf.setLineWidth(0.25 * scale * mm)
    page.line(middle_x - arm, middle_y, middle_x + arm, middle_y)
    page.line(middle_x, middle_y - arm, middle_x, middle_y + arm)
    # The circle tells it from the outlines, which can cross in the middle too.
    pdf.circle(page.x(middle_x), page.y(middle_y), arm / 4 * mm, stroke=1, fill=0)

    length = next((length for length in RULER_LENGTHS_MM if length <= sheet_format.page_width - 4), RULER_LENGTHS_MM[-1])
    left, ruler_y = middle_x - length / 2, _ruler_position(sheet_format, middle_y + 7 * scale, number_size, scale)
    page.line(left, ruler_y, left + length, ruler_y)
    for step in range(length + 1):
        tick = (2 if step % 10 == 0 else 1.5 if step % 5 == 0 else 0.8) * scale
        page.line(left + step, ruler_y, left + step, ruler_y - tick)
    text, text_size = f"{length} mm", 2.5 * scale * mm
    text_width = stringWidth(text, "Helvetica", text_size) + scale * mm
    # No outline runs through the text.
    pdf.setFillColor(colors.white)
    pdf.rect(page.x(middle_x) - text_width / 2, page.y(ruler_y + 3 * scale), text_width, 2.6 * scale * mm, stroke=0, fill=1)
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica", text_size)
    pdf.drawCentredString(page.x(middle_x), page.y(ruler_y + 2.6 * scale), text)
    pdf.save()
    buffer.seek(0)
    return buffer


# endregion
