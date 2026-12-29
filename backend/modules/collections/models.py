import os
import uuid
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Exists, F, OuterRef, Q

from inventory.days import today, tolerance
from inventory.models import InventoryEntry, validate_file_size, validate_pure_image
from modules.public_filters import PublicFilters
from modules.public_links import OwnedPublicLink, PublicLinkQuerySet
from modules.visitor_requests import RequestRetention, VisitorRequest

# Entry types a collection can hold.
COLLECTABLE_TYPES = ("article", "box")

# What a new owner has to allow again who didn't get the collection from the owner before.
RESET_FOR_NEW_OWNER = {
    "requests_enabled": False, "show_offers": False, "show_manufacturer": False, "group_identical": False,
}


def cover_upload_path(instance, filename):
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext not in {".jpg", ".jpeg", ".png"}:
        ext = ".jpg"
    return os.path.join("collections", f"{uuid.uuid4()}{ext}")


class EditMode(models.TextChoices):
    # Every member of the inventory edits the collection and its entries.
    SHARED = "shared", "Shared"
    # Only the owner does.
    OWNER = "owner", "Owner only"


class PeriodInfo(models.TextChoices):
    """What visitors learn about the days on which an entry is taken. Everything but NONE tells until when."""

    # Only the people who decide see it.
    NONE = "none", "Nothing"
    # A request for taken days is refused.
    CHECK = "check", "Not free when asking"
    # The form also shows the days on which no piece is free.
    CALENDAR = "calendar", "Calendar of taken days"


class StartView(models.TextChoices):
    """How the public page shows the entries at first. Visitors can switch."""

    CARDS = "cards", "Cards"
    TABLE = "table", "Table"


class Collection(OwnedPublicLink, PublicFilters):
    """A group of articles and boxes of one inventory, wherever they are stored.

    Members of the inventory see every collection. Who may change it depends on edit_mode; changing
    the mode, passing the collection on, deleting it and everything about the public view stay with
    the owner.
    """

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="collections")
    # The collection above this one, which also shows the entries of this one, see tree.py.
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
    # Names the collection in links to other public pages. Never leads to the public link, and stays the same with a
    # new one. uuid is the field above here, not the module.
    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    # Also a default in the database: a build from before this field can still create collections.
    start_view = models.CharField(
        max_length=5, choices=StartView.choices, default=StartView.CARDS, db_default=StartView.CARDS,
    )
    # Identical entries appear once on the public view, with a list of each one, see identical.py. That makes their
    # identifiers and the quantities public. Also a default in the database, as for start_view.
    group_identical = models.BooleanField(default=False, db_default=False)
    # Whether visitors of the public view also see what is for sale, see modules/public_offers.py.
    show_offers = models.BooleanField(default=False)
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
    # The rule: articles and boxes with one of these tags belong to the collection as well, see rules.py.
    rule_tags = models.ManyToManyField("inventory.Tag", related_name="rule_collections", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = PublicLinkQuerySet.as_manager()

    class Meta:
        ordering = ("name",)

    def clean(self):
        super().clean()
        if self.parent_id and self.parent.inventory_id != self.inventory_id:
            raise ValidationError({"parent": "The parent collection must belong to the same inventory."})

    def visible_items(self):
        """Its own entries, added by hand or by its rule, without those below it. See CollectionEntryQuerySet.current()."""
        return self.items.current()

    def public_items(self):
        """What visitors see: the entries that aren't hidden, also those of public collections below it, each once."""
        return CollectionEntry.objects.filter(pk__in=self.public_tree().items(self.pk))

    def public_tree(self):
        """This collection and those below it, as its visitors see them."""
        from .tree import CollectionTree

        return CollectionTree([self.inventory_id], public_from=self.pk)

    def __str__(self):
        return self.name


def has_rule_tag():
    """A condition for CollectionEntry: the entry has one of the tags of the collection's rule right now."""
    tagged = InventoryEntry.tags.through.objects.filter(
        inventoryentry=OuterRef("entry_id"), tag__rule_collections=OuterRef("collection_id"),
    )
    return Exists(tagged)


class CollectionEntryQuerySet(models.QuerySet):
    def current(self):
        """Without entries that are in another inventory or no longer have a tag of the rule they came in by.

        A move through the API deletes the rows, see moved.py. The filter is for what gets past that.
        """
        return self.filter(Q(manual=True) | has_rule_tag(), entry__inventory=F("collection__inventory"))


class OwnVisitorNote(models.Model):
    """Lets a collection say something else to its visitors about borrowing an entry or kit than its general note.

    The general one comes from the module that lends, see lending.visitor_notes(). Both defaults are also in the
    database: a build from before these fields can still add entries.
    """

    # Whether public_note replaces the general note here. An empty one then shows no note at all.
    own_note = models.BooleanField(default=False, db_default=False)
    public_note = models.TextField(blank=True, max_length=1000, db_default="")

    class Meta:
        abstract = True

    def visitor_note(self, general):
        """What visitors of the collection read, given the general note."""
        return self.public_note if self.own_note else general


class CollectionEntry(OwnVisitorNote):
    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey("inventory.InventoryEntry", on_delete=models.CASCADE, related_name="collection_items")
    added_at = models.DateTimeField(auto_now_add=True)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # Added by hand. Otherwise the entry is only there by the collection's rule, as long as that matches.
    manual = models.BooleanField(default=True)
    # Left out of the public view only; members always see the entry.
    hidden = models.BooleanField(default=False)
    # Names the entry in the public view, so visitors never learn the entry's own uuid.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    objects = CollectionEntryQuerySet.as_manager()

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


class CollectionKit(OwnVisitorNote):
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


class LoanRequest(VisitorRequest):
    """A visitor of the public view asks to borrow entries, see LoanRequestItem.

    delete_old_requests() deletes it some time after it is finished.
    """

    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="loan_requests")

    class Meta(VisitorRequest.Meta):
        abstract = False

    def is_over(self):
        """Whether the last day of all its items has passed."""
        return all(item.is_over(self.collection.inventory) for item in self.items.all())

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

    def is_over(self, inventory):
        """Whether its last day has passed, for the visitor too. ``inventory`` is the one of the collection."""
        return self.ends_on < today(inventory) - tolerance(inventory)

    def __str__(self):
        return self.entry_name
