import re

from rest_framework import serializers

from inventory.models import Inventory
from openinvento.api_errors import ApiError, api_error, invalid_parameter
from openinvento.changed_fields import ChangedFieldsMixin

from .addresses import is_allowed
from .brother_pt import SUPPORTED_MEDIA
from .jobs import MAX_COPIES
from .models import LabelPrinter

# A name in the network. Everything else, like a port or a path, has no place here.
_HOST_NAME = re.compile(r"(?!-)[A-Za-z0-9_-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9_-]{1,63}(?<!-))*\.?")


def printer_data(printer):
    """What members see. Never the address."""
    return {
        "uuid": str(printer.pk), "name": printer.name, "media": printer.media, "width_mm": printer.size.width_mm,
        "last_error": printer.last_error,
    }


class PrinterSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    """For the administration."""

    media = serializers.ChoiceField(choices=SUPPORTED_MEDIA)
    inventories = serializers.PrimaryKeyRelatedField(queryset=Inventory.objects.all(), many=True)

    class Meta:
        model = LabelPrinter
        fields = (
            "uuid", "name", "driver", "host", "media", "half_cut", "enabled", "inventories", "last_success_at",
            "last_error", "tells_state",
        )
        read_only_fields = ("last_success_at", "last_error", "tells_state")

    def validate_host(self, value):
        value = value.strip()
        # An IP address is checked now, so the administrator learns it here. A name is checked when connecting.
        literal = ":" in value or re.fullmatch(r"[0-9.]+", value)
        if (literal and not is_allowed(value)) or (not literal and not _HOST_NAME.fullmatch(value)):
            raise api_error(ApiError.PRINTER_ADDRESS_REFUSED)
        return value

    def update(self, printer, validated_data):
        if any(field in validated_data and validated_data[field] != getattr(printer, field) for field in ("host", "media")):
            # What was known is about another printer or another tape.
            validated_data |= {"last_error": "", "tells_state": None}
        return super().update(printer, validated_data)


class NewJobSerializer(serializers.Serializer):
    """Who and where. The options of the labels are read by read_label_options()."""

    uuid = serializers.UUIDField()
    printer = serializers.UUIDField()
    inventory = serializers.UUIDField()
    copies = serializers.IntegerField(min_value=1, max_value=MAX_COPIES, default=1)
    # Instead of entries: the free codes of a batch, from ``after`` on (inventory/label_batches.py).
    batch = serializers.UUIDField(required=False)
    after = serializers.IntegerField(min_value=0, required=False)

    def validate(self, attrs):
        if "batch" in attrs and attrs["copies"] != 1:
            # Two labels with the same code would end up on two things.
            raise invalid_parameter("copies", max_items=1)
        return attrs


class RepeatSerializer(serializers.Serializer):
    uuid = serializers.UUIDField()
    # The positions of the labels in the job. Without them, all.
    labels = serializers.ListField(child=serializers.IntegerField(min_value=0), required=False, allow_empty=False)


class TestSerializer(serializers.Serializer):
    uuid = serializers.UUIDField()


def job_data(job, images, *, labels=False):
    user = job.created_by
    data = {
        "uuid": str(job.pk),
        "inventory": job.inventory_id and str(job.inventory_id),
        "printer": {"uuid": str(job.printer_id), "name": job.printer.name},
        "origin": job.origin,
        "state": job.state,
        "error": {"code": job.error, "params": job.error_params} if job.error else None,
        "count": len(job.labels),
        "sent_count": job.sent_count,
        "created_at": job.created_at,
        "created_by": user and {
            "uuid": str(user.uuid), "name": user.name or user.username, "image": images.address(user.pk),
        },
        "first": job.labels[0]["name"] or job.labels[0]["identifier"],
    }
    if labels:
        data["labels"] = [{key: label[key] for key in ("entry", "identifier", "name")} for label in job.labels]
    return data


