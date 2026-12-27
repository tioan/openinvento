import os
import secrets
import uuid
from io import BytesIO

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.validators import (
    FileExtensionValidator,
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
    URLValidator,
)
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils.text import slugify
from PIL import Image, ImageOps, UnidentifiedImageError

from openinvento.api_errors import ApiError

from .barcodes import BarcodeKind
from .lifecycle import (
    ARCHIVED_STATUSES,
    AllEntries,
    EntriesWithArchived,
    EntryStatus,
    PresentEntries,
)
from .public_images import MAX_PUBLIC_IMAGE_SIZE, SMALL_IMAGE_SIZE, rgb_profile

MAX_IMAGE_PIXELS = 40_000_000
ATTACHMENT_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png"}

INVENTORY_ENTRY_TYPE_CONFIG = {
    "area": {
        "name": "Area",
        "allowed_parent_types": ["area"],
        "allowed_child_types": ["area", "shelf", "box", "article"],
        "allow_root": True, # Areas can be root entries in the inventory tree
    },
    "shelf": {
        "name": "Shelf",
        "allowed_parent_types": ["area"],
        "allowed_child_types": ["box", "article"],
        "allow_root": False,
    },
    "box": {
        "name": "Box",
        "allowed_parent_types": ["area", "shelf", "box"],
        "allowed_child_types": ["box", "article"],
        "allow_root": False,
    },
    "article": {
        "name": "Article",
        "allowed_parent_types": ["area", "shelf", "box", "article"],
        "allowed_child_types": ["article"],
        "allow_root": True,
    },
}


def allows_parent(entry_type, parent_type):
    """Whether an entry of this type may be in a parent of that type. A parent_type of None is the top level."""
    if parent_type is None:
        return INVENTORY_ENTRY_TYPE_CONFIG[entry_type]["allow_root"]
    return (parent_type in INVENTORY_ENTRY_TYPE_CONFIG[entry_type]["allowed_parent_types"]
            and entry_type in INVENTORY_ENTRY_TYPE_CONFIG[parent_type]["allowed_child_types"])


def validate_image_pixel_count(image):
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise ValidationError(f"Image must not exceed {MAX_IMAGE_PIXELS:,} pixels.")


def validate_file_size(value):
    if value.size > settings.MAX_FILE_SIZE:
        raise ValidationError(
            f"The file must not be larger than {settings.MAX_FILE_SIZE / (1024 * 1024):g} MB.", code=ApiError.FILE_TOO_LARGE.code,
        )

def validate_pure_image(image_file):
    reopened = getattr(image_file, "closed", False) or getattr(getattr(image_file, "file", None), "closed", False)
    if reopened:
        image_file.open("rb")
    image_file.seek(0)
    try:
        with Image.open(image_file) as img:
            if img.format not in ("JPEG", "PNG"):
                raise ValidationError("Invalid image format. Only JPEG and PNG are allowed.")
            validate_image_pixel_count(img)
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError("Invalid image file.")
    finally:
        image_file.seek(0)
        if reopened:
            image_file.close()

def validate_attachment_content(value):
    ext = os.path.splitext(value.name)[1].lower()
    if ext in [".jpg", ".jpeg", ".png"]:
        validate_pure_image(value)


def strip_image_metadata(image_file, max_size=None):
    """Re-encode JPEG/PNG uploads without carrying source metadata forward, only the color profile.

    With max_size, larger pictures are scaled down to that many pixels on the longest side.
    """
    image_file.seek(0)
    try:
        with Image.open(image_file) as image:
            image_format = image.format
            validate_image_pixel_count(image)
            icc_profile = rgb_profile(image)
            if max_size:
                # Loads large JPEGs at a reduced size, which is faster.
                image.draft(None, (max_size, max_size))
            image = ImageOps.exif_transpose(image)
            image.load()
            if image_format == "JPEG":
                image = image.convert("RGB")
            elif image_format == "PNG":
                has_transparency = "A" in image.getbands() or image.info.get("transparency") is not None
                image = image.convert("RGBA" if has_transparency else "RGB")
            if max_size:
                image.thumbnail((max_size, max_size))
            image.info = {}
            output = BytesIO()
            options = {"quality": 85} if image_format == "JPEG" else {}
            if icc_profile:
                options["icc_profile"] = icc_profile
            image.save(output, format=image_format, **options)
    except Image.DecompressionBombError as exc:
        raise ValidationError("Image exceeds the maximum supported dimensions.") from exc
    image_file.seek(0)
    return ContentFile(output.getvalue(), name=os.path.basename(image_file.name))


