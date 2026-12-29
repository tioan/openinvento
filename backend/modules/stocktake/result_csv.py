"""The result of a stocktake as a table for a spreadsheet."""

import csv
import io

from django.utils import timezone

from openinvento.csv_cells import defused

COLUMNS = (
    "name", "type", "identifier", "expected", "expected_place", "result", "seen_in", "elsewhere", "moved_from", "moved_to",
    "stock_before", "lent", "counted", "change", "found_at", "found_by", "found_how", "moved_by", "counted_by", "lost_by",
)


def result_csv(overview):
    """One row per line. Names of columns, codes and formats don't depend on the language, so programs can read them.

    As long as the stocktake is running, what nobody has found is open, and change is what it has changed so far.
    """
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(COLUMNS)
    writer.writerows([_cell(row[name]) for name in COLUMNS] for row in map(_row, overview.data(overview.lines)))
    return output.getvalue().encode("utf-8-sig")


def _row(line):
    moved, count, lost = (line[name] or {} for name in ("moved", "count", "lost"))
    return {
        **{name: line[name] for name in ("name", "type", "identifier", "expected", "elsewhere", "found_how")},
        "expected_place": " › ".join(line["expected_path"]) if line["expected"] else "",
        "result": line["state"],
        "seen_in": line["seen_in_name"],
        "moved_from": moved.get("from_name"),
        "moved_to": moved.get("to_name"),
        "stock_before": count.get("before", lost.get("before")),
        "lent": count.get("lent", lost.get("lent")),
        "counted": count.get("counted"),
        "change": count.get("change", -lost["pieces"] if lost else None),
        "found_at": line["found_at"],
        "found_by": line["found_by"],
        "moved_by": moved.get("by"),
        "counted_by": count.get("by"),
        "lost_by": lost.get("by"),
    }


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):
        return defused(value["name"])
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return defused(value)
    return timezone.localtime(value).isoformat(timespec="seconds")
