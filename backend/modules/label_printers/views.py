from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.models import InstanceSettings
from account_auth.permissions import IsInstanceAdmin
from inventory.label_contents import (
    label_error,
    make_labels,
    read_label_options,
    read_label_uuids,
)
from inventory.labels import MAX_LABELS, MEDIA, LabelError
from inventory.models import Inventory, InventoryEntry
from inventory.params import validate_inventory_uuid_param
from openinvento.api_errors import (
    ApiError,
    api_error,
    invalid_parameter,
    required_parameter,
)

from .brother_pt import SUPPORTED_MEDIA
from .jobs import check_ready, create_job, find_repeated, label_data, test_label
from .models import LabelPrinter, PrintJob
from .queue import worker_running
from .sending import look
from .serializers import (
    NewJobSerializer,
    PrinterSerializer,
    RepeatSerializer,
    TestSerializer,
    job_data,
    printer_data,
)

LISTED_JOBS = 50


def read(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class PrintersView(StandardOrAPIKeyAuthMixin, APIView):
    """The printers that the members of ?inventory=<uuid> may use, without their addresses."""

    api_key_scope = "read"
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        uuid = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if uuid is None:
            raise required_parameter("inventory")
        inventory = get_object_or_404(request.user.inventories.all(), pk=uuid)
        printers = LabelPrinter.objects.filter(enabled=True, assignments__inventory=inventory)
        # running is false if nothing gets printed, because the scheduler doesn't run. null: it can't be told.
        return Response({"running": worker_running(), "printers": [printer_data(printer) for printer in printers]})


class PrintJobViewSet(StandardOrAPIKeyAuthMixin, viewsets.GenericViewSet):
    """Print jobs of the inventories the user is a member of, and the user's own tests of printers.

    The client chooses the uuid of a job. The same uuid again gives the job that is there and prints nothing.
    """

    api_key_scope = READ_WRITE
    permission_classes = (IsAuthenticated,)
    lookup_value_converter = "uuid"

    def get_queryset(self):
        user = self.request.user
        own_tests = Q(inventory=None, created_by=user)
        return (
            PrintJob.objects.filter(Q(inventory__in=user.inventories.all()) | own_tests)
            .select_related("printer", "created_by")
        )

    def list(self, request):
        uuid = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if uuid is None:
            raise required_parameter("inventory")
        jobs = self.get_queryset().filter(inventory=uuid)[:LISTED_JOBS]
        return Response([job_data(job) for job in jobs])

    def retrieve(self, request, pk):
        return Response(job_data(self.get_object(), labels=True))

    def printer(self, uuid, inventory):
        """The printer, if the members of the inventory may use it."""
        printer = LabelPrinter.objects.filter(pk=uuid, enabled=True, assignments__inventory=inventory).first()
        if printer is None:
            raise invalid_parameter("printer")
        return printer

    def create(self, request):
        values = read(NewJobSerializer, request.data)
        if job := find_repeated(values["uuid"], request.user):
            return Response(job_data(job))
        inventory = request.user.inventories.filter(pk=values["inventory"]).first()
        if inventory is None:
            raise api_error(ApiError.INVENTORY_NOT_ACCESSIBLE)
        printer = self.printer(values["printer"], inventory)
        options = read_label_options(request.data, media=printer.media)
        entries = self.entries(read_label_uuids(request.data), inventory)
        if len(entries) * values["copies"] > MAX_LABELS:
            raise invalid_parameter("copies", max_items=MAX_LABELS)
        check_ready(printer)
        try:
            contents = make_labels(entries, options, InstanceSettings.get_solo().qr_codes_include_url)
        except LabelError as error:
            raise label_error(error) from error
        labels = [
            label_data(entry, label)
            for entry, label in zip(entries, contents, strict=True) for _ in range(values["copies"])
        ]
        job = create_job(printer, request.user, labels, options.layout, uuid=values["uuid"], inventory=inventory)
        return Response(job_data(job), status=201)

    @staticmethod
    def entries(uuids, inventory):
        """The entries in the order given. All of them have to be in the inventory."""
        wanted = [str(validate_inventory_uuid_param(value, field="uuids")) for value in uuids]
        found = {
            str(entry.pk): entry
            for entry in InventoryEntry.objects.filter(pk__in=set(wanted) - {"None"}, inventory=inventory)
            .select_related("inventory")
        }
        if missing := [uuid for uuid in wanted if uuid not in found]:
            raise api_error(ApiError.INACCESSIBLE_ITEMS, params={"uuids": missing})
        return [found[uuid] for uuid in wanted]

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk):
        """Only while it waits. What the printer has can't be taken back."""
        job = self.get_object()
        cancelled = PrintJob.objects.filter(pk=job.pk, state=PrintJob.State.QUEUED).update(
            state=PrintJob.State.CANCELLED, error="", error_params={}, finished_at=timezone.now(),
        )
        if not cancelled:
            raise api_error(ApiError.PRINT_JOB_NOT_WAITING)
        job.refresh_from_db()
        return Response(job_data(job))

    @action(detail=True, methods=["post"])
    def again(self, request, pk):
        """A new job with the same labels, or with some of them."""
        job = self.get_object()
        values = read(RepeatSerializer, request.data)
        if repeated := find_repeated(values["uuid"], request.user):
            return Response(job_data(repeated))
        if job.inventory_id is None:
            raise invalid_parameter("job")
        if job.state in (PrintJob.State.QUEUED, PrintJob.State.SENDING):
            raise api_error(ApiError.PRINT_JOB_RUNNING)
        positions = values.get("labels", range(len(job.labels)))
        if any(position >= len(job.labels) for position in positions) or len(set(positions)) != len(positions):
            raise invalid_parameter("labels")
        printer = self.printer(job.printer_id, job.inventory_id)
        check_ready(printer)
        labels = [job.labels[position] for position in sorted(positions)]
        # The entries may be gone or moved to an inventory that the user can't see.
        entries = {label["entry"] for label in labels}
        if InventoryEntry.objects.filter(pk__in=entries, inventory=job.inventory_id).count() != len(entries):
            raise api_error(ApiError.INACCESSIBLE_ITEMS)
        new = create_job(printer, request.user, labels, job.layout, uuid=values["uuid"], inventory=job.inventory)
        return Response(job_data(new), status=201)


