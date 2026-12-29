from django.db.models import Q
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
from account_auth.profile_images import ProfileImages
from account_auth.role_views import READ_EDIT, InventoryAccessMixin
from account_auth.roles import note_asked
from inventory.label_batches import free_labels
from inventory.label_contents import (
    code_content,
    label_error,
    make_labels,
    read_label_options,
    read_label_uuids,
)
from inventory.labels import MAX_LABELS, MEDIA, LabelError
from inventory.models import Inventory, InventoryEntry, LabelBatch
from inventory.params import validate_inventory_uuid_param
from openinvento.api_errors import (
    ApiError,
    api_error,
    invalid_parameter,
    required_parameter,
)

from .brother_pt import SUPPORTED_MEDIA
from .jobs import (
    batch_label_data,
    check_ready,
    create_job,
    find_repeated,
    label_data,
    next_after,
    still_wanted,
    test_label,
)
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


class PrintersView(InventoryAccessMixin, StandardOrAPIKeyAuthMixin, APIView):
    """The printers that the members of ?inventory=<uuid> may use, without their addresses."""

    api_key_scope = "read"
    required_action = "read"
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        uuid = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if uuid is None:
            raise required_parameter("inventory")
        inventory = self.get_inventory(request, uuid)
        printers = LabelPrinter.objects.filter(enabled=True, assignments__inventory=inventory)
        # running is false if nothing gets printed, because the scheduler doesn't run. null: it can't be told.
        return Response({"running": worker_running(), "printers": [printer_data(printer) for printer in printers]})


class PrintJobViewSet(InventoryAccessMixin, StandardOrAPIKeyAuthMixin, viewsets.GenericViewSet):
    """The user's own print jobs, all of the inventories where they are Admin, and their own tests of printers.

    The client chooses the uuid of a job. The same uuid again gives the job that is there and prints nothing.
    """

    api_key_scope = READ_WRITE
    required_action = READ_EDIT
    permission_classes = (IsAuthenticated,)
    lookup_value_converter = "uuid"

    def get_queryset(self):
        own = Q(created_by=self.request.user) & (Q(inventory__in=self.get_accessible_inventories()) | Q(inventory=None))
        everybodys = Q(inventory__in=self.get_accessible_inventories("admin"))
        return PrintJob.objects.filter(own | everybodys).select_related("printer", "created_by")

    def get_job(self):
        """The job, for changing something: a test belongs to no inventory, only to whoever printed it."""
        job = self.get_object()
        if job.inventory_id is None:
            note_asked(self.needed_action())
        else:
            self.require_role(job.inventory)
        return job

    def list(self, request):
        uuid = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if uuid is None:
            raise required_parameter("inventory")
        jobs = self.get_queryset().filter(inventory=self.get_inventory(request, uuid))[:LISTED_JOBS]
        images = ProfileImages(request)
        return Response([job_data(job, images) for job in jobs])

    def retrieve(self, request, pk):
        return Response(job_data(self.get_object(), ProfileImages(request), labels=True))

    def printer(self, uuid, inventory):
        """The printer, if the members of the inventory may use it."""
        printer = LabelPrinter.objects.filter(pk=uuid, enabled=True, assignments__inventory=inventory).first()
        if printer is None:
            raise invalid_parameter("printer")
        return printer

    def create(self, request):
        values = read(NewJobSerializer, request.data)
        inventory = self.get_accessible_inventories().filter(pk=values["inventory"]).first()
        if inventory is None:
            raise api_error(ApiError.INVENTORY_NOT_ACCESSIBLE)
        self.require_role(inventory)
        if job := find_repeated(values["uuid"], request.user):
            return Response(self.new_job_data(job, values))
        printer = self.printer(values["printer"], inventory)
        options = read_label_options(request.data, media=printer.media)
        use_urls = InstanceSettings.get_solo().qr_codes_include_url
        if "batch" in values:
            check_ready(printer)
            labels = self.batch_labels(values, inventory, options, use_urls)
        else:
            entries = self.entries(read_label_uuids(request.data), inventory)
            if len(entries) * values["copies"] > MAX_LABELS:
                raise invalid_parameter("copies", max_items=MAX_LABELS)
            check_ready(printer)
            try:
                contents = make_labels(entries, options, use_urls)
            except LabelError as error:
                raise label_error(error) from error
            labels = [
                label_data(entry, label)
                for entry, label in zip(entries, contents, strict=True) for _ in range(values["copies"])
            ]
        job = create_job(printer, request.user, labels, options.layout, uuid=values["uuid"], inventory=inventory)
        return Response(self.new_job_data(job, values), status=201)

    def new_job_data(self, job, values):
        data = job_data(job, ProfileImages(self.request))
        # Also for a repeated request, whose first answer may have got lost.
        return {**data, "next_after": next_after(job)} if "batch" in values and "batch" in job.labels[-1] else data

    @staticmethod
    def batch_labels(values, inventory, options, use_urls):
        batch = LabelBatch.objects.filter(pk=values["batch"], inventory=inventory).first()
        labels = free_labels(batch, values.get("after"), MAX_LABELS)[0] if batch else ()
        if not labels:
            raise invalid_parameter("after" if batch else "batch")
        grouping = options.grouping or inventory.label_code_grouping
        return [batch_label_data(batch, label, code_content(label.code, grouping, use_urls)) for label in labels]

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
        job = self.get_job()
        cancelled = PrintJob.objects.filter(pk=job.pk, state=PrintJob.State.QUEUED).update(
            state=PrintJob.State.CANCELLED, error="", error_params={}, finished_at=timezone.now(),
        )
        if not cancelled:
            raise api_error(ApiError.PRINT_JOB_NOT_WAITING)
        job.refresh_from_db()
        return Response(job_data(job, ProfileImages(request)))

    @action(detail=True, methods=["post"])
    def again(self, request, pk):
        """A new job with the same labels, or with some of them."""
        job = self.get_job()
        values = read(RepeatSerializer, request.data)
        if repeated := find_repeated(values["uuid"], request.user):
            return Response(job_data(repeated, ProfileImages(request)))
        if job.inventory_id is None:
            raise invalid_parameter("job")
        if job.state in (PrintJob.State.QUEUED, PrintJob.State.SENDING):
            raise api_error(ApiError.PRINT_JOB_RUNNING)
        positions = values.get("labels", range(len(job.labels)))
        if any(position >= len(job.labels) for position in positions) or len(set(positions)) != len(positions):
            raise invalid_parameter("labels")
        printer = self.printer(job.printer_id, job.inventory_id)
        check_ready(printer)
        labels = still_wanted([job.labels[position] for position in sorted(positions)], job.inventory_id)
        new = create_job(printer, request.user, labels, job.layout, uuid=values["uuid"], inventory=job.inventory)
        return Response(job_data(new, ProfileImages(request)), status=201)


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
            return Response(job_data(job, ProfileImages(request)))
        check_ready(printer)
        layout = printer.size.layouts[0]
        job = create_job(printer, request.user, [test_label(printer)], layout, uuid=uuid, origin=PrintJob.Origin.TEST)
        return Response(job_data(job, ProfileImages(request)), status=201)
