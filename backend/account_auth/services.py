from django.db.models import Q

from inventory.models import Inventory
from modules.notify import NotificationEvent, publish

from .models import CustomUser, InventoryRole, Notification
from .roles import add_member, members_who_may


def create_user_inventory(user):
    inventory = Inventory.objects.create(name=f"{user.username}'s Inventory")
    add_member(inventory, user, InventoryRole.ADMIN)
    return inventory


def create_notification(user, *, kind, title, message="", link="", metadata=None, source_key=""):
    """Create a notification for one user, optionally idempotently by source key.

    For something that concerns a whole inventory use notify_users(), which counts it once.
    """
    return notify_users(
        [user], kind=kind, title=title, message=message, link=link, metadata=metadata, source_key=source_key,
    )[0]


def notify_users(
    users, *, kind, title, message="", link="", metadata=None, source_key="", inventory=None, entry=None,
):
    """Create the same notification for several users and publish it once to the notify handlers.

    With a source_key, users who already have the notification get it updated instead of a second one.
    """
    users = list(users)
    metadata = metadata or {}
    defaults = {"kind": kind, "title": title, "message": message, "link": link, "metadata": metadata}
    notifications = []
    created = []
    for user in users:
        if source_key:
            notification, is_created = Notification.objects.update_or_create(
                user=user, source_key=source_key, defaults=defaults,
            )
        else:
            notification = Notification.objects.create(user=user, source_key="", **defaults)
            is_created = True
        notifications.append(notification)
        if is_created:
            created.append(notification)
    if created:
        publish(NotificationEvent(
            **defaults, inventory=inventory, entry=entry, created=tuple(created),
            is_new=len(created) == len(notifications),
        ))
    return notifications


def inventory_recipients(inventory):
    """Who is reminded of something in an inventory: members who may edit and the instance administrators."""
    editors = members_who_may("edit", inventory)
    return CustomUser.objects.filter(Q(pk__in=editors.values("pk")) | Q(is_superuser=True)).order_by("pk")