def small_version(image_file):
    """A copy of a picture for lists and cards."""
    return strip_image_metadata(image_file, SMALL_IMAGE_SIZE)


class PreparedImage(ContentFile):
    """A photo as it is stored, with its small version. Saving it cleans nothing again."""

    def __init__(self, cleaned):
        super().__init__(cleaned.read(), name=cleaned.name)
        self.small = small_version(self)


def prepare_image(image_file):
    """Clean and scale down a new photo of an entry and make its small version, unless that has been done already.

    This takes a moment, and nobody else can write during a transaction. So call it before one; saving does it otherwise.
    """
    for file in (image_file, getattr(image_file, "file", None)):
        if isinstance(file, PreparedImage):
            return file
    return PreparedImage(strip_image_metadata(image_file, MAX_PUBLIC_IMAGE_SIZE))


def delete_after_commit(*files):
    """Delete stored files once the change that made them unused is final."""
    for file in files:
        if file:
            transaction.on_commit(lambda storage=file.storage, name=file.name: storage.delete(name))


def article_image_upload_path(instance, filename):
    file_ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if file_ext not in {".jpg", ".jpeg", ".png"}:
        file_ext = ".jpg"
    new_filename = f"{uuid.uuid4()}{file_ext}"  
    return os.path.join("articles", new_filename)

def entry_photo_upload_path(instance, filename):
    """Only a random name: that of the uploaded file can tell more than its owner wants, and is stored nowhere."""
    file_ext = ".png" if filename.lower().endswith(".png") else ".jpg"
    return os.path.join("photos", f"{uuid.uuid4()}{file_ext}")

def template_image_upload_path(instance, filename):
    """Only a random name, for the same reason as with photos."""
    file_ext = ".png" if filename.lower().endswith(".png") else ".jpg"
    return os.path.join("templates", f"{uuid.uuid4()}{file_ext}")

def article_attachment_upload_path(instance, filename):
    """Only a random name and the extension: the name of the uploaded file can tell more than its owner wants."""
    return os.path.join("attachments", f"{uuid.uuid4()}{os.path.splitext(filename)[1].lower()}")

def clean_attachment_name(value):
    """A name in one line, without characters that a download can't have in its name."""
    printable = "".join(character if character.isprintable() else " " for character in str(value or ""))
    return " ".join(printable.split())

# Crockford Base32: without I, L, O and U, so 0 and 1 can't be mistaken for letters on a label.
# Uppercase only, because QR codes store that in alphanumeric mode, which takes 5.5 instead of 8 bits per character.
CODE_CHARACTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# Both are part of every QR code URL, so short enough to keep the code small.
INVENTORY_IDENTIFIER_LENGTH = 5  # About 33 million combinations.
ENTRY_IDENTIFIER_LENGTH = 7  # About 34 billion combinations per inventory.
# A category's prefix comes in front of those 7 characters, so it doesn't reduce the combinations.
CATEGORY_PREFIX_MAX_LENGTH = 4
SERIAL_NUMBER_MAX_LENGTH = 100

def generate_random_code(length=10):
    return ''.join(secrets.choice(CODE_CHARACTERS) for _ in range(length))

def is_prefix_group(group):
    """Whether a group gets its own inventory through OIDC_INVENTORY_GROUP_PREFIX."""
    prefix = settings.OIDC_INVENTORY_GROUP_PREFIX
    return bool(prefix) and len(group) > len(prefix) and group.startswith(prefix)


MAX_TRASH_DAYS = 365


class LabelCodeGrouping(models.TextChoices):
    """How label codes are printed for people to read. Scans always contain the code without separators."""
    GROUPS_OF_FOUR = "4-4", "XXXX-XXXX"
    GROUPS_OF_TWO = "2-2-2-2", "XX-XX-XX-XX"
    NONE = "none", "XXXXXXXX"


