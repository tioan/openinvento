from rest_framework.response import Response

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import READ_EDIT

from .models import EntryTemplate
from .template_serializers import EntryTemplateSerializer, SaveAsTemplateSerializer
from .templates import template_from_entry
from .views import InventoryScopedViewSet


class EntryTemplateViewSet(StandardOrAPIKeyAuthMixin, InventoryScopedViewSet):
    """Templates for new entries. A new one gets its values from the request, or with from_entry from an entry.

    Unlike tags and categories, Editors may change and delete them, because that changes no entry.
    """
    api_key_scope = READ_WRITE
    required_action = READ_EDIT
    queryset = EntryTemplate.objects.all()
    serializer_class = EntryTemplateSerializer
    select_related_fields = ("inventory", "category")
    prefetch_related_fields = ("tags__inventory", "values__field")

    def get_queryset(self):
        queryset = super().get_queryset()
        type = self.request.query_params.get("type")
        return queryset.filter(type=type) if type else queryset

    def create(self, request, *args, **kwargs):
        if "from_entry" not in request.data:
            return super().create(request, *args, **kwargs)
        serializer = SaveAsTemplateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        template = template_from_entry(serializer.validated_data["from_entry"], serializer.validated_data["name"])
        return Response(self.get_serializer(template).data, status=201)
