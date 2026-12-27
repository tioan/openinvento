"""The filters of the search that have no counts: place, stock, photo, attachments, dates,
field values and those of modules.

Each parameter narrows the choice. A value that makes no sense is an error, because ignoring it would show more
entries than were asked for.
"""

import re
from datetime import date, datetime, time, timedelta
from functools import cache

from django.db.models import Count, F, Q
from django.utils import timezone

from modules.entry_filters import search_filters
from openinvento.api_errors import invalid_parameter

from .category_defaults import DEFAULT_FIELDS
from .days import today, zones_of
from .models import ArticleAttachment, ArticleCategory, CategoryField, InventoryEntry
from .params import validate_inventory_uuid_param
from .search import visible_field_values

STOCK = ("low", "zero", "tracked", "untracked", "unnumbered")
PLACES = ("no_box", "direct", "none")
TIMES = {"created": "created_at", "updated": "updated_at"}
MINIMUM_FIELD = "minimum_quantity"
# field.<key>.<operation>, see _field_test().
FIELD_PARAMETER = re.compile(r"field\.([-\w]+)\.(from|to|days|is|empty)")
# Longer periods are typing errors, and the date has to stay in the calendar.
MAX_DAYS = 36500


def _one_of(params, name, allowed):
    value = params[name]
    if value not in allowed:
        raise invalid_parameter(name)
    return value


def _within(entries, root):
    """The entry and everything below it."""
    children = {}
    for pk, parent in entries.order_by().values_list("pk", "parent"):
        children.setdefault(parent, []).append(pk)
    found, waiting = {root}, [root]
    while waiting:
        new = [pk for pk in children.get(waiting.pop(), ()) if pk not in found]
        found.update(new)
        waiting.extend(new)
    return found


def _place(entries, value):
    """Articles that are in no box at any level (no_box), directly in an area (direct) or nowhere (none)."""
    articles = entries.filter(type="article")
    if value == "direct":
        return set(articles.filter(parent__type="area").values_list("pk", flat=True))
    if value == "none":
        return set(articles.filter(parent=None).values_list("pk", flat=True))
    rows = {pk: (parent, kind) for pk, parent, kind in entries.order_by().values_list("pk", "parent", "type")}

    def in_box(pk):
        seen = set()
        while pk in rows and pk not in seen:
            seen.add(pk)
            pk, kind = rows[pk]
            if kind == "box":
                return True
        return False

    return {pk for pk, (parent, kind) in rows.items() if kind == "article" and not in_box(parent)}


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _low_stock(entries):
    """Articles with stock tracking that have no more than their minimum quantity."""
    values = visible_field_values(entries).filter(field__key=MINIMUM_FIELD, entry__type="article", entry__stock_tracking=True)
    return {pk for pk, quantity, minimum in values.values_list("entry", "entry__quantity", "value") if is_number(minimum) and quantity <= minimum}


def _stock(entries, value):
    if value == "low":
        return _low_stock(entries)
    articles = entries.filter(type="article")
    if value == "unnumbered":
        # More in stock than there are serial numbers.
        numbered = Count("pieces", filter=Q(pieces__gone_at=None) & ~Q(pieces__serial_number=""))
        articles = InventoryEntry.objects.filter(pk__in=articles.order_by().values("pk")).annotate(numbered=numbered)
        return set(articles.filter(quantity__gt=F("numbered")).order_by().values_list("pk", flat=True))
    articles = articles.filter(quantity=0) if value == "zero" else articles.filter(stock_tracking=value == "tracked")
    return set(articles.values_list("pk", flat=True))


def _date(text):
    try:
        return date.fromisoformat(text) if len(text) == 10 else None
    except (TypeError, ValueError):
        return None


def _number(text):
    # float() also reads "nan", "1_000" and digits of other scripts.
    return float(text) if re.fullmatch(r"-?[0-9]{1,15}(\.[0-9]{1,10})?", text) else None


def _days(name, text):
    if not re.fullmatch(r"[0-9]{1,5}", text) or int(text) > MAX_DAYS:
        raise invalid_parameter(name)
    return int(text)


