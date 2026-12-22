"""Extension point: whether entries are available or lent out, for modules that want to show it.

The module that knows registers a provider in the ready() of its AppConfig, and other modules ask
get_availability(), so neither has to import the other. The answer never says who has an entry,
since when or until when, so it may be shown to people who aren't signed in.
"""

from django.db import models

from account_auth.models import InstanceSettings


class Availability(models.TextChoices):
    AVAILABLE = "available", "Available"
    LENT_OUT = "lent_out", "Lent out"
    UNAVAILABLE = "unavailable", "Unavailable"


# (module name, provider), or None as long as no module has registered one.
_registered = None


def register_availability_provider(module_name, provider):
    """Let a module answer get_availability(). There can be only one such module.

    provider(entries) gets a non-empty list of InventoryEntry objects and returns
    {entry.pk: Availability}, without the entries it has no status for. It is only called while the
    module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(
            f"Module {module_name!r} can't provide the availability, module {_registered[0]!r} already does."
        )
    _registered = (module_name, provider)


def get_availability(entries):
    """Return {entry.pk: Availability} for the given InventoryEntry objects.

    LENT_OUT means that all pieces of the entry are lent out: of an article with quantity 10, one can be
    out and it is still AVAILABLE. UNAVAILABLE means that no piece can be lent, but not all of them are out:
    some came back with a problem that isn't resolved yet, or are held for a buyer.

    An entry without a status is missing from the result: its type can't be lent, or the module that
    knows is disabled. The number of queries doesn't depend on the number of entries, so ask once
    for a whole list. Access isn't checked: only pass entries the caller may show.
    """
    entries = list(entries)
    if not entries or _registered is None:
        return {}
    module_name, provider = _registered
    if module_name not in InstanceSettings.get_solo().enabled_modules:
        return {}
    return provider(entries)
