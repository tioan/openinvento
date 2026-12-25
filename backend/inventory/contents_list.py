"""The contents of a box, shelf or area as a PDF to put in or on it, readable without a phone."""

from io import BytesIO
from xml.sax.saxutils import escape

import PIL.Image
from django.utils import timezone
from PIL import ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, A5, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch, mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Image,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
)

from .code_utils import (
    CONTENT_LABEL_CODE,
    PDF_NAME_FONT_NAME,
    fit_name,
    printed_code,
    qr_code_value,
    qr_drawing,
)
from .labels import normalized_name, printable, unprintable_characters
from .models import InventoryEntry, InventoryEntryType, Label

CONTAINER_TYPES = (InventoryEntryType.AREA, InventoryEntryType.SHELF, InventoryEntryType.BOX)
# Like the area page: articles that lie directly in the container first, then what holds more of them.
TYPE_ORDER = {
    InventoryEntryType.ARTICLE: 0,
    InventoryEntryType.SHELF: 1,
    InventoryEntryType.BOX: 2,
    InventoryEntryType.AREA: 3,
}

PAGE_SIZES = {"a4": A4, "a5": A5, "letter": LETTER}
MARGIN = 12 * mm
QR_SIZE = 28 * mm
QUANTITY_WIDTH = 18 * mm
# Photos are drawn this high. Only wider ones than the usual 4:3 get smaller, so the names keep their room.
IMAGE_HEIGHT = 12 * mm
IMAGE_WIDTH = 16 * mm
IMAGE_COLUMN_WIDTH = IMAGE_WIDTH + 2 * mm
IMAGE_DPI = 300
CODE_WIDTH = 32 * mm
INDENT = 4 * mm
# Deeper levels keep this indent, so that a name always has room on A5.
MAX_INDENT_LEVELS = 8

# The fixed texts. The request names the language, everything else the API returns stays English.
DEFAULT_LANGUAGE = "en"
TEXTS = {
    "en": {
        "name": "Name",
        "quantity": "Quantity",
        "code": "Code",
        "as_of": "As of {date}",
        "empty": "Nothing is stored here.",
        "unprintable": "? stands for a character that can't be printed.",
    },
    "de": {
        "name": "Name",
        "quantity": "Anzahl",
        "code": "Code",
        "as_of": "Stand: {date}",
        "empty": "Hier ist nichts gelagert.",
        "unprintable": "? steht für ein Zeichen, das nicht gedruckt werden kann.",
    },
    "es": {
        "name": "Nombre",
        "quantity": "Cantidad",
        "code": "Código",
        "as_of": "Fecha: {date}",
        "empty": "No hay nada guardado aquí.",
        "unprintable": "? indica un carácter que no se puede imprimir.",
    },
    "fr": {
        "name": "Nom",
        "quantity": "Quantité",
        "code": "Code",
        "as_of": "État au {date}",
        "empty": "Rien n'est rangé ici.",
        "unprintable": "? remplace un caractère qui ne peut pas être imprimé.",
    },
}


def contents(container, first_level_only: bool = False) -> list[tuple[int, InventoryEntry]]:
    """Everything in the container as (level, entry), each entry directly followed by its own contents."""
    children: dict = {}
    seen = {container.pk}
    frontier = [container.pk]
    # One query per level, not one per container.
    while frontier:
        entries = InventoryEntry.objects.filter(
            parent_id__in=frontier, inventory_id=container.inventory_id
        ).select_related("inventory", "label")
        frontier = []
        for entry in entries:
            if entry.pk in seen:
                continue
            seen.add(entry.pk)
            children.setdefault(entry.parent_id, []).append(entry)
            frontier.append(entry.pk)
        if first_level_only:
            break

    def in_order(parent_id):
        return sorted(
            children.get(parent_id, ()), key=lambda entry: (TYPE_ORDER[entry.type], entry.name.casefold(), entry.identifier)
        )

    rows = []
    # A stack instead of recursion, because entries can be nested to any depth.
    stack = [(0, entry) for entry in reversed(in_order(container.pk))]
    while stack:
        level, entry = stack.pop()
        rows.append((level, entry))
        stack.extend((level + 1, child) for child in reversed(in_order(entry.pk)))
    return rows


def entry_code(entry) -> str:
    """The code on the entry's label. An entry without a label shows its identifier, the list creates no label codes."""
    try:
        return printed_code(entry, CONTENT_LABEL_CODE)
    except Label.DoesNotExist:
        return printed_code(entry)


def font_for(text: str, bold: bool = False) -> str:
    """Helvetica where it has all characters, otherwise the label font, which has more but only one heavy weight."""
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        return PDF_NAME_FONT_NAME
    return "Helvetica-Bold" if bold else "Helvetica"


def paragraph(text: str, size: float, bold: bool = False, **style) -> Paragraph:
    """Text that wraps. It is escaped, because a Paragraph reads its text as markup."""
    font = font_for(text, bold)
    return Paragraph(escape(text), ParagraphStyle("text", fontName=font, fontSize=size, leading=size * 1.25, **style))


