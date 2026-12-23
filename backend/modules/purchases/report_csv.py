"""The insurance report as a table for a spreadsheet."""

import csv
import io

from openinvento.csv_cells import defused

from .report_sentences import disposals_summary, summary


def _file(columns, rows, sentences, texts):
    """Sentences go below the table, one per row, so the header is in the first one."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([texts(column) for column in columns])
    writer.writerows(rows)
    writer.writerow([])
    writer.writerows([defused(sentence)] for sentence in sentences)
    return output.getvalue().encode("utf-8-sig")


def report_csv(report, texts):
    """The articles, and below them what the report says about all of them together.

    Numbers have a decimal point and days are like 2026-03-01, whatever the language, so programs can read them.
    """
    columns = (
        "area", "place", "article", "number", "serial_numbers", "bought", "pieces", "each", "value", "currency", "notes",
    )
    rows = (line for group in report.groups for row in group.rows for line in _article(group, row, texts))
    return _file(columns, rows, summary(report, texts), texts)


def disposals_csv(report, texts):
    """The disposals of the period in a table of their own, because they have other columns than the articles."""
    options = report.options
    columns = ["day", "reason", "article", "place", "serial_numbers", "pieces", "value", "currency", "notes", "received", "received_currency"]
    columns += ["note"] * options.with_notes + ["recipient"] * options.with_recipients
    rows = (line for row in report.disposals for line in _disposal(row, options, texts))
    return _file(columns, rows, disposals_summary(report, texts), texts)


def _disposal(row, options, texts):
    names = [defused(text) for text in (row.name, " › ".join(row.place), ", ".join(row.serial_numbers))]
    what = [row.day.isoformat(), texts(f"reason_{row.reason}"), *names]
    notes = _notes(row, texts)
    [(received_currency, received)] = row.received.items() or [("", "")]
    more = [defused(row.note)] * options.with_notes + [defused(row.recipient)] * options.with_recipients
    (currency, amount), *others = sorted(row.amounts.items()) or [("", "")]
    yield [*what, row.pieces, amount, currency, notes, received, received_currency, *more]
    for currency, amount in others:
        yield [*what, "", amount, currency, notes, "", "", *more]


def _notes(row, texts):
    return "; ".join(texts(f"note_{note}") for note in row.notes)


def _article(group, row, texts):
    """One row, or if the article was bought in several currencies, another one with the value in each of them."""
    bought = "; ".join(f"{day.isoformat() if day else texts('no_date')} {shop}" for day, shop in row.purchases)
    article = [
        texts("without_area") if group.name is None else group.name, " › ".join(row.place), row.name, row.number,
        ", ".join(row.serial_numbers), bought,
    ]
    article = [defused(text) for text in article]
    notes = _notes(row, texts)
    each = "" if row.each is None else row.each
    (currency, amount), *others = sorted(row.amounts.items()) or [("", "")]
    yield [*article, row.pieces, each, amount, currency, notes]
    for currency, amount in others:
        # Without the number of pieces, so that adding up the column still gives the right one.
        yield [*article, "", "", amount, currency, notes]
