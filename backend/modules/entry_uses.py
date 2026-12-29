"""Extension point: what entries are still in use for, so that nobody deletes them without knowing.

What a module stores about an entry, like a loan, disappears with the entry. A module that keeps promises or open
matters there registers a provider in the ready() of its AppConfig. Everything that deletes entries or moves them to
another inventory goes through inventory/deleting.py, which asks entry_uses(). The answer never says who is involved.
"""

from enum import StrEnum

from account_auth.models import InstanceSettings


class EntryUse(StrEnum):
    # The frontend translates them (deleting.uses.<value>).
    LENT = "lent"
    RESERVED = "reserved"
    # Returned with a problem that nobody has resolved yet.
    PROBLEM = "problem"
    # Held for buyers.
    HELD = "held"


_providers = {}


def register_entry_uses_provider(module_name, provider):
    """Let a module answer entry_uses(). Several modules can, each with one provider.

    provider(entry_ids) gets a non-empty list and returns {EntryUse: ids of the entries}. The number of its queries must
    not depend on the number of entries. It is only called while the module is enabled.
    """
    registered = _providers.get(module_name)
    if registered is not None and registered is not provider:
        raise ValueError(f"Module {module_name!r} already has a provider for the uses of entries.")
    _providers[module_name] = provider


def entry_uses(entry_ids):
    """Return {EntryUse: set of ids} for the entries that are in use, in the order of EntryUse. Empty if none is."""
    entry_ids = list(entry_ids)
    if not entry_ids or not _providers:
        return {}
    enabled = InstanceSettings.get_solo().enabled_modules
    found = {use: set() for use in EntryUse}
    for module_name, provider in _providers.items():
        if module_name in enabled:
            for use, ids in provider(entry_ids).items():
                found[EntryUse(use)].update(ids)
    return {use: ids for use, ids in found.items() if ids}