def _starts(day, zone):
    """When a day begins in a zone. The first and last days of the calendar have no such moment everywhere."""
    day = min(max(day, date(1, 1, 2)), date(9999, 12, 30))
    return datetime.combine(day, time(), tzinfo=zone or timezone.get_current_timezone())


def _times(entries, inventories, params, name):
    """Entries that were created or updated from or to a day, included, or in the last days up to today.

    A day is that of the inventory of the entry, see days.py.
    """
    wanted = []
    for operation in ("from", "to", "days"):
        parameter = f"{name}.{operation}"
        if not (text := params.get(parameter)):
            continue
        value = _days(parameter, text) if operation == "days" else _date(text)
        if value is None:
            raise invalid_parameter(parameter)
        wanted.append((operation, value))
    chosen = Q(pk__in=[])
    for zone, ids in zones_of(inventories).items():
        within = Q(inventory__in=ids)
        for operation, value in wanted:
            if operation == "days":
                value = timezone.localdate(timezone.now(), zone) - timedelta(days=value)
            if operation == "to":
                if value < date(9999, 12, 30):
                    within &= Q(**{f"{TIMES[name]}__lt": _starts(value + timedelta(days=1), zone)})
            else:
                within &= Q(**{f"{TIMES[name]}__gte": _starts(value, zone)})
        chosen |= within
    return set(entries.filter(chosen).values_list("pk", flat=True))


def _quantity(entries, params):
    chosen = Q(type="article")
    for operation, lookup in (("from", "gte"), ("to", "lte")):
        if text := params.get(f"quantity.{operation}"):
            if not re.fullmatch(r"-?[0-9]{1,9}", text):
                raise invalid_parameter(f"quantity.{operation}")
            chosen &= Q(**{f"quantity__{lookup}": int(text)})
    return set(entries.filter(chosen).values_list("pk", flat=True))


def _without_value(entries, key):
    """Articles whose page shows a field with this key, but no value for it."""
    fields = CategoryField.objects.filter(inventory__in=entries.values("inventory"), key=key)
    shown = set(fields.values_list("inventory", "category"))
    articles = entries.filter(type="article").values_list("pk", "inventory", "category")
    having = {pk for pk, inventory, category in articles if {(inventory, None), (inventory, category)} & shown}
    values = visible_field_values(entries).filter(field__key=key).values_list("entry", "value")
    return having - {pk for pk, value in values if value is not None and value != [] and str(value).strip()}


def _first_days(entries, inventories):
    """{id of the entry: today in its inventory}"""
    todays = {inventory.pk: today(inventory) for inventory in inventories}
    return {pk: todays[inventory] for pk, inventory in entries.order_by().values_list("pk", "inventory")}


def _field_test(name, operation, wanted, first_days):
    """A function that says whether the value of an entry, of this type, fits.

    from and to are dates or numbers and include the limit, days=30 are dates from today to 30 days from now, and is
    has true, false or the options of a select field, of which one has to fit.
    """
    if operation == "is":
        return lambda pk, kind, value: (
            value in wanted if kind == "select" else kind == "boolean" and isinstance(value, bool) and str(value).lower() in wanted
        )
    text = wanted[-1]
    if operation == "days":
        length = timedelta(days=_days(name, text))
        return lambda pk, kind, value: (
            kind == "date" and (day := _date(value)) is not None and first_days()[pk] <= day <= first_days()[pk] + length
        )
    kind_wanted, limit, read = ("date", _date(text), _date) if _date(text) else ("number", _number(text), lambda value: value if is_number(value) else None)
    if limit is None:
        raise invalid_parameter(name)

    def fits(pk, kind, value):
        found = read(value) if kind == kind_wanted else None
        return found is not None and (found >= limit if operation == "from" else found <= limit)

    return fits


def _by_fields(entries, tests):
    """tests is a list of (key, function)."""
    fitting = [set() for _ in tests]
    # The value of a field of the category comes later and wins over that of the global field with the same key.
    values = {}
    rows = visible_field_values(entries).filter(field__key__in={key for key, _ in tests}).order_by("field__category")
    for pk, key, category, kind, value in rows.values_list("entry", "field__key", "field__category", "field__field_type", "value"):
        if category is not None or (pk, key) not in values:
            values[pk, key] = (kind, value)
    for (pk, key), (kind, value) in values.items():
        for number, (wanted_key, fits) in enumerate(tests):
            if key == wanted_key and fits(pk, kind, value):
                fitting[number].add(pk)
    return fitting


