"""What a member may see and change of the loans and reservations of others."""

from django.db.models import Q

from account_auth import roles
from modules.member_things import MemberThing

from .models import LendingLock, Loan, LoanSettings


class LoanAccess:
    """Answers for one request, and asks the database only once per inventory."""

    def __init__(self, user):
        self.user = user
        self._members = {}
        self._may = {}
        self._settings = {}
        self._locked = {}

    def is_lendable(self, entry):
        """Whether it can still be lent out, see locks.py. For answers only: whatever books it checks behind the lock."""
        if entry.inventory_id not in self._locked:
            locks = LendingLock.objects.filter(entry__inventory=entry.inventory_id)
            self._locked[entry.inventory_id] = set(locks.values_list("entry_id", flat=True))
        return entry.pk not in self._locked[entry.inventory_id]

    def is_own(self, user_id):
        return user_id is not None and user_id == self.user.pk

    def can_change(self, entry, user_id):
        """Give back a loan or cancel a reservation: the member who made it, whatever their role is.

        Also everybody who may edit the inventory, unless it leaves that to the person. Once they have left, it can't.
        """
        if self.is_own(user_id):
            return True
        return self._may_do(entry, "edit") and (
            not self._settings_of(entry.inventory_id).only_own_returns or self._has_left(entry, user_id)
        )

    def can_lend(self, reservation):
        """Turn a reservation into a loan: only the member who made it, until they have left.

        One from an accepted request is different. Being accepted is the permission, so the member needs no right to
        lend, unless the inventory leaves it to those who may edit. And they can hand it out to the member.
        """
        entry, user_id, was_requested = reservation.entry, reservation.reserved_by_id, reservation.request_item_id is not None
        if self.is_own(user_id):
            return self._may_do(entry, "borrow") or (
                was_requested and self._may_do(entry, "read")
                and not self._settings_of(entry.inventory_id).only_editors_hand_out
            )
        return self._may_do(entry, "edit") and (was_requested or self._has_left(entry, user_id))

    def borrower(self, reservation):
        """Whose loan a reservation becomes when the user lends it, see can_lend()."""
        if self._has_left(reservation.entry, reservation.reserved_by_id):
            return self.user
        return reservation.reserved_by

    def hands_out(self, reservation):
        """Whether lending it makes it the loan of somebody else."""
        return (
            not self.is_own(reservation.reserved_by_id) and self.can_lend(reservation)
            and not self._has_left(reservation.entry, reservation.reserved_by_id)
        )

    def reserved_by_name(self, reservation):
        """Whoever can hand something out has to know to whom, also where names are hidden."""
        user = reservation.reserved_by
        if user is not None and reservation.request_item_id is not None and self.can_lend(reservation):
            return user.name or user.username
        return self.visible_name(reservation.entry, user)

    def members_can_ask(self, inventory):
        return self._settings_of(inventory.pk).members_can_ask

    def can_decide(self, request):
        """Accept or decline a request of a member."""
        return self._may_do(request, self.deciding_action(request))

    def deciding_action(self, request):
        return "admin" if self._settings_of(request.inventory_id).only_admins_decide else "edit"

    def visible_name(self, entry, user):
        if user is None or not (self.is_own(user.pk) or self._settings_of(entry.inventory_id).show_names):
            return None
        return user.name or user.username

    def name_for_others(self, inventory_id):
        """The name of the user, if other members see who does something with loans. Otherwise None."""
        shown = self._settings_of(inventory_id).show_names
        return (self.user.name or self.user.username) if shown else None

    def _may_do(self, entry, action):
        key = entry.inventory_id, action
        if key not in self._may:
            self._may[key] = roles.may(self.user, entry.inventory, action)
        return self._may[key]

    def _has_left(self, entry, user_id):
        return user_id not in self._member_ids(entry)

    def _member_ids(self, entry):
        if entry.inventory_id not in self._members:
            self._members[entry.inventory_id] = set(entry.inventory.users.values_list("pk", flat=True))
        return self._members[entry.inventory_id]

    def _settings_of(self, inventory_id):
        if inventory_id not in self._settings:
            found = LoanSettings.objects.filter(inventory=inventory_id).first()
            self._settings[inventory_id] = found or LoanSettings(inventory_id=inventory_id)
        return self._settings[inventory_id]


def decided_inventories(user):
    """The inventories in which the user decides on requests of members, like LoanAccess.can_decide()."""
    strict = LoanSettings.objects.filter(only_admins_decide=True).values("inventory")
    admins = roles.memberships_for("admin").values("pk")
    return roles.memberships_for("edit").filter(
        Q(pk__in=admins) | ~Q(inventory__in=strict), customuser=user,
    ).values("inventory")


def open_loans(inventory_id):
    """What members have at the moment, see modules/member_things.py. Nothing where names are hidden."""
    if not LoanSettings.objects.filter(inventory=inventory_id, show_names=True).exists():
        return []
    loans = Loan.objects.filter(entry__inventory=inventory_id, returned_at__isnull=True, lent_by__isnull=False)
    return [MemberThing(user_id) for user_id in loans.values_list("lent_by", flat=True)]
