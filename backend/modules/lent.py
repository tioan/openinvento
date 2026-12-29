"""Extension point: how many pieces of entries are lent out, for modules that compare the stock with what is there.

The stock of an article includes what is lent out. get_availability() only tells when all pieces are out.

The module that lends registers a provider in the ready() of its AppConfig, and other modules ask lent_pieces(), so
neither has to import the other. The answer never says to whom.
"""

from account_auth.models import InstanceSettings

# (module name, provider), or None as long as no module has registered one.
_registered = None


def register_lent_provider(module_name, provider):
    """Let a module answer lent_pieces(). There can be only one such module.

    provider(entry_ids) gets a non-empty list and returns {entry_id: pieces}, without the entries of which nothing
    is lent out. It is only called while the module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't lend pieces, module {_registered[0]!r} already does.")
    _registered = (module_name, provider)


def lent_pieces(entry_ids):
    """Return {entry_id: pieces} for the entries of which pieces are out now, without those that are only reserved.

    The number of queries doesn't depend on the number of entries. It can be more pieces than the entry has.
    """
    entry_ids = list(entry_ids)
    if not entry_ids or _registered is None:
        return {}
    module_name, provider = _registered
    if module_name not in InstanceSettings.get_solo().enabled_modules:
        return {}
    return provider(entry_ids)
