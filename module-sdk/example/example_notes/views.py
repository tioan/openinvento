from rest_framework import mixins, viewsets
from rest_framework.permissions import IsAuthenticated

from account_auth.role_views import InventoryAccessMixin

from .models import Note
from .serializers import NoteSerializer


class NoteViewSet(InventoryAccessMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """The notes of all inventories the user is a member of, or those of one entry with ?entry=<uuid>."""

    permission_classes = (IsAuthenticated,)
    # Every member reads the notes. Editors and Admins write and delete them.
    required_action = {"GET": "read", "*": "edit"}
    serializer_class = NoteSerializer

    def get_queryset(self):
        notes = Note.objects.filter(entry__inventory__in=self.get_accessible_inventories()).select_related("entry")
        entry = self.request.query_params.get("entry")
        return notes.filter(entry__uuid=entry) if entry else notes

    def perform_create(self, serializer):
        self.require_role(serializer.validated_data["entry"])
        serializer.save(author=self.request.user)

    def perform_destroy(self, note):
        self.require_role(note.entry)
        note.delete()
