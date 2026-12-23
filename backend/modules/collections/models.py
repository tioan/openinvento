import os
import secrets
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Exists, F, OuterRef, Q

from account_auth.models import CustomUser
from inventory.models import InventoryEntry, validate_file_size, validate_pure_image

# Entry types a collection can hold.
COLLECTABLE_TYPES = ("article", "box")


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


class CollectionQuerySet(models.QuerySet):
    def publicly_visible(self):
        """Those whose public link works, see is_publicly_visible()."""
        members = CustomUser.inventories.through.objects.filter(
            inventory_id=models.OuterRef("inventory_id"), customuser_id=models.OuterRef("owner_id"),
        )
        return self.filter(models.Exists(members), is_public=True, public_token__isnull=False)


class Collection(models.Model):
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
    entries = models.ManyToManyField(
        "inventory.InventoryEntry", through="CollectionEntry", related_name="collections", blank=True,
    )
    # The rule: articles and boxes with one of these tags belong to the collection as well, see rules.py.
    rule_tags = models.ManyToManyField("inventory.Tag", related_name="rule_collections", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = CollectionQuerySet.as_manager()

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
        """Its own entries, added by hand or by its rule, without those below it. See CollectionEntryQuerySet.current()."""
        return self.items.current()

    def public_items(self):
        """What visitors see: the entries that aren't hidden, also those of public collections below it, each once."""
        from .tree import CollectionTree

        tree = CollectionTree([self.inventory_id], public_from=self.pk)
        return CollectionEntry.objects.filter(pk__in=tree.items(self.pk))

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
        """Without entries that were moved to another inventory or no longer have a tag of the rule they came in by."""
        return self.filter(Q(manual=True) | has_rule_tag(), entry__inventory=F("collection__inventory"))


class CollectionEntry(models.Model):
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
