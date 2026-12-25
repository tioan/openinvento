"""Entries that move to another inventory together with others lose their public page.

The members of the new inventory never chose to show it, and with many entries at once nobody would notice.
"""

from inventory.entry_events import MOVED

from .models import PublicPage


def on_entry_event(event):
    """A single entry keeps its page when somebody moves it on its own page, where the public page is in sight."""


def on_entry_events(events):
    moved = [event.entry.pk for event in events if event.kind == MOVED and event.moved_from is not None]
    if moved:
        PublicPage.objects.filter(entry__in=moved).delete()