class Inventory(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, primary_key=True, editable=False)
    name = models.CharField(max_length=100)
    # Generated once and not editable; QR code URLs contain it.
    identifier = models.CharField(unique=True, max_length=30, blank=True)
    # Group at the OpenID provider this inventory is bound to (account_auth/oidc_groups.py). Of several mapped
    # groups it is the first one that somebody signed in with.
    oidc_group = models.CharField(max_length=255, unique=True, null=True, blank=True)
    # Applies to every entry currently in this inventory, also to entries moved here later.
    label_code_grouping = models.CharField(
        max_length=10, choices=LabelCodeGrouping.choices, default=LabelCodeGrouping.GROUPS_OF_FOUR
    )
    # How long deleted entries can be restored. The database default lets an older version still add inventories.
    trash_days = models.PositiveSmallIntegerField(
        default=30, db_default=30, validators=[MinValueValidator(1), MaxValueValidator(MAX_TRASH_DAYS)],
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Inventories"

    @property
    def oidc_managed(self):
        """ Whether members come from the OpenID provider only. """
        return bool(
            settings.OIDC_GROUP_SYNC
            and self.oidc_group
            and (
                self.oidc_group in settings.OIDC_GROUP_INVENTORIES
                or is_prefix_group(self.oidc_group)
                # Several groups can share an inventory, and the one that bound it may have been removed.
                or self.mapped_groups
            )
        )

    @property
    def mapped_groups(self):
        """ The groups that OIDC_GROUP_INVENTORIES maps to this inventory. """
        mapping = settings.OIDC_GROUP_INVENTORIES
        return [group for group in mapping if mapping[group] == str(self.pk)]

    @property
    def oidc_sets_roles(self):
        """ Whether the groups also decide about the roles, so that nobody can change them by hand. """
        roles = settings.OIDC_GROUP_ROLES
        return bool(roles) and self.oidc_managed and any(group in roles for group in self.mapped_groups)

    def save(self, *args, **kwargs):
        while not self.identifier:
            code = generate_random_code(INVENTORY_IDENTIFIER_LENGTH)
            if not Inventory.objects.filter(identifier=code).exists():
                self.identifier = code
        super().save(*args, **kwargs)
        from .category_defaults import ensure_default_categories
        ensure_default_categories(self)

    def __str__(self):
        return self.name


class InventoryComponent(models.Model):
    """
    Base class for inventory metadata components such as categories and category fields.
    """
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, primary_key=True, editable=False)
    identifier = models.CharField(max_length=30, blank=True)
    inventory = models.ForeignKey(Inventory, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self.identifier:
            self.identifier = generate_random_code()
        super().save(*args, **kwargs)


class InventoryEntryType(models.TextChoices):
    # Use it as InventoryEntry.type.AREA for example
    # AREA = "area"
    # AREA.label = "Area"
    AREA = "area", "Area"
    SHELF = "shelf", "Shelf"
    BOX = "box", "Box"
    ARTICLE = "article", "Article"


class InventoryEntry(models.Model):
    """A physical place or an article, stored in the inventory tree."""
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, primary_key=True, editable=False)
    identifier = models.CharField(max_length=30, blank=True)
    inventory = models.ForeignKey(Inventory, on_delete=models.CASCADE, related_name="entries")
    name = models.CharField(max_length=255)
    type = models.CharField(max_length=20, choices=InventoryEntryType.choices)
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="children")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    description = models.CharField(blank=True, null=True, max_length=750)
    quantity = models.IntegerField(default=1)
    stock_tracking = models.BooleanField(default=False)
    image = models.ImageField(null=True, blank=True, upload_to=article_image_upload_path, validators=[
        FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png"]), validate_file_size, validate_pure_image
    ])
    # Whether the stored file has no metadata and is small enough to send it to visitors as it is. Photos from before
    # this field get it from the command clean_photos.
    image_is_clean = models.BooleanField(default=False, editable=False)
    # Made when the photo is stored or cleaned, so it exists only if image_is_clean is set.
    image_small = models.ImageField(null=True, blank=True, editable=False, upload_to=article_image_upload_path)
    icon = models.CharField(max_length=40, blank=True, null=True)
    category = models.ForeignKey("ArticleCategory", on_delete=models.SET_NULL, null=True, blank=True)
    tags = models.ManyToManyField("Tag", blank=True, related_name="entries")
    # What the entry is, see lifecycle.py. The database defaults are for an older version of OpenInvento, which can still
    # add entries to a database that already has these columns.
    status = models.CharField(
        max_length=20, choices=EntryStatus.choices, default=EntryStatus.ACTIVE, db_default=EntryStatus.ACTIVE,
    )
    # When it went, which can be earlier than the day it was recorded.
    status_on = models.DateField(null=True, blank=True)
    status_note = models.CharField(max_length=500, blank=True, default="", db_default="")
    # Since when the entry is in the trash.
    trashed_at = models.DateTimeField(null=True, blank=True, editable=False, db_index=True)
    # Without a constraint, because an older version wouldn't know that it has to clear this before deleting a user.
    trashed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+",
        db_constraint=False,
    )
    # The entry that was deleted. Its contents have the same one, so they come back together.
    trash_root = models.UUIDField(null=True, blank=True, editable=False)

    # The first one is the default manager, which the relations use as well (inventory.entries, entry.children).
    objects = PresentEntries()
    with_archived = EntriesWithArchived()
    everything = AllEntries()

    class Meta:
        ordering = ("name",)
        indexes = (models.Index(fields=("inventory", "status"), name="inventory_entry_status"),)
        constraints = (
            models.UniqueConstraint(
                fields=("identifier", "inventory"),
                name="unique_inventory_entry_identifier",
            ),
        )
    
    def save(self, *args, **kwargs):
        stored = type(self).everything.filter(pk=self.pk).only("image", "image_is_clean", "image_small").first() if self.pk else None
        if self.image and (stored is None or self.image.name != stored.image.name):
            prepared = prepare_image(self.image)
            self.image, self.image_small, self.image_is_clean = prepared, prepared.small, True
        elif self.image:
            # Not the values of this instance: clean_photos may have cleaned the photo since it was loaded.
            self.image_is_clean = stored.image_is_clean
            self.image_small = stored.image_small.name
        else:
            self.image_is_clean = False
            self.image_small = None
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "image" in update_fields:
            kwargs["update_fields"] = {*update_fields, "image_is_clean", "image_small"}
        # Only a new identifier gets the prefix: changing a category's prefix or moving the entry to another
        # category keeps the identifier, because it may already be printed on labels.
        prefix = self.category.prefix if self.category_id and not self.identifier else ""
        if not self.identifier:
            # Imported here: label_codes imports this module.
            from .label_codes import is_valid_label_code
        while not self.identifier:
            code = prefix + generate_random_code(ENTRY_IDENTIFIER_LENGTH)
            # A one-character prefix gives 8 characters, the length of a label code. A bare scan looks up
            # label codes first, so a generated identifier must never be a valid one.
            if is_valid_label_code(code):
                continue
            if not InventoryEntry.everything.filter(inventory_id=self.inventory_id, identifier=code).exists():
                self.identifier = code
        # Only new entries: changing a category's icon or moving an entry to another category keeps its icon.
        if self._state.adding and not self.icon and self.category_id:
            self.icon = self.category.icon or self.icon
        self.full_clean() # Run full validation always before saving the model
        super().save(*args, **kwargs)
        saves_image = update_fields is None or "image" in update_fields
        if saves_image and stored is not None and stored.image and stored.image.name != self.image.name:
            delete_after_commit(stored.image, stored.image_small)

    def clean(self):
        """ Validate that the parent and category belong to the same inventory and that the parent-child relationship is valid."""
        super().clean()
        if self.type not in INVENTORY_ENTRY_TYPE_CONFIG:
            raise ValidationError({"type": f"Invalid entry type: {self.type}"})
        if self.parent_id:
            if self.parent.inventory_id != self.inventory_id:
                raise ValidationError({"parent": "Parent must belong to the same inventory."})
            if not allows_parent(self.type, self.parent.type):
                raise ValidationError({"parent": "This parent type is not allowed for this entry."})
            node = self.parent
            seen = set()
            while node is not None:
                if node.pk == self.pk or node.pk in seen:
                    raise ValidationError({"parent": "An entry cannot be its own ancestor."})
                seen.add(node.pk)
                node = node.parent
        elif not allows_parent(self.type, None):
            raise ValidationError({"parent": "This entry type requires a parent."})
        if self.category_id and self.category.inventory_id != self.inventory_id:
            raise ValidationError({"category": "Category must belong to the same inventory."})

    @property
    def archived(self):
        return self.status in ARCHIVED_STATUSES

    @property
    def is_present(self):
        """Neither archived nor in the trash, the same as visible() in a query."""
        return self.trashed_at is None and not self.archived

    def is_in(self, inventory_id):
        """Whether the members of this inventory have it: it wasn't moved to another one and isn't in the trash."""
        return self.inventory_id == inventory_id and self.trashed_at is None

    def validate_constraints(self, exclude=None):
        """Django compares with the default manager only, but archived and deleted entries keep their identifiers too."""
        super().validate_constraints(exclude=exclude)
        if exclude and {"identifier", "inventory"} & set(exclude):
            return
        taken = type(self).everything.filter(inventory_id=self.inventory_id, identifier=self.identifier)
        if taken.exclude(pk=self.pk).exists():
            raise ValidationError(self.unique_error_message(type(self), ("identifier", "inventory")))

    def __str__(self):
        return self.name