class PrinterAdministrationViewSet(viewsets.GenericViewSet):
    """Setting up printers. Only for instance administrators who are signed in, not with an API key."""

    permission_classes = (IsAuthenticated, IsInstanceAdmin)
    lookup_value_converter = "uuid"
    queryset = LabelPrinter.objects.prefetch_related("inventories")
    serializer_class = PrinterSerializer

    def list(self, request):
        return Response({
            "running": worker_running(),
            "printers": self.get_serializer(self.get_queryset(), many=True).data,
            # The administrator decides for all of them, also without being a member.
            "inventories": [
                {"uuid": str(pk), "name": name} for pk, name in Inventory.objects.order_by("name").values_list("pk", "name")
            ],
            "media": [{"id": key, "width_mm": MEDIA[key].width_mm} for key in SUPPORTED_MEDIA],
        })

    def create(self, request):
        return self.save(self.get_serializer(data=request.data), 201)

    def partial_update(self, request, pk):
        return self.save(self.get_serializer(self.get_object(), data=request.data, partial=True), 200)

    def save(self, serializer, status):
        serializer.is_valid(raise_exception=True)
        printer = serializer.save()
        return Response(self.get_serializer(printer).data, status=status)

    def destroy(self, request, pk):
        self.get_object().delete()
        return Response(status=204)

    @action(detail=True, methods=["post"])
    def look(self, request, pk):
        """Connect to the printer now and ask for its state. Prints nothing."""
        printer = self.get_object()
        result = look(printer.host, printer.media)
        problem = result.pop("problem")
        LabelPrinter.objects.filter(pk=printer.pk).update(
            last_error=problem.code if problem else "", tells_state=result["tells_state"],
        )
        return Response({**result, "error": {"code": problem.code, "params": problem.params} if problem else None})

    @action(detail=True, methods=["post"])
    def test(self, request, pk):
        """Print one label, also on a printer that is switched off for everybody else."""
        printer = self.get_object()
        uuid = read(TestSerializer, request.data)["uuid"]
        if job := find_repeated(uuid, request.user):
            return Response(job_data(job))
        check_ready(printer)
        layout = printer.size.layouts[0]
        job = create_job(printer, request.user, [test_label(printer)], layout, uuid=uuid, origin=PrintJob.Origin.TEST)
        return Response(job_data(job), status=201)
