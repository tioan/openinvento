"""The insurance report as a PDF for printing and sending."""

import io
from itertools import accumulate

from PIL import Image as Photo
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Image,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    TableStyle,
)

from inventory.models import InventoryEntry
from inventory.pdf_text import BOLD, REGULAR, markup, register_fonts

from .report_sentences import closing, heading, total

MARGIN = 14 * mm
# reportlab keeps this much free inside the margins.
PADDING = 6
PHOTO_MM = 15
# Sharp enough for this size on paper, and a report on thousands of articles can still be sent by mail.
PHOTO_PIXELS = 160
# A row has to fit on a page. The CSV file has everything.
MAX_SERIAL_NUMBERS = 20
# Of all serial numbers together. A single one can have 100.
MAX_SERIAL_CHARACTERS = 600
MAX_PURCHASES = 3
MAX_PLACE = 200
WIDTH = A4[0] - 2 * (MARGIN + PADDING)
# Bought, pieces, per piece, value. The article gets the rest.
_OTHER_WIDTHS = [width * mm for width in (36, 13, 23, 25)]
_PHOTO_WIDTH = (PHOTO_MM + 2.4) * mm

_LINE = colors.HexColor("#c8c8c8")
_SHADE = colors.HexColor("#f0f0f0")


def _style(name, size=8, font=REGULAR, **options):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=size * 1.3, **options)


NORMAL = _style("normal")
SMALL = _style("small", 6.5, textColor=colors.HexColor("#555555"))
HEADER = _style("header", 7, BOLD)
HEADER_RIGHT = _style("header-right", 7, BOLD, alignment=2)
RIGHT = _style("right", alignment=2)
NAME = _style("name", 8, BOLD)
TITLE = _style("title", 16, BOLD, spaceAfter=2 * mm)
INVENTORY = _style("inventory", 11, BOLD, spaceAfter=2 * mm)
SENTENCE = _style("sentence", spaceAfter=1 * mm)
AREA = _style("area", 11, BOLD)
TOTAL = _style("total", 11, BOLD, spaceBefore=2 * mm, spaceAfter=2 * mm)

_ROWS = TableStyle([
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("SPAN", (0, 0), (-1, 0)),
    ("BACKGROUND", (0, 1), (-1, 1), _SHADE),
    ("LINEBELOW", (0, 1), (-1, -1), 0.4, _LINE),
    ("LEFTPADDING", (0, 1), (-1, -1), 1.2 * mm),
    ("LEFTPADDING", (0, 0), (-1, 0), 0),
    ("RIGHTPADDING", (0, 0), (-1, -1), 1.2 * mm),
    ("TOPPADDING", (0, 0), (-1, -1), 1 * mm),
    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2 * mm),
])


def report_pdf(report, texts, with_photos=True):
    register_fonts()
    output = io.BytesIO()
    title = f"{texts('title')}: {report.inventory}"
    document = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=MARGIN + 6 * mm,
        title=title, author="OpenInvento", lang=texts.language,
    )
    writer = _Writer(texts, with_photos)
    document.build(writer.story(report), canvasmaker=lambda *args, **options: _NumberedCanvas(
        *args, footer=f"{title} · {texts('as_of', date=texts.day(report.day))}", texts=texts, **options,
    ))
    return output.getvalue()


