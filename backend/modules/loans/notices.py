"""Tells members that somebody else gave back their loan or cancelled their reservation."""

from django.utils.text import Truncator

from account_auth.roles import may
from account_auth.services import notify_users

from .reminders import MAX_NAME, with_quantity

RETURNED = "loan_returned"
CANCELLED = "reservation_cancelled"
_TITLES = {RETURNED: "Loan returned for you: {name}", CANCELLED: "Reservation cancelled for you: {name}"}


def tell_owners(kind, items, access):
    """Tell the owners of loans or reservations what the user of ``access`` did with them.

    One notification for all items of a kit that were changed together, and none for somebody who did it themselves,
    left the inventory or can't sign in any more. There is no source key: the items of a kit can come back one by one.
    """
    groups = {}
    for item in sorted(items, key=lambda item: (item.entry.name, item.pk)):
        owner = item.lent_by if kind == RETURNED else item.reserved_by
        if owner is None or access.is_own(owner.pk):
            continue
        source = ("kit", item.kit_loan_id) if item.kit_loan_id else ("item", item.pk)
        groups.setdefault((owner, item.entry.inventory, source), []).append(item)
    for (owner, inventory, (source, _)), its_items in groups.items():
        if not owner.is_active or not may(owner, inventory, "read"):
            continue
        name = its_items[0].kit_loan.name if source == "kit" else its_items[0].entry.name
        by = access.name_for_others(inventory.pk)
        message = f"{inventory.name}: {', '.join(with_quantity(item) for item in its_items)}"
        notify_users(
            [owner],
            kind=kind,
            title=_TITLES[kind].format(name=Truncator(name).chars(MAX_NAME)),
            message=f"{message} (by {by})" if by else message,
            link="/app/loans",
            metadata={"inventory_name": inventory.name, "inventory_uuid": str(inventory.pk), "by": by},
            inventory=inventory,
            # A kit has several entries.
            entry=its_items[0].entry if source == "item" else None,
        )