def entry_image(entry) -> Image | str:
    """The main photo of an entry, or an empty cell if it has none or the file can't be read."""
    size = (round(IMAGE_WIDTH / inch * IMAGE_DPI), round(IMAGE_HEIGHT / inch * IMAGE_DPI))
    # Photos from before there was a small version have only the photo itself.
    for stored in (entry.image_small, entry.image):
        if not stored:
            continue
        try:
            with stored.open("rb") as source, PIL.Image.open(source) as original:
                # Loads large JPEGs at a reduced size, which is faster. Twice as large, because the picture may be turned.
                original.draft(None, (2 * size[0], 2 * size[0]))
                picture = ImageOps.exif_transpose(original).convert("RGBA")
        except (OSError, SyntaxError, ValueError, PIL.Image.DecompressionBombError):
            continue
        picture.thumbnail(size)
        # A JPEG has no transparency, and the paper is white.
        paper = PIL.Image.new("RGB", picture.size, "white")
        paper.paste(picture, mask=picture.getchannel("A"))
        # Only the scaled picture goes into the PDF, so a long list stays at a few megabytes.
        output = BytesIO()
        paper.save(output, format="JPEG", quality=80)
        scale = min(IMAGE_WIDTH / paper.width, IMAGE_HEIGHT / paper.height)
        return Image(output, paper.width * scale, paper.height * scale, hAlign="LEFT")
    return ""


class NumberedCanvas(Canvas):
    """Writes the footer once the number of pages is known, so a missing page is noticed."""

    footer = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pages = []

    def showPage(self):
        self.pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for number, page in enumerate(self.pages, start=1):
            self.__dict__.update(page)
            width, _ = self._pagesize
            count = f"{number} / {len(self.pages)}"
            self.setFillColor(colors.black)
            self.setFont("Helvetica", 8)
            self.drawRightString(width - MARGIN, MARGIN / 2, count)
            font = font_for(self.footer)
            self.setFont(font, 8)
            self.drawString(MARGIN, MARGIN / 2, fit_name(self.footer, font, 8, width - 2 * MARGIN - 20 * mm))
            super().showPage()
        super().save()


def generate_contents_pdf(
    container, size: str, first_level_only: bool = False, language: str = DEFAULT_LANGUAGE, use_urls: bool = False,
    images: bool = False,
) -> BytesIO:
    """The list as PDF. The container must have a label (label_codes.get_or_create_label)."""
    texts = TEXTS.get(language, TEXTS[DEFAULT_LANGUAGE])
    rows = contents(container, first_level_only)
    title = printable(container.name)
    code = entry_code(container)
    as_of = texts["as_of"].format(date=timezone.localdate().isoformat())
    # "?" can also be part of a name, so the note depends on what was replaced.
    replaced = any(unprintable_characters(normalized_name(entry.name)) for entry in (container, *(row[1] for row in rows)))

    page_width, _ = PAGE_SIZES[size]
    width = page_width - 2 * MARGIN
    heading = [
        paragraph(title, 18, bold=True),
        Spacer(0, 2 * mm),
        paragraph(code, 12, bold=True),
        Spacer(0, 1 * mm),
        paragraph(as_of, 9),
    ]
    if replaced:
        heading.append(paragraph(texts["unprintable"], 8))
    header = Table(
        [[heading, qr_drawing(qr_code_value(container, use_urls, CONTENT_LABEL_CODE), QR_SIZE)]],
        colWidths=[width - QR_SIZE, QR_SIZE],
        style=[
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ],
    )
    story = [header, Spacer(0, 4 * mm)]
    if rows:
        table = [[
            paragraph(texts["name"], 9, bold=True),
            paragraph(texts["quantity"], 9, bold=True, alignment=2),
            paragraph(texts["code"], 9, bold=True),
        ]]
        for level, entry in rows:
            is_container = entry.type in CONTAINER_TYPES
            table.append([
                paragraph(printable(entry.name), 10, bold=is_container, leftIndent=min(level, MAX_INDENT_LEVELS) * INDENT),
                "" if is_container else paragraph(str(entry.quantity), 10, alignment=2),
                paragraph(printable(entry_code(entry)), 9),
            ])
        widths = [width - QUANTITY_WIDTH - CODE_WIDTH, QUANTITY_WIDTH, CODE_WIDTH]
        if images:
            widths = [IMAGE_COLUMN_WIDTH, widths[0] - IMAGE_COLUMN_WIDTH, *widths[1:]]
            table = [["", *table[0]], *([entry_image(entry), *row] for (_, entry), row in zip(rows, table[1:], strict=True))]
        story.append(LongTable(
            table,
            colWidths=widths,
            repeatRows=1,
            style=[
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), 1, colors.black),
                ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.grey),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ],
        ))
    else:
        story.append(paragraph(texts["empty"], 10))

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=PAGE_SIZES[size],
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=title,
    )
    footer_canvas = type("ContentsCanvas", (NumberedCanvas,), {"footer": f"{title} · {code} · {as_of}"})
    document.build(story, canvasmaker=footer_canvas)
    buffer.seek(0)
    return buffer
