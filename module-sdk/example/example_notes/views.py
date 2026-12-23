from rest_framework import mixins, viewsets
from rest_framework.permissions import IsAuthenticated

from .models import Note
from .serializers import NoteSerializer


class NoteViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """The notes of all inventories the user is a member of, or those of one entry with ?entry=<uuid>."""

    permission_classes = (IsAuthenticated,)
    serializer_class = NoteSerializer

    def get_queryset(self):
        notes = Note.objects.filter(entry__inventory__users=self.request.user).select_related("entry")
        entry = self.request.query_params.get("entry")
        return notes.filter(entry__uuid=entry) if entry else notes

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)
