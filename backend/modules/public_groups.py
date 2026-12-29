"""Extension point: groups of entries that visitors may know about, for modules with a public page of their own.

The module that has the groups registers a provider in the ready() of its AppConfig, and other modules ask
public_groups(), so neither has to import the other. It only ever names groups that are public right now, with the
entries visitors see in them. A caller treats every other id like one that never existed.
"""

from dataclasses import dataclass

from account_auth.models import InstanceSettings

# (module name, provider), or None as long as no module has registered one.
_registered = None


@dataclass(frozen=True)
class PublicGroup:
    # Stays the same when the group is renamed or gets a new public link, and doesn't lead to that link.
    id: str
    name: str
    entry_ids: frozenset
    # From modules.lending.kits().
    kit_ids: frozenset


def register_public_groups_provider(module_name, provider):
    """Let a module answer public_groups(). There can be only one such module.

    provider(inventory_id) returns a list of PublicGroup sorted by name. It is only called while the module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't have public groups, module {_registered[0]!r} already does.")
    _registered = (module_name, provider)


def public_groups(inventory_id):
    if _registered is None:
        return []
    module_name, provider = _registered
    if module_name not in InstanceSettings.get_solo().enabled_modules:
        return []
    return provider(inventory_id)
