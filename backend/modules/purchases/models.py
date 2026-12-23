import os
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
    URLValidator,
)
from django.db import models
from django.db.models import F, Q

from inventory.models import (
    SERIAL_NUMBER_MAX_LENGTH,
    Piece,
    validate_file_size,
    validate_pure_image,
)

CURRENCY_PATTERN = r"^[A-Z]{3}\Z"
MONEY = {"max_digits": 10, "decimal_places": 2, "validators": [MinValueValidator(0)]}
# In percent. Null means that nobody said it, which isn't the same as 0.
TAX_RATE = {
    "null": True, "blank": True, "max_digits": 5, "decimal_places": 2,
    "validators": [MinValueValidator(0), MaxValueValidator(100)],
}
# Only commercial inventories show and accept these.
COMMERCIAL_FIELDS = (
    "invoice_number", "invoice_date", "postage_tax_rate", "postage_net", "discount_tax_rate", "discount_net",
)
COMMERCIAL_LINE_FIELDS = ("tax_rate", "net_amount")
MAX_PIECES = 1_000_000
USER_MODEL = settings.AUTH_USER_MODEL


class MemberAccess(models.TextChoices):
    """What a member may do with the purchases of an inventory. Recording includes seeing."""

    NONE = "none", "Nothing"
    SEE = "see", "See"
    RECORD = "record", "Record"


class InventoryKind(models.TextChoices):
    """Commercial purchases also have net amounts and tax rates, are cancelled instead of deleted, and every change
    is recorded (changes.py)."""

    PRIVATE = "private", "Private"
    COMMERCIAL = "commercial", "Commercial"


class PurchaseSettings(models.Model):
    """The purchases of one inventory are set up. The row decides who may see and record them (access.py)."""

    inventory = models.OneToOneField(
        "inventory.Inventory", on_delete=models.CASCADE, primary_key=True, related_name="purchase_settings",
    )
    # Whoever set it up. Null if the account was deleted; an owner who left the inventory doesn't count either.
    owner = models.ForeignKey(
        USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # At least this for every member. Members can have more through PurchaseAccess.
    all_members = models.CharField(max_length=6, choices=MemberAccess.choices, default=MemberAccess.NONE)
    # ISO 4217, for new purchases. Nothing is converted when it changes.
    currency = models.CharField(
        max_length=3, validators=[RegexValidator(CURRENCY_PATTERN, "Use a currency code of three letters.")],
    )

    # For the whole inventory. Switching back to private keeps the commercial values, but nobody sees them.
    kind = models.CharField(max_length=10, choices=InventoryKind.choices, default=InventoryKind.PRIVATE)

    class Meta:
        verbose_name_plural = "Purchase settings"

    def __str__(self):
        return f"Purchase settings: {self.inventory}"


class PurchaseAccess(models.Model):
    """A member who may see the purchases, and record them with can_record."""

    settings = models.ForeignKey(PurchaseSettings, on_delete=models.CASCADE, related_name="access")
    user = models.ForeignKey(USER_MODEL, on_delete=models.CASCADE, related_name="+")
    can_record = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "Purchase access"
        constraints = (
            models.UniqueConstraint(fields=("settings", "user"), name="unique_purchase_access"),
        )

    def __str__(self):
        return f"{self.user}: {'record' if self.can_record else 'see'}"


class Purchase(models.Model):
    """Something that was bought, with everything on the receipt."""

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    # Where it was recorded. The purchase stays there when an article moves, because other people decide elsewhere.
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="purchases")
    shop = models.CharField(max_length=200)
    # Null for old purchases whose date nobody knows.
    purchased_on = models.DateField(null=True, blank=True)
    order_number = models.CharField(max_length=100, blank=True)
    currency = models.CharField(
        max_length=3, validators=[RegexValidator(CURRENCY_PATTERN, "Use a currency code of three letters.")],
    )
    # Both for the whole purchase. costs.py splits them among the lines.
    postage = models.DecimalField(default=0, **MONEY)
    discount = models.DecimalField(default=0, **MONEY)
    note = models.TextField(blank=True, max_length=2000)
    # COMMERCIAL_FIELDS. The amounts are stored as they are on the invoice, also if they don't match each other.
    invoice_number = models.CharField(max_length=100, blank=True)
    invoice_date = models.DateField(null=True, blank=True)
    postage_tax_rate = models.DecimalField(**TAX_RATE)
    postage_net = models.DecimalField(null=True, blank=True, **MONEY)
    discount_tax_rate = models.DecimalField(**TAX_RATE)
    discount_net = models.DecimalField(null=True, blank=True, **MONEY)
    # A cancelled purchase stays, but counts nowhere: whatever reads prices has to leave it out.
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(
        USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = (F("purchased_on").desc(nulls_last=True), "-created_at", "pk")

    def __str__(self):
        return f"{self.shop} ({self.purchased_on or 'no date'})"


class PurchaseLine(models.Model):
    """One article of a purchase. Quantity and article never change, so the effect on the stock stays clear."""

    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="lines")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="purchase_lines",
    )
    # Shown once the article is deleted or in another inventory.
    entry_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_PIECES)])
    # For all pieces together, because three pieces for 10 have no exact price each. Null is unknown, 0 is free.
    amount = models.DecimalField(null=True, blank=True, **MONEY)
    # How many pieces this line put into the stock: all of them or, if it only documents the purchase, none.
    stock_added = models.PositiveIntegerField(default=0)
    # Whether the article was created together with this line.
    entry_created = models.BooleanField(default=False)
    # The last day of the warranty, for all pieces of the line.
    warranty_until = models.DateField(null=True, blank=True)
    # COMMERCIAL_LINE_FIELDS, both for the whole line. amount is what was paid, with the tax.
    tax_rate = models.DecimalField(**TAX_RATE)
    net_amount = models.DecimalField(null=True, blank=True, **MONEY)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("position", "pk")

    def __str__(self):
        return f"{self.quantity} × {self.entry_name}"

    @property
    def current_entry(self):
        """The article, or None if it is deleted or in another inventory, where other people decide who sees it."""
        if self.entry is not None and self.entry.inventory_id == self.purchase.inventory_id:
            return self.entry
        return None


