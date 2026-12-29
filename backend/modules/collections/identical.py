"""Entries that exist several times, which the public view shows once with a list of each one.

See dev-docs/public-identical-entries.md.
"""

import unicodedata
from collections import defaultdict

from modules.public_filters import manufacturers_of


def _plain(text):
    """The text as it is compared: ignoring case and superfluous spaces."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def identical_groups(items, manufacturers):
    """{entry id: group} for the collection entries that have a twin among the given ones.

    Twins have the same type, name, manufacturer and category. manufacturers is {entry id: manufacturer}, released to
    visitors or not. The group is an opaque text: the public id of the first of them.
    """
    found = defaultdict(list)
    for item in items:
        entry = item.entry
        key = (entry.type, _plain(entry.name), _plain(manufacturers.get(entry.pk, "")), entry.category_id)
        found[key].append(item)
    return {item.entry_id: str(twins[0].public_id) for twins in found.values() if len(twins) > 1 for item in twins}


def public_groups(collection, items, shown):
    """identical_groups() of the items of a public page, or None while the owner doesn't show identical ones together.

    shown is a queryset with the entries of the items.
    """
    if not collection.group_identical:
        return None
    # Unreleased manufacturers tell entries apart as well; visitors don't learn them from that.
    return identical_groups(items, manufacturers_of(shown))
