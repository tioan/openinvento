"""The search over entries: words in any order, and filters that say how many entries each choice leaves.

The texts are compared here and not in the database. SQLite ignores case only for ASCII letters and stores the values
of category fields as JSON, so it can't find "Müller" with "mueller". Reading the texts of an inventory for each search
takes about 0.03 s for 1,000 entries, and there is no index that could get out of step.
"""

import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from django.db.models import F, Q

from .label_codes import normalize_label_code
from .lifecycle import ARCHIVED_STATUSES, PRESENT_STATUSES
from .models import ArticleFieldValue, Barcode, InventoryEntry
from .pieces import serial_numbers_of

# The key of the default field in category_defaults.py.
MANUFACTURER_FIELD = "manufacturer"
# What can be filtered by, as the names of the request parameters and of the attributes of _Entry.
FILTERS = ("manufacturer", "category", "tag", "type", "status")

_LETTERS = str.maketrans({"ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d"})
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})


def _spellings(text):
    """The text without regard to capitals, once without marks ("muller") and once with "ae", "oe", "ue" ("mueller")."""
    text = text.casefold()
    if text.isascii():
        return text, text
    text = unicodedata.normalize("NFC", text).translate(_LETTERS)

    def without_marks(value):
        return "".join(char for char in unicodedata.normalize("NFD", value) if not unicodedata.combining(char))

    return without_marks(text), without_marks(text.translate(_UMLAUTS))


def _key(name):
    """Names are the same without regard to capitals and spaces at the ends. The frontend does the same in filters.ts."""
    return (name or "").strip().lower()


def sort_key(text):
    """To sort texts for people: capitals and marks don't matter."""
    return _spellings(text)[0]


class Words:
    """The words of a search text. An entry fits if each of them is somewhere in its texts."""

    def __init__(self, text):
        self._words = [(*_spellings(word), word.replace("-", "").casefold()) for word in text.split()]
        self._label_code = normalize_label_code(text) if self._words else None

    def __bool__(self):
        return bool(self._words)

    def fit(self, texts, codes=()):
        """codes can be written with hyphens in the search, like on a label or a book."""
        plain, spelled = _spellings("\n".join((*texts, *codes)))
        joined_codes = "\n".join(codes).replace("-", "").casefold()
        return all(
            word in plain or umlauts in spelled or (code and code in joined_codes)
            for word, umlauts, code in self._words
        ) or (self._label_code is not None and self._label_code in codes)

    def any_in(self, code):
        """Whether at least one of the words is in this code."""
        plain, spelled = _spellings(code)
        joined = code.replace("-", "").casefold()
        return any(
            word in plain or umlauts in spelled or (code_word and code_word in joined)
            for word, umlauts, code_word in self._words
        )


@dataclass(slots=True)
class _Entry:
    pk: object
    name: str
    texts: list
    codes: list
    category: tuple
    type: tuple
    status: tuple
    manufacturer: tuple = ("",)
    # The names of the tags, or an empty name if there are none.
    tag: list = field(default_factory=list)

    def fits(self, filters, name):
        """Several manufacturers, categories or types widen the choice, each tag narrows it."""
        wanted = filters.get(name)
        if not wanted:
            return True
        keys = {_key(value) for value in getattr(self, name)}
        return wanted <= keys if name == "tag" else not wanted.isdisjoint(keys)


def visible_field_values(entries):
    """The values that the pages of these entries show. The field can be global or belong to the category."""
    return ArticleFieldValue.objects.filter(
        Q(field__category=None) | Q(field__category=F("entry__category")), entry__in=entries,
    )


