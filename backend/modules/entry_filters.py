"""Extension point: filters of a module for the search over entries.

A module registers its filter in the ready() of its AppConfig. The search asks search_filters(), so neither has to
import the other.
"""

from collections.abc import Callable
from dataclasses import dataclass

from account_auth.models import InstanceSettings


@dataclass(frozen=True)
class EntryFilter:
    # The name of the request parameter. The frontend translates it as search.moduleFilters.<name>.label.
    name: str
    # choices(user, inventories) returns the values to choose from as [(value, English name)]. The frontend translates
    # names as search.moduleFilters.<name>.<value> and shows the name without a translation.
    choices: Callable
    # find(user, inventories, value) returns the ids of the entries that fit. It is only called with a value from
    # choices() and may contain entries of other inventories. It must not tell what the user can't see elsewhere.
    find: Callable


_registered = {}


def register_entry_filter(module_name, entry_filter):
    """Add a filter. It is only there while the module is enabled."""
    taken = _registered.get(entry_filter.name)
    if taken is not None and taken[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't add the filter {entry_filter.name!r}, module {taken[0]!r} already does.")
    _registered[entry_filter.name] = (module_name, entry_filter)


def search_filters():
    """The filters of all enabled modules, as {name: EntryFilter}."""
    if not _registered:
        return {}
    enabled = InstanceSettings.get_solo().enabled_modules
    return {name: entry_filter for name, (module_name, entry_filter) in _registered.items() if module_name in enabled}
