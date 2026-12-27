"""Records what other modules find to be lost as disposals (modules/losses.py)."""

from contextlib import contextmanager
from dataclasses import dataclass

from account_auth.models import CustomUser
from inventory.days import today

from .access import Level, level_of, settings_of
from .disposals import dispose, undo_disposal
from .locks import locked
from .models import Disposal, DisposalReason, PurchaseSettings


def may_record(user, inventory_id):
    return level_of(user, settings_of(inventory_id)) >= Level.RECORD


@dataclass(frozen=True)
class _Recorder:
    settings: PurchaseSettings
    user: CustomUser

    def record(self, entry_id, quantity, piece_ids):
        fields = {
            "quantity": quantity, "reason": DisposalReason.LOST, "disposed_on": today(self.settings.inventory),
            "received_currency": self.settings.currency,
        }
        return str(dispose(self.settings, entry_id, fields, True, piece_ids, self.user).pk)

    def undo(self, reference):
        disposal = Disposal.objects.filter(pk=reference, inventory=self.settings.inventory_id).first()
        if disposal is not None:
            undo_disposal(disposal)


@contextmanager
def recording(user, inventory_id):
    with locked(inventory_id):
        yield _Recorder(settings_of(inventory_id), user)
