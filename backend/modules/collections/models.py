import hashlib
import os
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone

from inventory.models import validate_file_size, validate_pure_image

# Entry types a collection can hold.
COLLECTABLE_TYPES = ("article", "box")

# The server counts its days in one time zone (UTC). For a visitor it may already be the next day or still the
# day before, so checks against today allow this much in either direction.
DAY_TOLERANCE = timedelta(days=1)


def cover_upload_path(instance, filename):
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext not in {".jpg", ".jpeg", ".png"}:
        ext = ".jpg"
    return os.path.join("collections", f"{uuid.uuid4()}{ext}")


def generate_public_token():
    return secrets.token_urlsafe(16)


class EditMode(models.TextChoices):
    # Every member of the inventory edits the collection and its entries.
    SHARED = "shared", "Shared"
    # Only the owner does.
    OWNER = "owner", "Owner only"


class RequestRetention(models.IntegerChoices):
    """How many days a finished loan request is kept."""

    WEEK = 7, "7 days"
    MONTH = 30, "30 days"
    QUARTER = 90, "90 days"


class PeriodInfo(models.TextChoices):
    """What visitors learn about the days on which an entry is taken. Everything but NONE tells until when."""

    # Only the people who decide see it.
    NONE = "none", "Nothing"
    # A request for taken days is refused.
    CHECK = "check", "Not free when asking"
    # The form also shows the days on which no piece is free.
    CALENDAR = "calendar", "Calendar of taken days"


class Collection(models.Model):
    """A group of articles and boxes of one inventory, wherever they are stored.

    Members of the inventory see every collection. Who may change it depends on edit_mode; changing
    the mode, passing the collection on, deleting it and everything about the public view stay with
    the owner.
    """

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="collections")
    # For nesting later; not used by the API yet.
    parent = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="children")
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=750, blank=True)
    cover = models.ImageField(null=True, blank=True, upload_to=cover_upload_path, validators=[
        FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png"]), validate_file_size, validate_pure_image,
    ])
    # Only counts while the user is a member of the inventory, see current_owner_id().
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="owned_collections",
    )
    edit_mode = models.CharField(max_length=10, choices=EditMode.choices, default=EditMode.SHARED)
    # What the owner chose. Whether visitors can see it also needs a current owner, see is_publicly_visible().
    is_public = models.BooleanField(default=False)
    # The secret part of the public link. Kept while the public view is off, so the same link works again later.
    public_token = models.CharField(max_length=43, unique=True, null=True, blank=True, editable=False)
    # Whether visitors of the public view can ask to borrow entries, see accepts_requests() in loan_requests.py.
    requests_enabled = models.BooleanField(default=False)
    # Every member of the inventory decides on requests, not only the owner.
    members_decide = models.BooleanField(default=False)
    period_info = models.CharField(max_length=10, choices=PeriodInfo.choices, default=PeriodInfo.NONE)
    request_retention_days = models.PositiveSmallIntegerField(
        choices=RequestRetention.choices, default=RequestRetention.MONTH,
    )
    entries = models.ManyToManyField(
        "inventory.InventoryEntry", through="CollectionEntry", related_name="collections", blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name",)

    def clean(self):
        super().clean()
        if self.parent_id and self.parent.inventory_id != self.inventory_id:
            raise ValidationError({"parent": "The parent collection must belong to the same inventory."})

    def current_owner_id(self):
        """The owner's id, or None when there is none or they are no longer a member of the inventory."""
        if self.owner_id and self.inventory.users.filter(pk=self.owner_id).exists():
            return self.owner_id
        return None

    def is_publicly_visible(self):
        """Whether the public link works: without a current owner the collection counts as private."""
        return bool(self.is_public and self.public_token and self.current_owner_id() is not None)

    def visible_items(self):
        """Its entries that are still in its inventory; an entry moved to another inventory drops out."""
        return self.items.filter(entry__inventory_id=self.inventory_id)

    def public_items(self):
        """The entries visitors see: the visible ones the owner didn't hide."""
        return self.visible_items().filter(hidden=False)

    def __str__(self):
        return self.name


class CollectionEntry(models.Model):
    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey("inventory.InventoryEntry", on_delete=models.CASCADE, related_name="collection_items")
    added_at = models.DateTimeField(auto_now_add=True)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # Left out of the public view only; members always see the entry.
    hidden = models.BooleanField(default=False)
    # Names the entry in the public view, so visitors never learn the entry's own uuid.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        ordering = ("entry__name",)
        verbose_name_plural = "Collection entries"
        constraints = (
            models.UniqueConstraint(fields=("collection", "entry"), name="unique_collection_entry"),
        )

    def clean(self):
        super().clean()
        if not self.entry_id or not self.collection_id:
            return  # The required-field errors say what's missing.
        if self.entry.type not in COLLECTABLE_TYPES:
            raise ValidationError({"entry": "Only articles and boxes can be in a collection."})
        if self.entry.inventory_id != self.collection.inventory_id:
            raise ValidationError({"entry": "The entry must belong to the collection's inventory."})

    def __str__(self):
        return f"{self.entry} in {self.collection}"


class CollectionKit(models.Model):
    """A kit in a collection. Like the entries, visitors see it by name, together with what is in it."""

    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="kit_items")
    # From modules.lending.kits(). Not a foreign key, because kits belong to another module. Rows of deleted kits are ignored.
    kit_id = models.PositiveBigIntegerField()
    added_at = models.DateTimeField(auto_now_add=True)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    hidden = models.BooleanField(default=False)
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("collection", "kit_id"), name="unique_collection_kit"),
        )

    def __str__(self):
        return f"Kit {self.kit_id} in {self.collection}"