class Label(models.Model):
    """The fixed code printed on an entry's labels (inventory/label_codes.py).

    Created on the first print with a label code and never changed afterwards. It belongs to the entry,
    not to its inventory, so moving the entry keeps its printed labels working.
    """
    entry = models.OneToOneField(InventoryEntry, on_delete=models.CASCADE, related_name="label")
    code = models.CharField(max_length=8, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.code} ({self.entry})"


class EntryPhoto(models.Model):
    """A further photo of an entry. The first one is InventoryEntry.image."""
    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    entry = models.ForeignKey(InventoryEntry, on_delete=models.CASCADE, related_name="photos")
    # Both are cleaned and scaled down when they are stored, so visitors can get them as they are.
    image = models.ImageField(upload_to=entry_photo_upload_path, validators=[
        FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png"]), validate_file_size, validate_pure_image
    ])
    image_small = models.ImageField(editable=False, upload_to=entry_photo_upload_path)
    # Photos with the same position are sorted by age.
    position = models.PositiveIntegerField(default=0)
    # Whether pages that open without signing in may show it. Off at first, because a photo can also show a receipt
    # or a serial number.
    is_public = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("position", "created_at", "uuid")

    def __str__(self):
        return f"{self.entry} ({self.uuid})"

    def prepare(self):
        """Check a new photo and clean its image. Call it before a transaction, see prepare_image()."""
        self.full_clean(exclude=["image_small"])
        try:
            prepared = prepare_image(self.image)
        except (OSError, SyntaxError, ValueError) as error:
            raise ValidationError({"image": "Invalid image file."}) from error
        self.image, self.image_small = prepared, prepared.small

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.prepare()
        super().save(*args, **kwargs)

    @transaction.atomic
    def make_main(self):
        """Swap this photo with the image of the entry, which becomes a further photo in its place.

        The former image isn't public as a further photo, whatever it was before. The files stay as they are.
        """
        entry = InventoryEntry.with_archived.select_for_update().get(pk=self.entry_id)
        former = EntryPhoto(entry=entry, position=self.position)
        if entry.image and entry.image_is_clean and entry.image_small:
            former.image, former.image_small = entry.image.name, entry.image_small.name
            # Not save(), which would clean the photo again and make it worse.
            EntryPhoto.objects.bulk_create([former])
        elif entry.image:
            # From before photos were cleaned when they are stored.
            with entry.image.open("rb") as image_file:
                former.image = ContentFile(image_file.read(), name=os.path.basename(entry.image.name))
            former.save()
            delete_after_commit(entry.image, entry.image_small)
        # Not save() either, because the entry would take the file for a new upload.
        InventoryEntry.with_archived.filter(pk=entry.pk).update(
            image=self.image.name, image_small=self.image_small.name, image_is_clean=True,
        )
        # Deletes only the row: the entry uses the files now.
        self.image = self.image_small = ""
        self.delete()


