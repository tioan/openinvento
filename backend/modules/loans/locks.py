"""Articles and boxes that are not lendable, see models.LendingLock.

Every way of lending out, reserving or asking refuses them, behind locked_entries() so that a lock set at the same moment
isn't missed. A lock says nothing about pieces: the free pieces of an entry stay what they are, because selling and
purchases count with them too, see modules/lending.py.
"""

from openinvento.api_errors import ApiError, api_error

from .models import LendingLock


def locked_ids(entry_ids):
    """Which of these entries are not lendable."""
    return set(LendingLock.objects.filter(entry__in=entry_ids).values_list("entry_id", flat=True))


def require_lendable(entries):
    """Refuse everything if one of these entries is not lendable, and name each that isn't."""
    entries = {entry.pk: entry for entry in entries}
    locked = locked_ids(entries)
    if locked:
        names = sorted((entries[pk].name for pk in locked), key=str.casefold)
        raise api_error(ApiError.ENTRY_NOT_LENDABLE, params={"names": names})


def set_lendable(entry_ids, lendable):
    """Make articles and boxes lendable or not, behind locked_entries(). Returns how many of them changed."""
    locked = locked_ids(entry_ids)
    if lendable:
        LendingLock.objects.filter(entry__in=locked).delete()
        return len(locked)
    LendingLock.objects.bulk_create(LendingLock(entry_id=pk) for pk in entry_ids if pk not in locked)
    return len(entry_ids) - len(locked)
