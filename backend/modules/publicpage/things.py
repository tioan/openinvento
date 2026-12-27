"""Which entries have a public page, for the overview of what is public in an inventory."""

from inventory.jobs.date_field_sync import ENTRY_PAGES
from inventory.lifecycle import visible
from modules.member_things import MemberThing

from .models import PublicPage


def public_things(inventory_id):
    # Nobody owns such a page.
    pages = PublicPage.objects.filter(visible("entry__"), entry__inventory=inventory_id).order_by("entry__name", "entry")
    return [
        MemberThing(None, name, f"/app/{ENTRY_PAGES[entry_type]}/{uuid}")
        for uuid, name, entry_type in pages.values_list("entry", "entry__name", "entry__type")
    ]
