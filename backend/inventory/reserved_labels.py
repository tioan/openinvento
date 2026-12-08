"""Preprinted label sheets: reserve label codes for an inventory, print them, assign them later.

A ReservedLabel is a label code that was printed before any entry exists for it. Assigning it deletes the
reservation and creates the entry's Label with the same code in one transaction. Codes are unique across
Label and ReservedLabel: each table has its own unique constraint, generate_unused_codes avoids taken codes,
and reserve_labels checks the Label table again inside the transaction that stores the codes.

Residual risk: on a database with weaker isolation than SQLite, two concurrent requests could each miss the
other's uncommitted insert. The chance that both draw the same random 35-bit code is about 1 in 3.4e10 per
pair, and the unique constraints still stop duplicates inside one table.
"""
import re
from io import BytesIO

from django.db import IntegrityError, transaction
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, A5, LETTER
from reportlab.pdfgen import canvas

from openinvento.api_errors import api_error

from .code_utils import label_code_scan_url, scan_base_url
from .label_codes import MAX_ATTEMPTS, format_label_code, generate_unused_codes
from .models import Label, ReservedLabel

RESERVE_MIN = 1
RESERVE_MAX = 500
LABELS_PER_PAGE = 8
COUNT_PATTERN = re.compile(r"[0-9]{1,4}")
PAGE_SIZES = {"a4": A4, "a5": A5, "letter": LETTER}


def parse_count(value):
    """The label count as an int in RESERVE_MIN..RESERVE_MAX, or None if the value is not accepted.

    Accepts an int (not a bool) or a string of one to four ASCII digits. Floats and everything else are rejected.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and COUNT_PATTERN.fullmatch(value):
        number = int(value)
    else:
        return None
    return number if RESERVE_MIN <= number <= RESERVE_MAX else None


def generate_reserved_codes_pdf(codes, grouping, size, layout, code_type, error_correction, use_urls) -> BytesIO:
    """A sheet with eight labels per page: the QR code or barcode and the grouped code, no name or caption."""
    page_width, page_height = PAGE_SIZES[size]
    columns, rows = (2, 4) if layout == "horizontal" else (4, 2)
    cell_width = page_width / columns
    cell_height = page_height / rows
    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer, pagesize=(page_width, page_height))

    for number, code in enumerate(codes):
        page_index = number % LABELS_PER_PAGE
        if page_index == 0 and number:
            pdf.showPage()
        origin_x = (page_index % columns) * cell_width
        origin_y = (rows - 1 - page_index // columns) * cell_height

        pdf.setStrokeColor(colors.lightgrey)
        pdf.rect(origin_x, origin_y, cell_width, cell_height)
        pdf.setFillColor(colors.black)

        if code_type == "qr":
            value = label_code_scan_url(code) if use_urls and scan_base_url() else code
            widget = QrCodeWidget(value, barLevel=error_correction)
            bounds = widget.getBounds()
            drawing_size = min(cell_width * 0.62, cell_height * 0.62)
            drawing = Drawing(
                drawing_size,
                drawing_size,
                transform=[drawing_size / (bounds[2] - bounds[0]), 0, 0, drawing_size / (bounds[3] - bounds[1]), 0, 0],
            )
            drawing.add(widget)
            drawing_x = origin_x + (cell_width - drawing_size) / 2
            drawing_y = origin_y + (cell_height - drawing_size) / 2
            renderPDF.draw(drawing, pdf, drawing_x, drawing_y)
            text_y = drawing_y - 16
        else:
            barcode = createBarcodeDrawing("Code128", value=code, barHeight=cell_height * 0.38, barWidth=1.0)
            # A narrow cell (A5, four columns) is smaller than the barcode at its natural width.
            factor = min(1.0, cell_width * 0.9 / barcode.width)
            barcode.scale(factor, factor)
            drawing_y = origin_y + cell_height * 0.25
            renderPDF.draw(barcode, pdf, origin_x + (cell_width - barcode.width * factor) / 2, drawing_y)
            text_y = drawing_y - 16

        pdf.setFont("Courier-Bold", 12)
        pdf.drawCentredString(origin_x + cell_width / 2, text_y, format_label_code(code, grouping))

    pdf.save()
    pdf_buffer.seek(0)
    return pdf_buffer


def labels_with_codes(codes) -> bool:
    """Whether any of the codes is already a Label. The seam of the cross-table check in reserve_labels."""
    return Label.objects.filter(code__in=codes).exists()


def reserve_labels(inventory, count, render):
    """Store count new reserved codes for the inventory and render them. Returns (codes, rendered).

    render(codes) builds the sheet without database access, before the short transaction that stores the codes,
    so a failed render never loses codes and a slow render never holds the write lock. A clash with a
    concurrent writer (any IntegrityError) discards the sheet and retries with new codes, at most
    MAX_ATTEMPTS times.
    """
    for _ in range(MAX_ATTEMPTS):
        codes = generate_unused_codes(count)
        rendered = render(codes)
        try:
            with transaction.atomic():
                ReservedLabel.objects.bulk_create([ReservedLabel(inventory=inventory, code=code) for code in codes])
                if labels_with_codes(codes):
                    raise IntegrityError("A label code was taken in the meantime.")
        except IntegrityError:
            continue
        return codes, rendered
    raise RuntimeError("Could not reserve free label codes.")


def assign_reserved_label(reservation, entry) -> Label:
    """Turn the reservation into the entry's Label, in one transaction.

    Raises label_already_assigned if the entry has a label (also when another request gave it one in between,
    in which case the reservation stays) and reserved_code_unknown if another request used the reservation first.
    """
    if Label.objects.filter(entry_id=entry.pk).exists():
        raise api_error("label_already_assigned")
    with transaction.atomic():
        deleted, _ = ReservedLabel.objects.filter(pk=reservation.pk).delete()
        if not deleted:
            raise api_error("reserved_code_unknown")
        try:
            with transaction.atomic():
                return Label.objects.create(entry_id=entry.pk, code=reservation.code)
        except IntegrityError:
            raise api_error("label_already_assigned") from None