class AttachmentKind(models.TextChoices):
    MANUAL = "manual", "Manual"
    RECEIPT = "receipt", "Receipt"
    WARRANTY = "warranty", "Warranty"
    PHOTO = "photo", "Photo"
    OTHER = "other", "Other"


class ArticleAttachment(models.Model):
    """A file or a link of an entry of any type."""
    entry = models.ForeignKey(InventoryEntry, on_delete=models.CASCADE, related_name="attachments")
    kind = models.CharField(max_length=10, choices=AttachmentKind.choices, default=AttachmentKind.OTHER)
    # An address instead of a file. It is only shown; the server never opens it.
    link = models.URLField(max_length=2000, blank=True, default="", validators=[URLValidator(schemes=["http", "https"])])
    file = models.FileField(
        blank=True,
        upload_to=article_attachment_upload_path,
        validators=[
            FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "pdf", "doc", "docx", "odt", "txt", "rtf", "xls", "xlsx", "csv", "ppt", "pptx", "zip"]), 
            validate_file_size,
            validate_attachment_content
        ],
    )
    # What members call it, not necessarily the name of the uploaded file. Empty for images unless somebody types one.
    name = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = (
            models.CheckConstraint(
                condition=models.Q(file="") ^ models.Q(link=""), name="attachment_has_a_file_or_a_link",
            ),
        )

    def __str__(self):
        return self.name or os.path.basename(self.file.name)

    def clean(self):
        super().clean()
        if self.link and not self.name:
            raise ValidationError({"name": "A link needs a name."})

    @property
    def extension(self):
        """The type of the file in lowercase and without a dot, such as "pdf"."""
        return os.path.splitext(self.file.name)[1].lower().lstrip(".")

    @property
    def is_image(self):
        return self.extension in ATTACHMENT_IMAGE_EXTENSIONS

    @property
    def download_name(self):
        """The name with the extension of the file, or without a name that of the stored file."""
        name = clean_attachment_name(self.name).replace("/", "-").replace("\\", "-")
        if not name:
            return os.path.basename(self.file.name)
        return name if name.lower().endswith(f".{self.extension}") else f"{name}.{self.extension}"

    def save(self, *args, **kwargs):
        stored_name = type(self).objects.filter(pk=self.pk).values_list("file", flat=True).first() if self.pk else None
        if self.file and self.file.name != stored_name and self.is_image:
            self.file = strip_image_metadata(self.file)
        super().save(*args, **kwargs)


