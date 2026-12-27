"""The columns of the search results as a table: to show them, to sort by them and to export them as CSV."""

import csv
import io
import re

from django.http import HttpResponse
from django.utils import timezone

from openinvento.csv_cells import defused

from .entry_filters import is_number
from .models import Barcode, InventoryEntry
from .search import sort_key, visible_field_values

# The column of a category field is field.<key>.
FIELD_COLUMN = re.compile(r"field\.([-\w]+)")
_DATABASE = {
    "name": "name", "type": "type", "identifier": "identifier", "label_code": "label__code", "category": "category__name",
    "quantity": "quantity", "description": "description", "inventory": "inventory__name", "created": "created_at",
    "updated": "updated_at", "status": "status", "status_on": "status_on", "status_note": "status_note",
}
COLUMNS = (*_DATABASE, "location", "tags", "barcodes")


def is_column(name):
    return name in COLUMNS or FIELD_COLUMN.fullmatch(name) is not None


def _lists(rows):
    found = {}
    for pk, value in rows:
        found.setdefault(pk, []).append(value)
    return found


def _locations(entries):
    """The names of everything an entry is in, from the outside to the inside."""
    parents = {pk: (parent, name) for pk, parent, name in entries.order_by().values_list("pk", "parent", "name")}

    def path(pk):
        names, seen = [], {pk}
        parent = parents[pk][0]
        while parent in parents and parent not in seen:
            seen.add(parent)
            names.append(parents[parent][1])
            parent = parents[parent][0]
        return " / ".join(reversed(names))

    return {pk: path(pk) for pk in parents}


def column_values(entries, columns):
    """{column: {id of the entry: value}} for all entries of the queryset. Entries without a value may be missing."""
    values = {}
    wanted = [column for column in columns if column in _DATABASE]
    if wanted:
        rows = list(entries.order_by().values_list("pk", *(_DATABASE[column] for column in wanted)))
        for number, column in enumerate(wanted, start=1):
            values[column] = {row[0]: row[number] for row in rows}
    if "location" in columns:
        values["location"] = _locations(entries)
    if "tags" in columns:
        tags = InventoryEntry.tags.through.objects.filter(inventoryentry__in=entries).order_by("tag__name")
        values["tags"] = _lists(tags.values_list("inventoryentry", "tag__name"))
    if "barcodes" in columns:
        values["barcodes"] = _lists(Barcode.objects.filter(entry__in=entries).order_by("pk").values_list("entry", "value"))
    keys = {match[1]: column for column in columns if (match := FIELD_COLUMN.fullmatch(column))}
    if keys:
        for column in keys.values():
            values[column] = {}
        categories = {}
        for pk, key, category, value in visible_field_values(entries).filter(field__key__in=keys).values_list(
            "entry", "field__key", "field__category", "value",
        ):
            # The field of the category wins over the global one with the same key.
            if category is not None or (pk, key) not in categories:
                categories[pk, key] = category
                values[keys[key]][pk] = value
    return values


def sort_by_column(entries, ids, column, descending=False):
    """The ids in the order of a column. Those without a value come last, those with the same value keep their order."""
    values = column_values(entries, [column])[column]

    def key(pk):
        value = values[pk]
        if is_number(value) or isinstance(value, bool):
            return (0, value)
        return (1, sort_key(", ".join(value) if isinstance(value, list) else str(value)))

    with_value = [pk for pk in ids if values.get(pk) not in (None, "", [])]
    known = set(with_value)
    return sorted(with_value, key=key, reverse=descending) + [pk for pk in ids if pk not in known]


def entries_csv(entries, ids, columns):
    """The table as the bytes of a CSV file, with the names of the columns in the first row."""
    values = column_values(entries, columns)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    # No formulas in here: is_column() only lets through fixed names and those that start with "field.".
    writer.writerow(columns)

    def cell(value):
        if isinstance(value, bool):
            return str(value).lower()
        if value is None or is_number(value):
            return value
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return defused(", ".join(map(str, value)) if isinstance(value, list) else str(value))

    for pk in ids:
        writer.writerow([cell(values[column].get(pk)) for column in columns])
    # With a byte order mark, spreadsheets read the letters right.
    return output.getvalue().encode("utf-8-sig")


def csv_response(entries, ids, columns):
    """The table as a download."""
    response = HttpResponse(entries_csv(entries, ids, columns), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="entries-{timezone.localdate().isoformat()}.csv"'
    return response
