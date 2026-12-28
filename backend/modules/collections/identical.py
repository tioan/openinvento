"""Entries that exist several times, which the public view shows once with a list of each one.

See dev-docs/public-identical-entries.md.
"""

import unicodedata
from collections import defaultdict


def _plain(text):
    """The text as it is compared: ignoring case and superfluous spaces."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def identical_groups(items, manufacturers, unlendable):
    """{entry id: group} for the collection entries that have a twin among the given ones.

    Twins have the same type, name, manufacturer and category, and either all or none of them can be asked for.
    manufacturers is {entry id: manufacturer}, released to visitors or not; unlendable the ids of the entries that are
    not lendable. The group is an opaque text: the public id of the first of them.
    """
    found = defaultdict(list)
    for item in items:
        entry = item.entry
        key = (
            entry.type, _plain(entry.name), _plain(manufacturers.get(entry.pk, "")), entry.category_id,
            entry.pk in unlendable,
        )
        found[key].append(item)
    return {item.entry_id: str(twins[0].public_id) for twins in found.values() if len(twins) > 1 for item in twins}
