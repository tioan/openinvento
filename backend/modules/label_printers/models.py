import uuid

from django.conf import settings
from django.db import models

from inventory.labels import DEFAULT_MEDIA, MEDIA
from inventory.models import Inventory


class LabelPrinter(models.Model):
    """A printer of the instance. Only instance administrators see its address."""

    class Driver(models.TextChoices):
        BROTHER_PT = "brother_pt", "Brother P-touch"

    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    driver = models.CharField(max_length=20, choices=Driver, default=Driver.BROTHER_PT)
    host = models.CharField(max_length=253)
    # The label size in the printer, a key of inventory.labels.MEDIA.
    media = models.CharField(max_length=40, default=DEFAULT_MEDIA)
    # The labels of a job stay on one strip and are only cut through at its end. Each full cut costs tape.
    half_cut = models.BooleanField(default=True)
    enabled = models.BooleanField(default=True)
    inventories = models.ManyToManyField(Inventory, through="LabelPrinterInventory", related_name="+")
    last_success_at = models.DateTimeField(null=True, blank=True)
    # What went wrong the last time, one of the codes in problems.py. Empty after a success.
    last_error = models.CharField(max_length=40, blank=True)
    # Whether it told its state when it was asked. If not, it prints without a look at the tape before.
    tells_state = models.BooleanField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name", "created_at")

    def __str__(self):
        return self.name

    @property
    def size(self):
        return MEDIA[self.media]


class LabelPrinterInventory(models.Model):
    """An inventory whose members may print on a printer."""

    printer = models.ForeignKey(LabelPrinter, on_delete=models.DB_CASCADE, related_name="assignments")
    inventory = models.ForeignKey(Inventory, on_delete=models.DB_CASCADE, related_name="+")

    class Meta:
        constraints = (models.UniqueConstraint(fields=("printer", "inventory"), name="unique_label_printer_inventory"),)


class PrintJob(models.Model):
    """Labels on their way to a printer. Kept for a few days, because it holds the names of entries."""

    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENDING = "sending", "Sending"
        # The printer took everything. It doesn't tell whether the labels came out.
        SENT = "sent", "Sent"
        # Nothing was printed.
        FAILED = "failed", "Failed"
        # Some labels may be missing. Never repeated without a person who looked.
        UNCLEAR = "unclear", "Unclear"
        CANCELLED = "cancelled", "Cancelled"

    class Origin(models.TextChoices):
        PERSON = "person", "Person"
        TEST = "test", "Test"

    # Chosen by the client, so a request that is sent again doesn't print again.
    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4)
    printer = models.ForeignKey(LabelPrinter, on_delete=models.DB_CASCADE, related_name="jobs")
    # None for the test of an administrator.
    inventory = models.ForeignKey(Inventory, null=True, on_delete=models.DB_CASCADE, related_name="+")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.DB_SET_NULL, related_name="+",
    )
    origin = models.CharField(max_length=10, choices=Origin, default=Origin.PERSON)
    state = models.CharField(max_length=10, choices=State, default=State.QUEUED)
    # One for each printed label: entry, value, identifier, name and label_code, see LabelContent.
    labels = models.JSONField()
    media = models.CharField(max_length=40)
    layout = models.CharField(max_length=20)
    # How many labels went to the printer completely.
    sent_count = models.PositiveIntegerField(default=0)
    # A code of problems.py and its values, like the width of the tape.
    error = models.CharField(max_length=40, blank=True)
    error_params = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    first_attempt_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    # Renewed while it is being sent. An old one belongs to a process that was stopped.
    claimed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = (
            # One job at a time, also if two processes work on the queue.
            models.UniqueConstraint(fields=("printer",), condition=models.Q(state="sending"), name="one_print_job_at_a_time"),
        )
        indexes = (models.Index(fields=("state", "created_at"), name="print_job_state"),)