class PurchaseReturn(models.Model):
    """Pieces of a line that went back to the shop. A line can have several, together at most all of its pieces."""

    line = models.ForeignKey(PurchaseLine, on_delete=models.CASCADE, related_name="returns")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_PIECES)])
    # For all returned pieces together. It can include postage.
    refund = models.DecimalField(default=0, **MONEY)
    returned_on = models.DateField(null=True, blank=True)
    # How many pieces left the stock. Fewer than quantity if they weren't counted there any more.
    stock_removed = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")

    def __str__(self):
        return f"{self.quantity} of {self.line}"


class PurchasedPiece(models.Model):
    """A recorded piece that was bought with a line. A line has at most as many as its quantity, often fewer.

    A piece can be in several purchases, for example if it was sold and bought back. The latest one counts.
    """

    line = models.ForeignKey(PurchaseLine, on_delete=models.CASCADE, related_name="pieces")
    piece = models.ForeignKey(Piece, on_delete=models.SET_NULL, null=True, blank=True, related_name="purchased")
    # What the piece was called the last time it was seen in this inventory (signals.py). Shown once the piece is
    # deleted or its article is in another inventory.
    serial_number = models.CharField(max_length=SERIAL_NUMBER_MAX_LENGTH, blank=True)
    note = models.CharField(max_length=200, blank=True)
    # Only if it differs from the one of the line.
    warranty_until = models.DateField(null=True, blank=True)
    # The return that took the piece out of the stock.
    returned = models.ForeignKey(
        PurchaseReturn, on_delete=models.SET_NULL, null=True, blank=True, related_name="pieces",
    )

    class Meta:
        ordering = ("pk",)
        constraints = (
            models.UniqueConstraint(fields=("line", "piece"), name="unique_purchased_piece"),
        )

    def __str__(self):
        return f"{self.line}: {self.serial_number or self.note}"


class ReplacementValue(models.Model):
    """What buying one piece of an article again would cost, entered by hand. Never mixed with purchase prices."""

    # Where it was entered. Like a purchase it stays there when the article moves, and counts again if that comes back.
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="+")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.CASCADE, related_name="replacement_values",
    )
    # For one piece, unlike the amount of a line.
    amount = models.DecimalField(**MONEY)
    currency = models.CharField(
        max_length=3, validators=[RegexValidator(CURRENCY_PATTERN, "Use a currency code of three letters.")],
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("inventory", "entry"), name="unique_replacement_value"),
        )

    def __str__(self):
        return f"{self.entry}: {self.amount} {self.currency}"


class DisposalReason(models.TextChoices):
    """Selling isn't one of them, that is for the sales module."""

    GIVEN_AWAY = "given_away", "Given away"
    BROKEN = "broken", "Broken"
    LOST = "lost", "Lost"
    STOLEN = "stolen", "Stolen"


