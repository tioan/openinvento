"""How views ask for the role of the user (see roles.py).

A view with InventoryAccessMixin declares the action it needs in ``required_action``: one name for everything, or a
mapping from the action of a ViewSet or the HTTP method to a name, with ``"*"`` for all others. Without a declaration it
needs ``admin``.

The declaration alone doesn't refuse anybody, because the inventory is only known once the view has found what the
request is about. So the view calls get_inventory() or require_role(). Until it has done that, the mixin refuses every
SQL command that writes, and an answer without it becomes an error 500. So a view that forgets to ask saves nothing.
A view that declares ``read`` doesn't have to ask, so this doesn't stop it from writing.
"""

import re
from contextlib import ExitStack

from django.db import connections
from django.shortcuts import get_object_or_404

from inventory.models import Inventory

from . import roles

READ_BORROW = {"GET": "read", "*": "borrow"}
READ_EDIT = {"GET": "read", "*": "edit"}
READ_ADMIN = {"GET": "read", "*": "admin"}

# SQL commands that change no data. All others count as writing, also those nobody thought of.
_READING_SQL = {"SELECT", "VALUES", "EXPLAIN", "PRAGMA", "BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE"}
_FIRST_WORD = re.compile(r"(?:[\s(]|--[^\n]*|/\*.*?\*/)*(\w*)", re.DOTALL)
# After WITH, the command comes later. Names, texts and comments can contain the same words.
_NO_KEYWORDS = re.compile(r"""--[^\n]*|/\*.*?\*/|'[^']*'|"[^"]*"|`[^`]*`|\[[^]]*]""", re.DOTALL)
_WRITING_WORDS = re.compile(r"\b(INSERT|UPDATE|DELETE|REPLACE\s+INTO)\b", re.IGNORECASE)


class RoleNotAsked(Exception):
    """A view changes something or answers without having asked for the role it declares. Always a mistake in the code."""


def is_writing_sql(sql):
    command = _FIRST_WORD.match(sql)[1].upper()
    if command == "WITH":
        return _WRITING_WORDS.search(_NO_KEYWORDS.sub(" ", sql)) is not None
    return command not in _READING_SQL


def declared_action(view, method, viewset_action=None):
    """What a request needs on ``view``, which can be a class."""
    if method == "OPTIONS":
        # REST framework answers it with a description of the view, without calling the view.
        return "read"
    declared = getattr(view, "required_action", None)
    if isinstance(declared, dict):
        method = "GET" if method == "HEAD" else method
        declared = declared.get(viewset_action) or declared.get(method) or declared.get("*")
    return declared or "admin"


def publishing_action(data, not_public=()):
    """What changing the settings of a public page needs. Only switching things off is no publishing.

    not_public names the settings that visitors never notice.
    """
    switches_off = isinstance(data, dict) and all(
        value in (False, "none", []) for name, value in data.items() if name not in not_public
    )
    return "edit" if switches_off else "publish"


class InventoryAccessMixin:
    """Lets a view reach the inventories of the user as far as their role allows it."""

    required_action = None
    _asked = frozenset()
    _guards_writes = False
    _refused_write = None

    def dispatch(self, request, *args, **kwargs):
        with roles.collect_asked() as self._asked, ExitStack() as guards:
            for connection in connections.all():
                guards.enter_context(connection.execute_wrapper(self._guard_write))
            return super().dispatch(request, *args, **kwargs)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # Not earlier, because authentication may write, for example a new hash of an old API key.
        self._guards_writes = True

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        self._guards_writes = False
        if self._refused_write:
            # The view caught it, and would tell more than it should or even report a success.
            raise self._refused_write
        if response.status_code < 400 and not self._has_asked():
            raise self._not_asked("answered")
        return response

    def _guard_write(self, execute, sql, params, many, context):
        # After a refusal nothing more is saved, or half of a change could be.
        if self._guards_writes and (self._refused_write or not self._has_asked()) and is_writing_sql(sql):
            self._refused_write = self._refused_write or self._not_asked("wanted to write for")
            raise self._refused_write
        return execute(sql, params, many, context)

    def _has_asked(self):
        return roles.was_asked(self.needed_action(), self._asked)

    def _not_asked(self, what):
        return RoleNotAsked(
            f"{type(self).__name__} {what} {self.request.method} without asking for the role ({self.needed_action()})."
        )

    def needed_action(self):
        return declared_action(self, self.request.method, getattr(self, "action", None))

    def get_accessible_inventories(self, action="read"):
        """The inventories where the user may do this. To change something, call require_role() as well."""
        return roles.inventories_for(self.request.user, action)

    def require_role(self, found, action=None):
        """Refuse the request unless the user may do this with an inventory or something in one. Returns it.

        Without an action, it is the one the view declares.
        """
        inventory = found if isinstance(found, Inventory) else found.inventory
        roles.require(self.request.user, inventory, action or self.needed_action())
        return found

    def get_inventory(self, request, inventory_uuid, action=None):
        return self.require_role(get_object_or_404(self.get_accessible_inventories(), uuid=inventory_uuid), action)
