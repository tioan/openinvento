import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

# Areas and shelves are places to scan. Nobody loses a shelf, so they aren't checked.
CHECKED_TYPES = ("box", "article")


class Stocktake(models.Model):
    """One check of a place, or of a whole inventory. As long as finished_at is empty, it is running."""

    class Scope(models.TextChoices):
        PLACE = "place", "Place"
        INVENTORY = "inventory", "Whole inventory"

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="stocktakes")
    name = models.CharField(max_length=100)
    # Without it, a stocktake whose place was deleted would look like one of the whole inventory.
    scope = models.CharField(max_length=10, choices=Scope.choices)
    place = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="stocktakes",
    )
    # What the place was called at the start.
    place_name = models.CharField(max_length=255, blank=True)
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    started_at = models.DateTimeField(default=timezone.now)
    finished_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    finished_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = (models.F("finished_at").desc(nulls_first=True), "-started_at")

    def __str__(self):
        return self.name


class Line(models.Model):
    """One checked entry. What is expected is a snapshot of the start; where the entry is now, only the entry knows."""

    class How(models.TextChoices):
        SCAN = "scan", "Scanned"
        HAND = "hand", "Ticked off by hand"
        PLACE = "place", "Everything in a place"

    class Outcome(models.TextChoices):
        FOUND = "found", "Found"
        MISSING = "missing", "Missing"
        LENT_OUT = "lent_out", "Lent out"
        OUT_OF_STOCK = "out_of_stock", "Used up meanwhile"
        MOVED_AWAY = "moved_away", "Moved away meanwhile"
        DELETED = "deleted", "Deleted meanwhile"

    stocktake = models.ForeignKey(Stocktake, on_delete=models.CASCADE, related_name="lines")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="stocktake_lines",
    )
    # The entry as it was, for when it is deleted later.
    entry_uuid = models.UUIDField()
    name = models.CharField(max_length=255)
    type = models.CharField(max_length=20)
    identifier = models.CharField(max_length=30, blank=True)

    # Whether it was on the list at the start. Something that was found but isn't part of the place is unexpected.
    expected = models.BooleanField(default=True)
    # Where it was when the line was made: the ID of the parent, and the names from the outside in.
    expected_in = models.UUIDField(null=True, blank=True)
    expected_path = models.JSONField(default=list, blank=True)

    found_at = models.DateTimeField(null=True, blank=True)
    found_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    found_how = models.CharField(max_length=10, choices=How.choices, blank=True)
    # The place the person was at. Empty if they didn't name one, then it counts as found where it belongs.
    seen_in = models.UUIDField(null=True, blank=True)
    seen_in_name = models.CharField(max_length=255, blank=True)

    # Both are only set when the stocktake is finished. Until then they follow from the entry as it is now.
    # elsewhere: found, but in another place than where it belongs.
    elsewhere = models.BooleanField(default=False)
    outcome = models.CharField(max_length=20, choices=Outcome.choices, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("name", "pk")
        constraints = (
            models.UniqueConstraint(fields=("stocktake", "entry_uuid"), name="unique_stocktake_line"),
        )
        indexes = (models.Index(fields=("stocktake", "updated_at"), name="stocktake_line_updated"),)

    def __str__(self):
        return f"{self.name} ({self.stocktake})"
