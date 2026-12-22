"""Extension point: what visitors may know about offers for entries, for modules that show entries publicly.

The module that has the offers registers a provider in the ready() of its AppConfig, and other modules ask
public_offers(), so neither has to import the other. The answer only has what is public anyway: nothing while the
module's own public page is private.
"""

from dataclasses import dataclass, field

from account_auth.models import InstanceSettings

# (module name, provider), or None as long as no module has registered one.
_registered = None


@dataclass(frozen=True)
class PublicOffers:
    # What the frontend component registered with registerPublicOffer() gets for all offers. Visitors see everything in it.
    page: dict
    # The same for one offer, by the id of the entry or kit.
    entries: dict = field(default_factory=dict)
    kits: dict = field(default_factory=dict)


def register_public_offers_provider(module_name, provider):
    """Let a module answer public_offers(). There can be only one such module.

    provider(inventory_id) returns PublicOffers, or None while visitors can't see any. It is only called while the
    module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't have offers, module {_registered[0]!r} already does.")
    _registered = (module_name, provider)


def has_public_offers():
    """Whether an enabled module can have offers, so that a setting for them makes sense."""
    return _registered is not None and _registered[0] in InstanceSettings.get_solo().enabled_modules


def public_offers(inventory_id):
    return _registered[1](inventory_id) if has_public_offers() else None
