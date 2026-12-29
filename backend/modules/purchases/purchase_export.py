"""The purchases of an inventory as a table for a spreadsheet, on its own or in a ZIP file with the receipts.

This is not the export of the core, which never contains purchases (exports.py adds only values to it). Access isn't
checked here.
"""

import csv
import io
import tempfile
import zipfile
from shutil import copyfileobj

from inventory.days import day_of
from openinvento.csv_cells import defused

from .costs import exact_shares, rounded_shares
from .models import COMMERCIAL_FIELDS, COMMERCIAL_LINE_FIELDS, Purchase

_LINE = ("article", "quantity", "amount", "amount_with_shares", "warranty_until", "serial_numbers", "returned", "refund")
# For the whole purchase, so only in the first of its rows. Then every column with amounts can be added up.
_ONCE = ("postage", "discount")
_COMMERCIAL_ONCE = ("postage_tax_rate", "postage_net", "discount_tax_rate", "discount_net")
_INVOICE = tuple(name for name in COMMERCIAL_FIELDS if name not in _COMMERCIAL_ONCE)
_CANCELLED = ("cancelled_on", "cancel_reason")


def exported_purchases(inventory, period=None, with_cancelled=False):
    """The earliest first. With a period (first and last day), purchases without a date aren't in it."""
    purchases = Purchase.objects.filter(inventory=inventory)
    if period is not None:
        purchases = purchases.filter(purchased_on__range=period)
    if not with_cancelled:
        purchases = purchases.filter(cancelled_at=None)
    return purchases.order_by("purchased_on", "created_at", "pk").prefetch_related(
        "lines__entry", "lines__purchase", "lines__returns", "lines__pieces", "receipts",
    ).select_related("inventory")


def receipt_name(receipt, purchase):
    """The name of the file for whoever downloads it. The original one isn't stored."""
    day = [purchase.purchased_on.isoformat()] if purchase.purchased_on else []
    return "-".join(["receipt", *day, str(receipt.pk)[:8]]) + receipt.extension


def purchases_csv(purchases, commercial, with_cancelled):
    """One row per line. Names of columns and formats don't depend on the language, so programs can read them.

    An empty amount is unknown, 0.00 was free. A purchase without lines still has a row.
    """
    columns = (
        "purchase", "purchased_on", "shop", "order_number", *(_INVOICE if commercial else ()), "currency",
        *_LINE, *(COMMERCIAL_LINE_FIELDS if commercial else ()),
        *_ONCE, *(_COMMERCIAL_ONCE if commercial else ()),
        "note", "receipts", "receipt_links", *(_CANCELLED if with_cancelled else ()),
    )
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, columns, restval="", extrasaction="ignore")
    writer.writeheader()
    for purchase in purchases:
        for row in _rows(purchase):
            writer.writerow(row)
    return output.getvalue().encode("utf-8-sig")


def _rows(purchase):
    receipts = list(purchase.receipts.all())
    whole = {
        "purchase": purchase.pk,
        "purchased_on": purchase.purchased_on,
        "shop": defused(purchase.shop),
        "order_number": defused(purchase.order_number),
        "invoice_number": defused(purchase.invoice_number),
        "invoice_date": purchase.invoice_date,
        "currency": purchase.currency,
        "note": defused(purchase.note),
        "receipts": "; ".join(_marked(receipt, receipt_name(receipt, purchase)) for receipt in receipts if receipt.file),
        "receipt_links": "; ".join(_marked(receipt, receipt.link) for receipt in receipts if receipt.link),
        "cancelled_on": purchase.cancelled_at and day_of(purchase.cancelled_at, purchase.inventory),
        "cancel_reason": defused(purchase.cancel_reason),
    }
    once = {name: getattr(purchase, name) for name in (*_ONCE, *_COMMERCIAL_ONCE)}
    lines = list(purchase.lines.all())
    shares = rounded_shares(exact_shares(
        [line.amount for line in lines], [line.quantity for line in lines], purchase.postage, purchase.discount,
    ))
    for line, share in zip(lines, shares, strict=True):
        returns = list(line.returns.all())
        entry = line.current_entry
        yield {
            **whole, **once,
            "article": defused(entry.name if entry else line.entry_name),
            "quantity": line.quantity,
            "amount": line.amount,
            "amount_with_shares": share,
            "warranty_until": line.warranty_until,
            "serial_numbers": defused(", ".join(piece.serial_number for piece in line.pieces.all() if piece.serial_number)),
            "returned": sum(row.quantity for row in returns),
            "refund": sum(row.refund for row in returns),
            **{name: getattr(line, name) for name in COMMERCIAL_LINE_FIELDS},
        }
        once = {}
    if not lines:
        yield {**whole, **once}


def _marked(receipt, name):
    return f"{name} (replaced)" if receipt.replaced_at else name


def purchases_zip(purchases, commercial, with_cancelled):
    """A temporary file with the table and all receipts that were uploaded. The caller closes it."""
    purchases = list(purchases)
    result = tempfile.TemporaryFile()  # noqa: SIM115 - the caller streams and closes the file
    missing = []
    with zipfile.ZipFile(result, "w") as archive:
        archive.writestr(
            "purchases.csv", purchases_csv(purchases, commercial, with_cancelled), compress_type=zipfile.ZIP_DEFLATED,
        )
        for purchase in purchases:
            for receipt in purchase.receipts.all():
                if not receipt.file:
                    continue
                name = receipt_name(receipt, purchase)
                try:
                    source = receipt.file.storage.open(receipt.file.name, "rb")
                except FileNotFoundError:
                    missing.append(name)
                    continue
                # PDF, JPEG and PNG are compressed already.
                with source, archive.open(f"receipts/{name}", "w") as target:
                    copyfileobj(source, target)
        if missing:
            # Better than a ZIP file that looks complete.
            archive.writestr("missing-receipts.txt", "\n".join(["These files are missing on the server:", *missing, ""]))
    result.seek(0)
    return result
