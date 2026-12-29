"""Reminds of areas that should be checked again, as a daily job."""

import calendar

from django.utils.text import Truncator

from account_auth.models import InstanceSettings, Notification
from account_auth.roles import members_who_may
from account_auth.services import notify_users
from inventory.days import day_of, today
from inventory.models import Inventory
from modules.module_settings import get_module_setting

from .checks import PlaceChecks
from .tree import Tree

KIND = "stocktake_due"
# The title of a notification holds 160 characters, the name of an area can be longer.
MAX_NAME = 100


def _months_later(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return day.replace(year=year, month=month + 1, day=min(day.day, calendar.monthrange(year, month + 1)[1]))


def _due_areas(inventory, months):
    """The areas that weren't checked for so long, each with the day it was due and the last check or None."""
    tree = Tree(inventory.pk)
    checks = PlaceChecks(inventory.pk, tree)
    for area in checks.children[None]:
        if area.type != "area" or not checks.has_content(area.pk) or checks.running_for(area.pk):
            continue
        last = checks.last(area.pk)
        # One that was never checked was filled at some point after it was made.
        due = _months_later(day_of(last.finished_at if last else area.created_at, inventory), months)
        if due <= today(inventory):
            yield area, due, last


def send_reminders():
    """Tell the members of each inventory who may edit once about every area that is due, and forget what no longer applies."""
    if "stocktake" not in InstanceSettings.get_solo().enabled_modules:
        return
    active = set()
    for inventory in Inventory.objects.order_by("pk"):
        months = get_module_setting("stocktake", "interval", inventory=inventory)
        members = list(members_who_may("edit", inventory).filter(is_active=True)) if months != "off" else []
        if not members:
            continue
        for area, due, last in _due_areas(inventory, int(months)):
            source_key = f"{KIND}:{area.pk}:{due.isoformat()}"
            active.add(source_key)
            checked = f"last checked on {day_of(last.finished_at, inventory).isoformat()}" if last else "not checked yet"
            notify_users(
                members,
                kind=KIND,
                title=f"Stocktake due: {Truncator(area.name).chars(MAX_NAME)}",
                message=f"{inventory.name}: {checked}",
                link=f"/app/areas/{area.pk}",
                metadata={"inventory_name": inventory.name, "inventory_uuid": str(inventory.pk), "date": due.isoformat()},
                source_key=source_key,
                inventory=inventory,
                entry=area,
            )
    Notification.objects.filter(kind=KIND).exclude(source_key__in=active).delete()
