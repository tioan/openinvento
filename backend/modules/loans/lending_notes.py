"""The notes about borrowing an entry or a kit: one for visitors of public pages, one for the members only.

Every member reads both. Changing them needs the role to edit. A new text for visitors is shown to people without an
account wherever a public page lists the entry, so it also needs the role to publish; taking it away doesn't.
"""

from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import InventoryAccessMixin
from account_auth.roles import may
from inventory.models import InventoryEntry

from .availability import locked_entries
from .models import LENDABLE_TYPES, LendingNote
from .serializers import LendingNoteSerializer


def publishes(before, text):
    """Whether saving this note for visitors shows them something they didn't see before."""
    return bool(text) and text != before


def notes_of(entry, user):
    """The notes of an entry as its members get them, with what the user may change."""
    note = LendingNote.objects.current().filter(entry=entry).first() or LendingNote()
    return {
        "public_note": note.public_note,
        "internal_note": note.internal_note,
        "can_edit": may(user, entry.inventory, "edit"),
        "can_publish": may(user, entry.inventory, "publish"),
    }


def save_notes(entry, changes):
    """Set the notes that ``changes`` names. An entry without any text has no row."""
    note = LendingNote.objects.current().filter(entry=entry).first() or LendingNote(entry=entry)
    # Also replaces what the members of another inventory wrote before the entry was moved here.
    note.inventory = entry.inventory
    for field, text in changes.items():
        setattr(note, field, text)
    LendingNote.objects.filter(entry=entry).delete()
    if note.public_note or note.internal_note:
        note.save(force_insert=True)


class EntryLendingNoteView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """Change the notes of one entry: {"public_note": "...", "internal_note": "..."}. EntryLoansView shows them."""

    api_key_scope = READ_WRITE
    required_action = "edit"
    permission_classes = (IsAuthenticated,)

    def put(self, request, entry_uuid):
        entry = self.require_role(get_object_or_404(
            InventoryEntry.objects.select_related("inventory"),
            pk=entry_uuid, inventory__in=self.get_accessible_inventories(), type__in=LENDABLE_TYPES,
        ))
        serializer = LendingNoteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        # Two members who save at the same moment write one after the other.
        with locked_entries([entry.pk]):
            before = notes_of(entry, request.user)["public_note"]
            if publishes(before, changes.get("public_note", before)):
                self.require_role(entry, "publish")
            save_notes(entry, changes)
        return Response(notes_of(entry, request.user))


class InventoryLendingNotesView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """The notes of all entries of one inventory that have any, for the pages that lend several entries at once."""

    api_key_scope = READ_WRITE
    required_action = "read"
    permission_classes = (IsAuthenticated,)

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        notes = LendingNote.objects.current().filter(inventory=inventory).order_by("entry_id")
        return Response([
            {"entry": str(note.entry_id), "public_note": note.public_note, "internal_note": note.internal_note}
            for note in notes
        ])