class Disposal(models.Model):
    """Pieces of an article that are gone for good, with the value they had when that was recorded (disposals.py)."""

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="disposals")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="disposals",
    )
    # Shown once the article is deleted or in another inventory.
    entry_name = models.CharField(max_length=255)
    # Where it was, for the report on one area. The names are from the outside in.
    area = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    place = models.JSONField(default=list, blank=True)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_PIECES)])
    reason = models.CharField(max_length=10, choices=DisposalReason.choices)
    disposed_on = models.DateField()
    recipient = models.CharField(max_length=200, blank=True)
    # For all pieces together, for example from the insurer. It is never subtracted from the value.
    received = models.DecimalField(default=0, **MONEY)
    received_currency = models.CharField(
        max_length=3, validators=[RegexValidator(CURRENCY_PATTERN, "Use a currency code of three letters.")],
    )
    note = models.TextField(blank=True, max_length=2000)
    # How many pieces left the stock. Fewer than quantity if they weren't counted there any more.
    stock_removed = models.PositiveIntegerField(default=0)
    # What all pieces had cost, as texts by currency, and what that value has to say about itself (Note in values.py).
    amounts = models.JSONField(default=dict, blank=True)
    notes = models.JSONField(default=list, blank=True)
    # The replacement value of all pieces, with room for the highest one times the highest number of pieces.
    replacement = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    replacement_currency = models.CharField(max_length=3, blank=True)
    created_by = models.ForeignKey(
        USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-disposed_on", "-created_at", "-pk")

    def __str__(self):
        return f"{self.quantity} × {self.entry_name}: {self.reason}"

    @property
    def current_entry(self):
        """The article, or None if it is deleted or in another inventory."""
        if self.entry is not None and self.entry.inventory_id == self.inventory_id:
            return self.entry
        return None


class DisposedPiece(models.Model):
    """A recorded piece of a disposal. There can be fewer of them than its quantity."""

    disposal = models.ForeignKey(Disposal, on_delete=models.CASCADE, related_name="pieces")
    piece = models.ForeignKey(Piece, on_delete=models.SET_NULL, null=True, blank=True, related_name="disposed")
    # What the piece was called the last time it was seen in this inventory (signals.py).
    serial_number = models.CharField(max_length=SERIAL_NUMBER_MAX_LENGTH, blank=True)
    note = models.CharField(max_length=200, blank=True)
    # When the disposal marked it as gone, the same as in the piece. None if it was gone before.
    gone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("pk",)
        constraints = (
            models.UniqueConstraint(fields=("disposal", "piece"), name="unique_disposed_piece"),
        )

    def __str__(self):
        return f"{self.disposal}: {self.serial_number or self.note}"


def receipt_upload_path(instance, filename):
    """Only a UUID: the original name can say what was bought and where."""
    return f"purchase-receipts/{uuid.uuid4()}{os.path.splitext(filename)[1].lower()}"


def validate_receipt_content(value):
    if os.path.splitext(value.name)[1].lower() != ".pdf":
        validate_pure_image(value)
        return
    value.seek(0)
    start = value.read(1024)
    value.seek(0)
    if b"%PDF-" not in start:
        raise ValidationError("Invalid PDF file.")


class Receipt(models.Model):
    """An invoice, warranty card or the like: an uploaded file or a link.

    A file stays exactly as it was uploaded, because it is evidence. It is only sent through ReceiptView, which
    checks the access. The media view doesn't know it.
    """

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="receipts")
    file = models.FileField(
        # The length is that of the uploaded name, which the serializer checks before the UUID replaces it.
        blank=True, max_length=255, upload_to=receipt_upload_path,
        validators=[
            FileExtensionValidator(allowed_extensions=["pdf", "jpg", "jpeg", "png"]),
            validate_file_size,
            validate_receipt_content,
        ],
    )
    # Never opened by the server.
    link = models.CharField(blank=True, max_length=2000, validators=[URLValidator(schemes=["http", "https"])])
    created_at = models.DateTimeField(auto_now_add=True)
    # In a commercial inventory, a wrong receipt is marked instead of deleted.
    replaced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("created_at", "pk")
        constraints = (
            models.CheckConstraint(
                condition=(Q(file="") & ~Q(link="")) | (~Q(file="") & Q(link="")),
                name="purchase_receipt_file_or_link",
            ),
        )

    def __str__(self):
        return self.link or self.file.name

    @property
    def extension(self):
        """Like .pdf, or nothing for a link."""
        return os.path.splitext(self.file.name)[1] if self.file else ""


class ChangeAction(models.TextChoices):
    RECORDED = "recorded", "Recorded"
    CHANGED = "changed", "Changed"
    LINE_ADDED = "line_added", "Article added"
    LINE_REMOVED = "line_removed", "Article removed"
    RETURNED = "returned", "Returned to the shop"
    RETURN_DELETED = "return_deleted", "Return deleted"
    RECEIPT_ADDED = "receipt_added", "Receipt added"
    RECEIPT_MARKED = "receipt_marked", "Receipt marked"
    RECEIPT_DELETED = "receipt_deleted", "Receipt deleted"
    CANCELLED = "cancelled", "Cancelled"
    DELETED = "deleted", "Deleted"
    KIND = "kind", "Switched between private and commercial"


class PurchaseChange(models.Model):
    """What somebody changed in a commercial inventory. Only written by changes.py, never changed or deleted alone.

    That isn't protection against somebody who can write to the database.
    """

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="+")
    # Null for the inventory itself, and once a private inventory has deleted the purchase.
    purchase = models.ForeignKey(Purchase, on_delete=models.SET_NULL, null=True, blank=True, related_name="changes")
    # What the purchase was called before the change.
    shop = models.CharField(max_length=200, blank=True)
    purchased_on = models.DateField(null=True, blank=True)
    action = models.CharField(max_length=15, choices=ChangeAction.choices)
    user = models.ForeignKey(USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # Stays if the account is deleted.
    user_name = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    # [{"part", "id", "name", "field", "before", "after"}], all as texts. Null means that there was nothing.
    values = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")

    def __str__(self):
        return f"{self.shop}: {self.action}"
