"""Extension point: which recorded pieces left the stock because they were sold, for modules that record other reasons.

The module that sells registers a provider in the ready() of its AppConfig, and other modules ask sold_pieces(), so
neither has to import the other. The answer never says to whom.
"""

from account_auth.models import InstanceSettings

# (module name, provider), or None as long as no module has registered one.
_registered = None


def register_sold_provider(module_name, provider):
    """Let a module answer sold_pieces(). There can be only one such module.

    provider(piece_ids) gets a non-empty list and returns the ids of those that are gone because they were sold. One
    that came back and left the stock in another way isn't among them. It is only called while the module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't sell pieces, module {_registered[0]!r} already does.")
    _registered = (module_name, provider)


def sold_pieces(piece_ids):
    """Return the ids of the pieces that are gone because they were sold, as a set.

    The number of queries doesn't depend on the number of pieces.
    """
    piece_ids = list(piece_ids)
    if not piece_ids or _registered is None:
        return set()
    module_name, provider = _registered
    if module_name not in InstanceSettings.get_solo().enabled_modules:
        return set()
    return set(provider(piece_ids))
