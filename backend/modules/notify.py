"""Extension point `notify`: which kinds of notifications exist, and who hears about new ones.

Core and modules create notifications with notify_users() in account_auth/services.py. Each call
publishes one event here, however many people it is for. A module that passes notifications on, for
example by email, registers a handler in the ready() of its AppConfig.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from django.db import transaction

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NotificationKind:
    kind: str
    # None for the kinds of core.
    module: str | None
    # False for something that concerns the whole instance. Webhooks of an inventory never get that.
    about_inventory: bool = True


@dataclass(frozen=True)
class NotificationEvent:
    """What happened, once for everyone who is notified."""

    kind: str
    title: str
    message: str = ""
    link: str = ""
    metadata: dict = field(default_factory=dict)
    # Both are None for something that isn't about an inventory, or only about one person.
    inventory: object | None = None
    entry: object | None = None
    # The notifications created now. Those that existed before and were only updated are left out.
    created: tuple = ()
    # False if somebody already had this notification, for example because it repeats every day and a
    # new member gets it for the first time.
    is_new: bool = True


_kinds: dict[str, NotificationKind] = {}
_handlers: dict[str, Callable[[NotificationEvent], object]] = {}


def register_notification_kind(kind, module=None, *, about_inventory=True):
    """Announce a kind of notification, so people can choose where it goes.

    A module passes its name and lists "notify" in its module.json.
    """
    registered = _kinds.get(kind)
    if registered is not None and registered.module != module:
        raise ValueError(f"There already is a notification kind named {kind!r}.")
    _kinds[kind] = NotificationKind(kind, module, about_inventory)


def get_notification_kinds():
    return tuple(_kinds.values())


def register_notification_handler(name, handler):
    """Call handler(event) for every NotificationEvent. The name shows up in the log.

    The handler runs in the request or job that notifies, so it only stores what it has to do and
    never sends anything itself. It also runs while its module is disabled, and checks that itself.
    """
    registered = _handlers.get(name)
    if registered is not None and registered is not handler:
        raise ValueError(f"There already is a notification handler named {name!r}.")
    _handlers[name] = handler


def publish(event):
    """Hand an event to all handlers."""
    call_handlers(_handlers, event, logger)


def call_handlers(handlers, event, logger):
    """Call all handlers. A failing one is logged and changes nothing for the others."""
    for name, handler in tuple(handlers.items()):
        try:
            # A savepoint: what the handler stores is committed together with the notifications, but
            # an error in it doesn't take them along.
            with transaction.atomic():
                handler(event)
        except Exception:
            logger.exception("Handler failed: %s", name)