def _load(entries, with_texts):
    columns = entries.order_by().values_list(
        "pk", "name", "description", "identifier", "label__code", "category__name", "type", "status",
    )
    found = {
        pk: _Entry(pk, name, [name, description or ""], [identifier, label_code or ""], (category or "",), (kind,), (status,))
        for pk, name, description, identifier, label_code, category, kind, status in columns
    }
    if with_texts:
        for pk, code in Barcode.objects.filter(entry__in=entries).order_by().values_list("entry", "value"):
            if pk in found:  # Not if it was added after the first query.
                found[pk].codes.append(code)
        for pk, matches in serial_numbers_of(entries).items():
            if pk in found:
                found[pk].codes += [match["serial_number"] for match in matches]
    values = visible_field_values(entries).filter(Q(field__key=MANUFACTURER_FIELD) | Q(field__field_type__in=("text", "barcode")))
    # A field of the category comes last, so its manufacturer wins over that of the global field.
    values = values.order_by(F("field__category").asc(nulls_first=True))
    for pk, key, value in values.values_list("entry", "field__key", "value"):
        # The field may have been changed to another type since the value was stored.
        if pk not in found or not isinstance(value, str) or not value.strip():
            continue
        found[pk].texts.append(value)
        if key == MANUFACTURER_FIELD:
            found[pk].manufacturer = (" ".join(value.split()),)
    tags = InventoryEntry.tags.through.objects.filter(inventoryentry__in=entries)
    for pk, name in tags.values_list("inventoryentry", "tag__name"):
        if pk in found:
            found[pk].tag.append(name)
    for entry in found.values():
        entry.tag = entry.tag or [""]
    return list(found.values())


def _choices(name, everything, searched, filters, chosen):
    """What can be chosen, the most frequent first and "not specified" (the key "") last.

    The count is the number of entries that are left with this choice. A choice that leaves none is only there if it was
    made, so that it can be taken back. ``chosen`` has the filters that the user has set, ``filters`` all that apply.
    """
    spellings = {}
    for entry in everything:
        for value in getattr(entry, name):
            spellings.setdefault(_key(value), Counter())[value.strip()] += 1
    wanted = chosen.get(name, set())
    for key in wanted - set(spellings):
        spellings[key] = Counter([key])
    if not any(spellings):
        return []
    # More tags narrow the choice, so theirs count too.
    others = [other for other in FILTERS if other != name or name == "tag"]
    counts = Counter(
        key
        for entry in searched if all(entry.fits(filters, other) for other in others)
        for key in {_key(value) for value in getattr(entry, name)}
    )
    choices = [
        {"key": key, "name": names.most_common(1)[0][0], "count": counts[key]}
        for key, names in spellings.items() if counts[key] or key in wanted
    ]
    return sorted(choices, key=lambda choice: (not choice["key"], -choice["count"], choice["key"]))


def search_entries(entries, text="", filters=None, with_choices=False, only=None):
    """The ids of the entries that fit, the choices for each filter, or None without with_choices, and how many archived
    entries fit that are left out because no status was asked for.

    entries is a queryset with what the user may see. filters has a list of names for each of FILTERS; "" stands for
    entries without one. only has the ids that are left by other filters, or is None. Entries with all words in their name come first, then it goes by name.
    """
    words = Words(text)
    chosen = {name: {_key(value) for value in values} for name, values in (filters or {}).items() if values}
    filters = {"status": set(PRESENT_STATUSES), **chosen}
    everything = _load(entries, bool(words))
    if only is not None:
        everything = [entry for entry in everything if entry.pk in only]
    searched = [entry for entry in everything if words.fit(entry.texts, entry.codes)] if words else everything
    found = [entry for entry in searched if all(entry.fits(filters, name) for name in FILTERS)]
    archived = 0 if "status" in chosen else sum(
        entry.status[0] in ARCHIVED_STATUSES and all(entry.fits(chosen, name) for name in FILTERS) for entry in searched
    )
    found.sort(key=lambda entry: (bool(words) and not words.fit([entry.name]), sort_key(entry.name), entry.pk))
    choices = {name: _choices(name, everything, searched, filters, chosen) for name in FILTERS} if with_choices else None
    return [entry.pk for entry in found], choices, archived