@receiver(post_delete, sender=InventoryEntry)
def delete_article_image_file(sender, instance, **kwargs):
    delete_after_commit(instance.image, instance.image_small)


@receiver(post_delete, sender=EntryPhoto)
def delete_entry_photo_files(sender, instance, **kwargs):
    delete_after_commit(instance.image, instance.image_small)


@receiver(post_delete, sender=ArticleAttachment)
def delete_article_attachment_file(sender, instance, **kwargs):
    delete_after_commit(instance.file)

class ArticleCategory(InventoryComponent):
    name = models.CharField(max_length=100)
    # Put in front of the identifiers of new entries in this category. Several categories may share one,
    # since only the whole identifier has to be unique in the inventory.
    prefix = models.CharField(
        max_length=CATEGORY_PREFIX_MAX_LENGTH,
        blank=True,
        default="",
        validators=[RegexValidator(
            f"^[{CODE_CHARACTERS}]*$",
            "Use only the characters 0-9 and A-Z without I, L, O and U.",
            code="invalid_prefix",
        )],
    )
    # Given to new entries in this category that come without an icon of their own.
    # The default of the database is for the build before, which doesn't know the column.
    icon = models.CharField(max_length=40, blank=True, default="", db_default="")

    class Meta:
        verbose_name_plural = "Article Categories"


class Tag(InventoryComponent):
    name = models.CharField(max_length=100)
    color = models.CharField(max_length=7, default="#6b7280")

    class Meta:
        ordering = ("name",)
        constraints = (models.UniqueConstraint(fields=("inventory", "name"), name="unique_inventory_tag_name"),)

    def __str__(self):
        return self.name


class CategoryField(InventoryComponent):
    FIELD_TYPES = (
        ("text", "Text"),
        ("number", "Number"),
        ("boolean", "Boolean"),
        ("date", "Date"),
        ("barcode", "Barcode"),
        ("select", "Select"),
    )

    key = models.SlugField(max_length=50)
    label = models.CharField(max_length=100)
    field_type = models.CharField(max_length=20, choices=FIELD_TYPES, default="text")
    options = models.JSONField(default=list, blank=True)
    # A nullable category field represents a global field ("All categories")
    category = models.ForeignKey(
        ArticleCategory,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="fields",
    )

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=("inventory", "key", "category"),
                name="unique_category_field",
            ),
        )

    def save(self, *args, **kwargs):
        if not self.key and self.label:
            self.key = slugify(self.label)

        if self.key:
            base_key = self.key[:45]
            counter = 1
            qs = CategoryField.objects.filter(inventory=self.inventory, category=self.category)
            if self.pk:
                qs = qs.exclude(pk=self.pk)

            while qs.filter(key=self.key).exists():
                self.key = f"{base_key}-{counter}"
                counter += 1

        super().save(*args, **kwargs)

    def __str__(self):
        return self.label


