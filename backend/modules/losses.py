"""Extension point: recording that pieces got lost, for modules that notice it.

The module that keeps such records registers in the ready() of its AppConfig, and other modules use recording_losses(),
so neither has to import the other. Without such a module, or if the person may not record there, the module that noticed
the loss only lowers the stock itself.
"""

from contextlib import contextmanager

from account_auth.models import InstanceSettings

# (module name, may_record, recording), or None as long as no module has registered them.
_registered = None


def register_losses_provider(module_name, may_record, recording):
    """Let a module record losses. There can be only one such module.

    may_record(user, inventory_id) says whether this person may do it in this inventory.
    recording(user, inventory_id) is a context manager, only used if they may. It takes the lock of the module and gives
    an object with two methods:

    - record(entry_id, quantity, piece_ids) takes the pieces of an article out of the stock and records them as lost.
      piece_ids names the recorded ones among them. It returns a reference, a text of at most 100 characters.
    - undo(reference) deletes that record and puts its pieces back into the stock. If the record doesn't exist any more,
      its pieces are back already, and nothing happens.

    Both are only called while the module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't record losses, module {_registered[0]!r} already does.")
    _registered = (module_name, may_record, recording)


def may_record_losses(user, inventory_id):
    """Whether a loss is recorded somewhere if this person finds out about it."""
    if _registered is None or _registered[0] not in InstanceSettings.get_solo().enabled_modules:
        return False
    return _registered[1](user, inventory_id)


@contextmanager
def recording_losses(user, inventory_id):
    """Gives what record() and undo() are called on, or None if nothing is recorded or the person may not do it.

    Enter it inside of a transaction and before locked_entries(). The module takes its own lock first and locks the
    entries after that, and in the other order two requests could wait for each other. Entries that were read before
    record() or undo() don't know the new stock.
    """
    if not may_record_losses(user, inventory_id):
        yield None
        return
    with _registered[2](user, inventory_id) as recorder:
        yield recorder
