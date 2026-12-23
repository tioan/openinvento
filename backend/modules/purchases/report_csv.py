"""The insurance report as a table for a spreadsheet."""

import csv
import io

from openinvento.csv_cells import defused

from .report_sentences import summary


def report_csv(report, texts):
    """The articles, and below them what the report says about all of them together, one sentence per row.

    Numbers have a decimal point and days are like 2026-03-01, whatever the language, so programs can read them.
    """
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([texts(key) for key in (
        "area", "place", "article", "number", "serial_numbers", "bought", "pieces", "each", "value", "currency", "notes",
    )])
    for group in report.groups:
        for row in group.rows:
            writer.writerows(_article(group, row, texts))
    writer.writerow([])
    writer.writerows([defused(line)] for line in summary(report, texts))
    return output.getvalue().encode("utf-8-sig")


def _article(group, row, texts):
    """One row, or if the article was bought in several currencies, another one with the value in each of them."""
    bought = "; ".join(f"{day.isoformat() if day else texts('no_date')} {shop}" for day, shop in row.purchases)
    article = [
        texts("without_area") if group.name is None else group.name, " › ".join(row.place), row.name, row.number,
        ", ".join(row.serial_numbers), bought,
    ]
    article = [defused(text) for text in article]
    notes = "; ".join(texts(f"note_{note}") for note in row.notes)
    each = "" if row.each is None else row.each
    (currency, amount), *others = sorted(row.amounts.items()) or [("", "")]
    yield [*article, row.pieces, each, amount, currency, notes]
    for currency, amount in others:
        # Without the number of pieces, so that adding up the column still gives the right one.
        yield [*article, "", "", amount, currency, notes]
