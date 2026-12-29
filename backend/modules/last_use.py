"""Extension point: when entries were last used, for modules that look for what nobody needs any more.

What a module does with an entry doesn't always change the entry, like lending it. Such a module registers a provider in
the ready() of its AppConfig, and other modules ask last_uses(). The answer never says who used it.
"""

from account_auth.models import InstanceSettings

_providers = {}


def register_last_use_provider(module_name, provider):
    """Let a module answer last_uses(). Several modules can, each with one provider.

    provider(entries) gets a queryset of entries and returns {entry_id: datetime}, without those it never used. What is in
    use at the moment has the current time. The number of its queries must not depend on the number of entries. It is
    only called while the module is enabled.
    """
    registered = _providers.get(module_name)
    if registered is not None and registered is not provider:
        raise ValueError(f"Module {module_name!r} already has a provider for the last use of entries.")
    _providers[module_name] = provider


def last_uses(entries):
    """Return {entry_id: datetime} with the newest use of each entry of the queryset that a module knows."""
    enabled = InstanceSettings.get_solo().enabled_modules
    found = {}
    for module_name, provider in _providers.items():
        if module_name in enabled:
            for pk, used in provider(entries).items():
                found[pk] = max(used, found.get(pk, used))
    return found
