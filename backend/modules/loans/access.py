"""What a member may see and change of the loans and reservations of others."""

from account_auth import roles

from .models import LoanSettings


class LoanAccess:
    """Answers for one request, and asks the database only once per inventory."""

    def __init__(self, user):
        self.user = user
        self._members = {}
        self._may = {}
        self._show_names = None

    def is_own(self, user_id):
        return user_id is not None and user_id == self.user.pk

    def can_change(self, entry, user_id):
        """Give back a loan or cancel a reservation: the member who made it, whatever their role is.

        Once that person has left the inventory, everybody who may edit it.
        """
        return self.is_own(user_id) or (self._may_do(entry, "edit") and user_id not in self._member_ids(entry))

    def visible_name(self, entry, user):
        if user is None or not (self.is_own(user.pk) or self._shows_names(entry.inventory_id)):
            return None
        return user.name or user.username

    def _may_do(self, entry, action):
        key = entry.inventory_id, action
        if key not in self._may:
            self._may[key] = roles.may(self.user, entry.inventory, action)
        return self._may[key]

    def _member_ids(self, entry):
        if entry.inventory_id not in self._members:
            self._members[entry.inventory_id] = set(entry.inventory.users.values_list("pk", flat=True))
        return self._members[entry.inventory_id]

    def _shows_names(self, inventory_id):
        if self._show_names is None:
            self._show_names = set(
                LoanSettings.objects.filter(show_names=True).values_list("inventory_id", flat=True)
            )
        return inventory_id in self._show_names