class ArticleFieldValue(models.Model):
    entry = models.ForeignKey(InventoryEntry, on_delete=models.CASCADE, related_name="field_values")
    field = models.ForeignKey(CategoryField, on_delete=models.CASCADE, related_name="article_values")
    value = models.JSONField(default=None, blank=True, null=True)
    notify_on_date = models.BooleanField(default=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=("entry", "field"),
                name="unique_entry_field_value",
            ),
        )

    def __str__(self):
        return f"{self.entry}: {self.field.label}"


class Barcode(models.Model):
    """A product barcode of an entry. An entry can have several, and the same one can be on several entries.

    Barcodes belong to any entry type, not only articles, so custom entry types need no change later.
    """
    entry = models.ForeignKey(InventoryEntry, on_delete=models.CASCADE, related_name="barcodes")
    kind = models.CharField(max_length=10, choices=BarcodeKind.choices)
    value = models.CharField(max_length=80, db_index=True)

    class Meta:
        ordering = ("id",)
        constraints = (
            models.UniqueConstraint(fields=("entry", "value"), name="unique_entry_barcode"),
        )

    def __str__(self):
        return f"{self.entry}: {self.value}"


def serial_number_key(serial_number):
    """Serial numbers are compared without spaces at the ends and without regard to capitals."""
    return str(serial_number).strip().lower()


class Piece(models.Model):
    """One item of an article with its own serial number or note (inventory/pieces.py).

    The quantity of the article stays the truth, so not every item needs a piece. A piece that is gone is kept with
    the time it left, so a scan still finds it and it can come back.
    """
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, primary_key=True, editable=False)
    entry = models.ForeignKey(InventoryEntry, on_delete=models.CASCADE, related_name="pieces")
    serial_number = models.CharField(max_length=SERIAL_NUMBER_MAX_LENGTH, blank=True, default="")
    # The number as it is compared. SQLite only ignores the case of ASCII letters, so the database can't do that itself.
    serial_number_key = models.TextField(blank=True, default="", editable=False)
    note = models.CharField(max_length=200, blank=True, default="")
    gone_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "uuid")
        constraints = (
            models.UniqueConstraint(
                fields=("entry", "serial_number_key"),
                condition=~models.Q(serial_number_key=""),
                name="unique_entry_serial_number",
            ),
            models.CheckConstraint(
                condition=~models.Q(serial_number="", note=""),
                name="piece_has_serial_number_or_note",
            ),
        )

    def __str__(self):
        return f"{self.entry}: {self.serial_number or self.note}"

    def save(self, *args, **kwargs):
        self.serial_number_key = serial_number_key(self.serial_number)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "serial_number" in update_fields:
            kwargs["update_fields"] = {*update_fields, "serial_number_key"}
        super().save(*args, **kwargs)