class _Writer:
    def __init__(self, texts, with_photos):
        self.texts = texts
        self.with_photos = with_photos

    def story(self, report):
        texts = self.texts
        story = [Paragraph(texts("title"), TITLE), Paragraph(markup(report.inventory)[0], INVENTORY)]
        story += [Paragraph(markup(line)[0], SENTENCE) for line in heading(report, texts)]
        if report.sums.articles:
            articles = texts.counted("articles", report.sums.articles)
            story.append(Paragraph(f"{texts('total')}: {total(report.sums, texts)} ({articles})", TOTAL))
        else:
            story.append(Paragraph(texts("nothing"), TOTAL))
        # Before the articles, so nobody takes the total for more than it is.
        story += [Paragraph(line, SENTENCE) for line in closing(report, texts)]
        for group in report.groups:
            name = markup(texts("without_area") if group.name is None else group.name)[0]
            story.append(self.table(name, group))
            story.append(Paragraph(f"{texts('total_of', area=name)}: {total(group.sums, texts)}", TOTAL))
        return story

    def table(self, name, group):
        """The name of the area is part of the table, so it is on every page of it."""
        texts = self.texts
        header = [Paragraph(texts(key), HEADER) for key in ("photo", "article", "bought")]
        header += [Paragraph(texts(key), HEADER_RIGHT) for key in ("pieces", "each", "value")]
        rows = [self.row(row) for row in group.rows]
        widths = [_PHOTO_WIDTH, WIDTH - _PHOTO_WIDTH - sum(_OTHER_WIDTHS), *_OTHER_WIDTHS]
        if not self.with_photos:
            header, rows = header[1:], [row[1:] for row in rows]
            widths = [_PHOTO_WIDTH + widths[1], *_OTHER_WIDTHS]
        title = [Paragraph(name, AREA), *[""] * (len(widths) - 1)]
        return LongTable([title, header, *rows], colWidths=widths, repeatRows=2, style=_ROWS, spaceBefore=6 * mm)

    def row(self, row):
        texts = self.texts
        whole = True

        def draw(text, style):
            nonlocal whole
            drawn, complete = markup(text)
            whole = whole and complete
            return Paragraph(drawn, style)

        article = [draw(row.name, NAME), draw(row.number, SMALL)]
        if row.place:
            place = " › ".join(row.place)
            article.append(draw(place if len(place) <= MAX_PLACE else f"{place[:MAX_PLACE]}…", SMALL))
        if row.serial_numbers:
            numbers = row.serial_numbers
            lengths = accumulate(len(number) for number in numbers[:MAX_SERIAL_NUMBERS])
            shown = sum(length <= MAX_SERIAL_CHARACTERS for length in lengths)
            article.append(draw(f"{texts('serial_numbers')}: {', '.join(numbers[:shown])}{self.more(numbers, shown)}", SMALL))
        article += [Paragraph(texts(f"note_{note}"), SMALL) for note in row.notes]

        bought = [
            draw(f"{texts.day(day) if day else texts('no_date')}, {shop}", NORMAL)
            for day, shop in row.purchases[:MAX_PURCHASES]
        ]
        if len(row.purchases) > MAX_PURCHASES:
            bought.append(Paragraph(self.more(row.purchases, MAX_PURCHASES).strip(), SMALL))
        if not whole:
            article.append(Paragraph(texts("missing_characters"), SMALL))

        each = ""
        if row.each is not None:
            each = texts.money(row.each, next(iter(row.amounts)))
            each = texts("each_average", amount=each) if row.each_is_average else each
        amounts = [texts.money(amount, currency) for currency, amount in sorted(row.amounts.items())]
        value = "<br/>".join(amounts) or texts("unknown")
        return [
            self.photo(row.photo) if self.with_photos else "", article, bought, Paragraph(texts.number(row.pieces), RIGHT),
            Paragraph(each, RIGHT), Paragraph(texts("at_least", amount=value) if row.at_least else value, RIGHT),
        ]

    def more(self, everything, shown):
        hidden = len(everything) - shown
        return f" {self.texts.counted('more', hidden)}" if hidden > 0 else ""

    @staticmethod
    def photo(name):
        """The photo as a small JPEG, or nothing if the file is missing or can't be read."""
        if not name:
            return ""
        try:
            with InventoryEntry._meta.get_field("image").storage.open(name) as file, Photo.open(file) as photo:
                photo.thumbnail((PHOTO_PIXELS, PHOTO_PIXELS))
                small = photo.convert("RGBA")
        except (OSError, ValueError, SyntaxError, Photo.DecompressionBombError):
            return ""
        page = Photo.new("RGB", small.size, "white")
        page.paste(small, mask=small)
        output = io.BytesIO()
        page.save(output, "JPEG", quality=75)
        scale = PHOTO_MM * mm / max(small.size)
        return Image(output, small.width * scale, small.height * scale)


class _NumberedCanvas(Canvas):
    """Writes "Page 2 of 7" once the number of pages is known."""

    def __init__(self, *args, footer, texts, **options):
        super().__init__(*args, **options)
        self._footer = footer
        self._texts = texts
        self._finished = []

    def showPage(self):
        self._finished.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for number, state in enumerate(self._finished, 1):
            self.__dict__.update(state)
            self._draw_footer(self._texts("page", page=number, pages=len(self._finished)))
            super().showPage()
        super().save()

    def _draw_footer(self, page):
        left, number_width = MARGIN + PADDING, 30 * mm
        number = Paragraph(page, _style("page", 7, alignment=2))
        number.wrap(number_width, MARGIN)
        number.drawOn(self, left + WIDTH - number_width, MARGIN)
        name = Paragraph(markup(self._footer)[0], _style("footer", 7))
        # A very long name of the inventory continues on lines below. The margin has room for three.
        _, height = name.wrap(WIDTH - number_width, MARGIN)
        name.drawOn(self, left, MARGIN + 7 * 1.3 - height)
