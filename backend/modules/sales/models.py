from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F
from django.utils import timezone

CURRENCY_PATTERN = r"^[A-Z]{3}\Z"
PRICE = {"max_digits": 10, "decimal_places": 2, "validators": [MinValueValidator(0)]}


class SalesSettings(models.Model):
    """The sales settings of one inventory. An inventory without a row has no currency yet."""

    inventory = models.OneToOneField(
        "inventory.Inventory", on_delete=models.CASCADE, primary_key=True, related_name="sales_settings",
    )
    # ISO 4217, of all prices in the inventory. Nothing is converted when it changes.
    currency = models.CharField(
        max_length=3, blank=True, validators=[RegexValidator(CURRENCY_PATTERN, "Use a currency code of three letters.")],
    )

    class Meta:
        verbose_name_plural = "Sales settings"

    def __str__(self):
        return f"Sales settings: {self.inventory}"


class StockMode(models.TextChoices):
    """What stock_number of an offer means."""

    # So many pieces stay, everything above is for sale.
    KEEP = "keep", "Keep"
    # So many pieces are for sale, whatever is added to the stock later.
    FIXED = "fixed", "Fixed number"


class OfferQuerySet(models.QuerySet):
    def current(self):
        """Without the offers of articles that were moved to another inventory."""
        return self.filter(entry__inventory_id=F("inventory_id"))


class Offer(models.Model):
    """An article that is for sale."""

    entry = models.OneToOneField(
        "inventory.InventoryEntry", on_delete=models.CASCADE, primary_key=True, related_name="offer",
    )
    # Where it was offered. In another inventory other people decide, so the offer doesn't count there.
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="offers")
    # Per piece. 0 means to give away, null that buyers make an offer.
    price = models.DecimalField(null=True, blank=True, **PRICE)
    negotiable = models.BooleanField(default=False)
    # For buyers: condition, what comes with it.
    note = models.TextField(blank=True, max_length=1000)
    stock_mode = models.CharField(max_length=5, choices=StockMode.choices, default=StockMode.KEEP)
    stock_number = models.PositiveIntegerField(default=0)
    # Set when a sale took the last piece. Restocking alone doesn't offer the article again.
    ended_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = OfferQuerySet.as_manager()

    class Meta:
        ordering = ("entry__name", "pk")

    def clean(self):
        super().clean()
        if self.entry_id and self.entry.type != "article":
            raise ValidationError({"entry": "Only articles can be for sale."})

    def pieces_for_sale(self):
        if self.ended_at:
            return 0
        if self.stock_mode == StockMode.FIXED:
            return max(min(self.stock_number, self.entry.quantity), 0)
        return max(self.entry.quantity - self.stock_number, 0)

    def held_pieces(self):
        return sum(hold.quantity for hold in self.holds.all())

    def __str__(self):
        return f"{self.entry} for sale"


class Hold(models.Model):
    """Pieces that are kept for a buyer until they are sold or released. Afterwards the row is gone, with its note."""

    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, related_name="holds")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    # For the members, for example for whom.
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")

    def __str__(self):
        return f"{self.quantity} held: {self.offer}"


class Sale(models.Model):
    """Pieces of an article that were sold. It stays when the article is deleted, and doesn't name the buyer."""

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="sales")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="sales",
    )
    # The name at that time.
    entry_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    # Per piece, in the currency at that time. Without a currency it was given away.
    price = models.DecimalField(**PRICE)
    currency = models.CharField(max_length=3, blank=True)
    sold_at = models.DateTimeField(default=timezone.now)
    sold_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # What undoing it has to give back to the offer besides the pieces.
    reduced_fixed_number = models.BooleanField(default=False)
    ended_offer = models.BooleanField(default=False)

    class Meta:
        ordering = ("-sold_at", "-pk")

    def can_restore(self):
        """Whether the article is still there, in the same inventory, to get its pieces back."""
        return self.entry is not None and self.entry.inventory_id == self.inventory_id

    def __str__(self):
        return f"{self.quantity} x {self.entry_name}"
