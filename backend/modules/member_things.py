"""Extension point: what depends on a member of an inventory, and what of an inventory is public.

An Admin sees it before they lower the role of a member or remove them, and before only Admins may make things public. A
module registers each kind in the ready() of its AppConfig.
"""

from collections import Counter
from dataclasses import dataclass

from account_auth.models import InstanceSettings

# {kind: (module name, provider, needs_edit, is_public)}
_registered = {}


@dataclass(frozen=True)
class MemberThing:
    # The id of the member it depends on, or None for something that belongs to the inventory.
    user_id: int | None
    name: str = ""
    # The page in the app where it can be changed.
    path: str = ""


def register_member_things(module_name, kind, provider, *, needs_edit, is_public):
    """Let a module name such things. The frontend has a text for each kind (roles.things.<kind>). A
    module from outside names its kinds "<module-name>.<kind>", with the text under modules.<module-name>.<kind>.

    provider(inventory_id) returns a list of MemberThing. needs_edit says whether they end for a member whose role goes
    below Editor, for example because their public page closes then. is_public is for what people without an account see
    at the moment; a provider leaves out what isn't. It is only called while the module is enabled.
    """
    if kind in _registered and _registered[kind][0] != module_name:
        raise ValueError(f"Module {module_name!r} can't use the kind {kind!r}, module {_registered[kind][0]!r} has it.")
    _registered[kind] = (module_name, provider, needs_edit, is_public)


def _enabled():
    enabled = InstanceSettings.get_solo().enabled_modules
    return [(kind, *rest) for kind, (module, *rest) in sorted(_registered.items()) if module in enabled]


def things_of_members(inventory_id):
    """{user id: [{"kind", "count", "needs_edit"}]}"""
    found = {}
    for kind, provider, needs_edit, _is_public in _enabled():
        for user_id, count in Counter(thing.user_id for thing in provider(inventory_id)).items():
            if user_id is not None:
                found.setdefault(user_id, []).append({"kind": kind, "count": count, "needs_edit": needs_edit})
    return found


def public_things(inventory_id):
    """[(kind, MemberThing)] of everything that is public."""
    return [
        (kind, thing)
        for kind, provider, _needs_edit, is_public in _enabled() if is_public
        for thing in provider(inventory_id)
    ]