class LoanRequest(models.Model):
    """A visitor of the public view asks to borrow entries, see LoanRequestItem.

    It holds the contact data of someone without an account, so only the people who decide on it see it, and
    delete_old_requests() deletes it some time after it is finished.
    """

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="loan_requests")
    # The visitor can't use only a part of it, so it is accepted as a whole or not at all.
    needs_everything = models.BooleanField(default=False)
    name = models.CharField(max_length=100)
    email = models.EmailField()
    # Phone number or messenger.
    contact = models.CharField(max_length=200, blank=True)
    message = models.TextField(max_length=1000, blank=True)
    # The visitor's private link. Only its hash is stored, so the link is shown once.
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    # What the form told the visitor: whether all members see the request, and how long it is kept. Changing
    # the collection's settings later must not go beyond that.
    members_told = models.BooleanField(default=False)
    retention_days = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # What the decider wrote to the visitor.
    answer = models.TextField(max_length=1000, blank=True)
    # When it was declined, or when the daily job found all its items finished. The time until its deletion counts from here.
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)

    @staticmethod
    def hash_token(token):
        # The token is long and random, so a plain hash is enough; it can't be guessed like a password.
        return hashlib.sha256(token.encode()).hexdigest()

    def is_over(self):
        """Whether the last day of all its items has passed."""
        return all(item.is_over() for item in self.items.all())

    def __str__(self):
        return f"Request to {self.collection}"


class LoanRequestItem(models.Model):
    """One entry or kit a visitor asks for, with its own period."""

    request = models.ForeignKey(LoanRequest, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # Set for a kit instead of the entry, see CollectionKit.
    kit_id = models.PositiveBigIntegerField(null=True, blank=True)
    # Of the entry or kit. Still there for the visitor when it is deleted.
    entry_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1)
    # Whole days, both included.
    starts_on = models.DateField()
    ends_on = models.DateField()
    # From modules.lending.book(), once accepted. An item of an accepted request without one was declined.
    booking_reference = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ("pk",)

    def is_over(self):
        """Whether its last day has passed, for the visitor too."""
        return self.ends_on < timezone.localdate() - DAY_TOLERANCE

    def __str__(self):
        return self.entry_name