def filter_entries(user, inventories, entries, params):
    """The ids of the entries that fit all parameters of this module, or None if there are none of them.

    params is a QueryDict. Returns the names of the parameters it has used as well.
    """
    found, used = [], set()

    if params.get("within"):
        used.add("within")
        root = validate_inventory_uuid_param(params["within"], "within")
        found.append(_within(entries, root) if entries.filter(pk=root).exists() else set())
    if params.get("place"):
        used.add("place")
        found.append(_place(entries, _one_of(params, "place", PLACES)))
    if params.get("stock"):
        used.add("stock")
        found.append(_stock(entries, _one_of(params, "stock", STOCK)))
    if params.get("image"):
        used.add("image")
        without = entries.filter(image=None) | entries.filter(image="")
        chosen = without if _one_of(params, "image", ("true", "false")) == "false" else entries.exclude(pk__in=without)
        found.append(set(chosen.values_list("pk", flat=True)))
    if params.get("attachment"):
        used.add("attachment")
        attached = set(ArticleAttachment.objects.filter(entry__in=entries).values_list("entry", flat=True))
        if _one_of(params, "attachment", ("true", "false")) == "false":
            attached = set(entries.values_list("pk", flat=True)) - attached
        found.append(attached)

    if chosen := {name for name in ("quantity.from", "quantity.to") if params.get(name)}:
        used |= chosen
        found.append(_quantity(entries, params))
    for name in TIMES:
        if chosen := {f"{name}.{operation}" for operation in ("from", "to", "days") if params.get(f"{name}.{operation}")}:
            used |= chosen
            found.append(_times(entries, inventories, params, name))

    tests = []
    first_days = cache(lambda: _first_days(entries, inventories))
    for name in params:
        if (match := FIELD_PARAMETER.fullmatch(name)) and (wanted := [value for value in params.getlist(name) if value]):
            used.add(name)
            if match[2] == "empty":
                _one_of(params, name, ("true",))
                found.append(_without_value(entries, match[1]))
            else:
                tests.append((match[1], _field_test(name, match[2], wanted, first_days)))
    if tests:
        found.extend(_by_fields(entries, tests))

    for name, entry_filter in search_filters().items():
        for value in filter(None, params.getlist(name)):
            used.add(name)
            if value not in {str(choice) for choice, _ in entry_filter.choices(user, inventories)}:
                raise invalid_parameter(name)
            found.append(entry_filter.find(user, inventories, value))

    return (set.intersection(*found) if found else None), used


def available_filters(user, inventories):
    """What the search page offers besides the filters with counts. Fields with the same key count as one."""
    fields, columns = {}, {}
    names = {field["key"] for field in DEFAULT_FIELDS}
    categories = dict(ArticleCategory.objects.filter(inventory__in=inventories).values_list("pk", "name"))
    for field in CategoryField.objects.filter(inventory__in=inventories).order_by("label", "pk"):
        columns.setdefault(field.key, field.label)
        shown = fields.setdefault((field.key, field.field_type), {
            "key": field.key, "label": field.label, "field_type": field.field_type, "options": [], "categories": set(),
        })
        shown["options"] += [option for option in field.options or [] if isinstance(option, str) and option not in shown["options"]]
        shown["categories"].add(categories.get(field.category_id))
    areas = InventoryEntry.objects.filter(inventory__in=inventories, type="area").order_by("name", "pk")
    return {
        # With the parent, to show and sort the areas by their path.
        "areas": list(areas.values("uuid", "name", "inventory", "parent")),
        "fields": [
            # A field for all categories needs no names of categories.
            {**field, "categories": [] if None in field["categories"] else sorted(field["categories"])}
            for field in sorted(fields.values(), key=lambda field: field["key"] not in names)
        ],
        # All fields, as columns of the table.
        "columns": [{"key": key, "label": label} for key, label in columns.items()],
        "modules": [
            {"name": name, "choices": [{"value": str(value), "name": label} for value, label in entry_filter.choices(user, inventories)]}
            for name, entry_filter in search_filters().items()
        ],
    }
