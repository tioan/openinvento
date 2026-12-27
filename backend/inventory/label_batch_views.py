from collections.abc import Mapping

from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.models import InstanceSettings
from account_auth.role_views import READ_EDIT
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .entry_events import entry_changes_by
from .history import person_name
from .label_batches import (
    MAX_BATCH,
    assign_label,
    create_batch,
    find_label,
    free_labels,
    unassign_label,
)
from .label_contents import code_content, label_error, read_label_options
from .labels import MAX_LABELS, LabelError
from .models import InventoryEntry, LabelBatch
from .params import validate_inventory_uuid_param
from .serializers import InventoryField
from .sheets import read_sheet_options, sheet_pdf
from .views import (
    CodeLookupView,
    InventoryScopedAPIView,
    label_images_response,
)


class LabelBatchSerializer(serializers.ModelSerializer):
    inventory = InventoryField()
    count = serializers.IntegerField(min_value=1, max_value=MAX_BATCH)
    created_by = serializers.SerializerMethodField()
    # How many of the codes belong to an entry and how many are free. Codes of deleted entries are neither.
    assigned = serializers.IntegerField(read_only=True)
    unassigned = serializers.IntegerField(read_only=True)

    class Meta:
        model = LabelBatch
        fields = ("uuid", "inventory", "created_at", "created_by", "count", "assigned", "unassigned", "note")
        read_only_fields = ("uuid", "created_at")

    def get_created_by(self, batch):
        return person_name(batch.created_by) if batch.created_by else None


class AssignLabelSerializer(serializers.Serializer):
    entry = serializers.UUIDField()


class UnassignLabelSerializer(serializers.Serializer):
    entry = serializers.UUIDField(required=False)


class LabelBatchAPIView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    def get_batches(self):
        return LabelBatch.objects.filter(inventory__in=self.get_accessible_inventories()).select_related(
            "inventory", "created_by",
        )

    def get_batch(self, batch_uuid):
        return self.require_role(get_object_or_404(self.get_batches(), pk=batch_uuid))


class LabelBatchesView(LabelBatchAPIView):
    """Label codes that are printed in advance: the batches of all inventories or of one (?inventory=), and new ones.

    A new batch: {"inventory", "count", "note"}. The answer is the batch. Printing it is a request of its own, so the
    codes are still there if that fails.
    """
    api_key_scope = READ_WRITE
    required_action = READ_EDIT

    def get(self, request):
        batches = self.with_counts()
        inventory = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if inventory:
            batches = batches.filter(inventory=inventory)
        return Response(LabelBatchSerializer(batches, many=True).data)

    def post(self, request):
        serializer = LabelBatchSerializer(data=request.data, context={"request": request, "view": self})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        batch = create_batch(self.require_role(data["inventory"]), data["count"], request.user, data.get("note", ""))
        return Response(LabelBatchSerializer(self.with_counts().get(pk=batch.pk)).data, status=201)

    def with_counts(self):
        return self.get_batches().annotate(
            assigned=Count("labels", filter=Q(labels__entry__isnull=False)),
            unassigned=Count("labels", filter=Q(labels__entry__isnull=True)),
        ).order_by(*LabelBatch._meta.ordering)  # Django leaves it out when it groups rows.


class LabelBatchView(LabelBatchAPIView):
    """Void a batch: its free codes stop working. Those that belong to entries stay, but can't be detached any more."""
    api_key_scope = "write"
    required_action = "edit"

    def delete(self, request, batch_uuid):
        self.get_batch(batch_uuid).delete()
        return Response(status=204)


class LabelBatchSheetView(LabelBatchAPIView):
    """The free codes of a batch for printing, as often as somebody asks.

    {"paper": "sheet", "sheet"} gives a PDF with all of them. {"paper": "tape", "media", "layout"} gives images as
    LabelPrinterView does, at most MAX_LABELS. If there are more, the header X-Next-After has the "after" for the next
    request. "grouping" says how the codes are written, otherwise the inventory does.
    """
    api_key_scope = "write"
    required_action = "edit"

    def post(self, request, batch_uuid):
        batch = self.get_batch(batch_uuid)
        if not isinstance(request.data, Mapping):
            raise api_error(ApiError.VALIDATION_ERROR)
        paper = request.data.get("paper")
        if paper not in ("sheet", "tape"):
            raise invalid_parameter("paper", allowed=["sheet", "tape"])
        options = read_label_options({**request.data, "contents": False} if paper == "tape" else {
            "grouping": request.data.get("grouping"),
        })
        after = serializers.IntegerField(min_value=0, allow_null=True).run_validation(request.data.get("after"))
        sheet = read_sheet_options(request.data.get("sheet")) if paper == "sheet" else None
        labels, next_after = free_labels(batch, after, MAX_LABELS if paper == "tape" else None)
        if not labels:
            raise invalid_parameter("after")
        grouping = options.grouping or batch.inventory.label_code_grouping
        use_urls = InstanceSettings.get_solo().qr_codes_include_url
        contents = [code_content(label.code, grouping, use_urls) for label in labels]
        try:
            if sheet is None:
                response = label_images_response(contents, options)
            else:
                response = FileResponse(sheet_pdf(contents, sheet), content_type="application/pdf")
                response["Content-Disposition"] = 'attachment; filename="openinvento-labels.pdf"'
        except LabelError as error:
            raise label_error(error) from error
        if next_after is not None:
            response["X-Next-After"] = str(next_after)
        return response


class AssignLabelView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Give an entry a free code: {"entry": <uuid>}. The answer is a match as CodeLookupView gives it.

    The same once more changes nothing, because the first answer may have got lost.
    """
    api_key_scope = "write"
    required_action = "edit"

    def post(self, request, code):
        serializer = AssignLabelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        inventories = self.get_accessible_inventories()
        entries = InventoryEntry.objects.filter(inventory__in=inventories).select_related("inventory")
        with entry_changes_by(request.user), transaction.atomic():
            # Before the entry, so that a code of others is unknown whatever else is in the request.
            label = find_label(code, inventories)
            entry = entries.filter(pk=serializer.validated_data["entry"]).first()
            if entry is None:
                raise invalid_parameter("entry")
            self.require_role(entry)
            if label.entry_id != entry.pk:
                assign_label(label, entry)
        return Response(CodeLookupView.serialize_match(entry, "label_code"))


class UnassignLabelView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Take a code from a batch off its entry. It can be assigned again then.

    With {"entry": <uuid>} only off this one: somebody can have put the label on something else in the meantime.
    """
    api_key_scope = "write"
    required_action = "edit"

    def post(self, request, code):
        serializer = UnassignLabelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        expected = serializer.validated_data.get("entry")
        with entry_changes_by(request.user), transaction.atomic():
            label = self.require_role(find_label(code, self.get_accessible_inventories()))
            if expected and label.entry_id not in (None, expected):
                raise api_error(ApiError.LABEL_ALREADY_USED)
            unassign_label(label)
        return Response(status=204)