class EntryHistory(models.Model):
    """One change of an entry, see history.py. Written once and then only touched when the account is deleted."""
    # Where it happened. The members of this inventory see it.
    inventory = models.ForeignKey(Inventory, on_delete=models.CASCADE, related_name="history")
    # Not a foreign key, because the history of a deleted entry stays.
    entry_uuid = models.UUIDField()
    # As they were then.
    entry_name = models.CharField(max_length=255)
    entry_type = models.CharField(max_length=20, choices=InventoryEntryType.choices)
    kind = models.CharField(max_length=30)
    # {field: [before, after]}
    changes = models.JSONField(default=dict)
    # None if nobody is known, or if the account is deleted.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    user_deleted = models.BooleanField(default=False)
    # Only of a deleted account, and only if the instance settings say so.
    user_name = models.CharField(max_length=150, blank=True)
    source = models.CharField(max_length=10)
    source_name = models.CharField(max_length=100, blank=True)
    # The same for all entries that one action changed together, otherwise None.
    batch = models.UUIDField(null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # The ID and not the time, because one change can write several rows.
        ordering = ("-id",)
        verbose_name_plural = "Entry history"
        indexes = (
            models.Index(fields=("entry_uuid", "-id"), name="entry_history_entry"),
            models.Index(fields=("inventory", "-id"), name="entry_history_inventory"),
            models.Index(fields=("created_at",), name="entry_history_created"),
            models.Index(fields=("batch",), name="entry_history_batch", condition=models.Q(batch__isnull=False)),
        )

    def __str__(self):
        return f"{self.entry_name}: {self.kind}"


class StockTaken(models.Model):
    """How many pieces of an article somebody just took who may take pieces but not add any (see quick_changes.py).

    So they can give back what they took by mistake, and nothing else.
    """

    user = models.ForeignKey("account_auth.CustomUser", on_delete=models.CASCADE, related_name="+")
    entry = models.ForeignKey(InventoryEntry, on_delete=models.CASCADE, related_name="+")
    quantity = models.PositiveIntegerField()
    taken_at = models.DateTimeField()

    class Meta:
        constraints = (models.UniqueConstraint(fields=("user", "entry"), name="unique_stock_taken"),)

    def __str__(self):
        return f"{self.user}: {self.quantity} x {self.entry}"


class SavedFilter(models.Model):
    """A search that somebody has stored under a name, for themselves or for all members of the inventory."""
    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    # Where it is listed. The search itself can also be over all inventories.
    inventory = models.ForeignKey(Inventory, on_delete=models.CASCADE, related_name="saved_filters")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_filters")
    name = models.CharField(max_length=100)
    # The part after the "?" in the address of the search page. Only the frontend reads it.
    query = models.CharField(max_length=4000)
    is_shared = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name", "pk")
        constraints = (models.UniqueConstraint(fields=("inventory", "owner", "name"), name="unique_saved_filter_name"),)

    def __str__(self):
        return self.name


class EntryTemplate(InventoryComponent):
    """What new entries of a type can start with (inventory/templates.py).

    It has nothing that belongs to one piece or to a place. An entry doesn't know which template it came from, so
    changing or deleting a template changes no entry.
    """
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=20, choices=InventoryEntryType.choices)
    # What the form for the new entry suggests. Empty if every entry gets another name anyway.
    entry_name = models.CharField(max_length=255, blank=True, default="")
    description = models.CharField(max_length=750, blank=True, default="")
    quantity = models.PositiveIntegerField(default=1)
    stock_tracking = models.BooleanField(default=False)
    icon = models.CharField(max_length=40, blank=True, default="")
    category = models.ForeignKey(ArticleCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    tags = models.ManyToManyField(Tag, blank=True, related_name="+")
    # Files of its own, cleaned and scaled down when they are stored, like those of an entry.
    image = models.ImageField(null=True, blank=True, upload_to=template_image_upload_path, validators=[
        FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png"]), validate_file_size, validate_pure_image
    ])
    image_small = models.ImageField(null=True, blank=True, editable=False, upload_to=template_image_upload_path)
    # Not a field as in entries, because no template is older than the cleaning.
    image_is_clean = True

    class Meta:
        ordering = ("name",)
        constraints = (models.UniqueConstraint(fields=("inventory", "name"), name="unique_entry_template_name"),)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        stored = type(self).objects.filter(pk=self.pk).only("image", "image_small").first()
        if self.image and (stored is None or self.image.name != stored.image.name):
            try:
                prepared = prepare_image(self.image)
                self.image, self.image_small = prepared, prepared.small
            except (OSError, SyntaxError, ValueError) as error:
                raise ValidationError({"image": "Invalid image file."}) from error
        elif not self.image:
            self.image_small = None
        update_fields = kwargs.get("update_fields")
        saves_image = update_fields is None or "image" in update_fields
        if update_fields is not None and saves_image:
            kwargs["update_fields"] = {*update_fields, "image_small"}
        super().save(*args, **kwargs)
        if saves_image and stored is not None and stored.image and stored.image.name != self.image.name:
            delete_after_commit(stored.image, stored.image_small)


class EntryTemplateValue(models.Model):
    """What a template presets in a field. A table and not JSON, so a deleted field also disappears from templates."""
    template = models.ForeignKey(EntryTemplate, on_delete=models.CASCADE, related_name="values")
    field = models.ForeignKey(CategoryField, on_delete=models.CASCADE, related_name="+")
    value = models.JSONField()

    class Meta:
        constraints = (models.UniqueConstraint(fields=("template", "field"), name="unique_entry_template_value"),)

    def __str__(self):
        return f"{self.template}: {self.field.label}"


@receiver(post_delete, sender=EntryTemplate)
def delete_entry_template_files(sender, instance, **kwargs):
    delete_after_commit(instance.image, instance.image_small)
