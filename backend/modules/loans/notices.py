"""Tells members what somebody else did with their loans, reservations and requests, and who has to decide on one."""

from django.utils.text import Truncator

from account_auth.roles import may, members_who_may
from account_auth.services import notify_users

from .availability import due_day
from .reminders import (
    MAX_NAME,
    OWN_LOANS,
    OWN_REQUESTS,
    REQUESTS,
    RESERVATIONS,
    with_quantity,
)

RETURNED = "loan_returned"
CANCELLED = "reservation_cancelled"
HANDED_OUT = "loan_handed_out"
_TITLES = {
    RETURNED: "Loan returned for you: {name}",
    CANCELLED: "Reservation cancelled for you: {name}",
    HANDED_OUT: "Handed out to you: {name}",
}
# A returned loan stays in the list of the member, and what was handed out is a loan of theirs now.
_LINKS = {RETURNED: OWN_LOANS, CANCELLED: RESERVATIONS, HANDED_OUT: OWN_LOANS}
_DECIDED_TITLES = {
    "accepted": "Your request was accepted: {name}",
    "partly": "Your request was accepted in part: {name}",
    "declined": "Your request was declined: {name}",
}


def tell_owners(kind, items, access):
    """Tell the owners of loans or reservations what the user of ``access`` did with them.

    One notification for all items of a kit that were changed together, and none for somebody who did it themselves,
    left the inventory or can't sign in any more. There is no source key: the items of a kit can come back one by one.
    """
    groups = {}
    for item in sorted(items, key=lambda item: (item.entry.name, item.pk)):
        owner = item.reserved_by if kind == CANCELLED else item.lent_by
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
        if kind == HANDED_OUT:
            # From a reservation, so there is a last day, and it is the same for all items of a kit.
            message += f", until {due_day(its_items[0]).isoformat()}"
        notify_users(
            [owner],
            kind=kind,
            title=_TITLES[kind].format(name=Truncator(name).chars(MAX_NAME)),
            message=f"{message} (by {by})" if by else message,
            link=_LINKS[kind],
            metadata={"inventory_name": inventory.name, "inventory_uuid": str(inventory.pk), "by": by},
            inventory=inventory,
            # A kit has several entries.
            entry=its_items[0].entry if source == "item" else None,
        )


def tell_deciders(request, access):
    """Tell everybody who decides that the user of ``access`` asks for something. Once, however many items it has.

    The webhooks of the inventory get it too. So there is no message in it, and the name only where names are shown.
    """
    inventory, items = request.inventory, list(request.items.all())
    by = access.name_for_others(inventory.pk)
    message = f"{inventory.name}: {_names(items)}, {request.starts_on.isoformat()} to {request.ends_on.isoformat()}"
    deciders = members_who_may(access.deciding_action(request), inventory).filter(is_active=True)
    notify_users(
        deciders.exclude(pk=request.requested_by_id),
        kind="reservation_requested",
        title=f"Request to borrow: {_short_name(items)}",
        message=f"{message} (by {by})" if by else message,
        link=REQUESTS,
        metadata={"inventory_name": inventory.name, "inventory_uuid": str(inventory.pk), "by": by},
        inventory=inventory,
        entry=items[0].entry if len(items) == 1 else None,
    )


def tell_requester(request, access):
    """Tell the member what was decided. Without the inventory, so none of its webhooks gets the answer."""
    member, inventory, items = request.requested_by, request.inventory, list(request.items.all())
    if access.is_own(member.pk) or not member.is_active:
        return
    accepted = [item for item in items if item.accepted]
    declined = [item for item in items if not item.accepted]
    result = "declined" if not accepted else "partly" if declined else "accepted"
    message = f"{inventory.name}: {_names(accepted or declined)}."
    if result == "partly":
        message += f" Not accepted: {_names(declined)}."
    if request.answer:
        message += f" Answer: {request.answer}"
    notify_users(
        [member],
        kind="reservation_request_decided",
        title=_DECIDED_TITLES[result].format(name=_short_name(items)),
        message=message,
        link=OWN_REQUESTS,
        metadata={"inventory_name": inventory.name, "inventory_uuid": str(inventory.pk), "result": result},
    )


def _names(items):
    """The items of a request. They have their own names, because the entries can be gone."""
    return ", ".join(f"{item.name} × {item.quantity}" if item.quantity > 1 else item.name for item in items)


def _short_name(items):
    return Truncator(items[0].name).chars(MAX_NAME) if len(items) == 1 else f"{len(items)} items"
