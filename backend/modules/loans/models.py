import hashlib
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

# Entry types that can be lent out and reserved.
LENDABLE_TYPES = ("article", "box")


class Kit(models.Model):
    """Entries of one inventory that are lent out together, like a camera with its batteries."""

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="kits")
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name", "pk")

    def current_items(self):
        """Its items that are still in its inventory; an entry moved to another inventory drops out."""
        return [item for item in self.items.all() if item.entry.inventory_id == self.inventory_id]

    def __str__(self):
        return self.name


class KitItem(models.Model):
    kit = models.ForeignKey(Kit, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey("inventory.InventoryEntry", on_delete=models.CASCADE, related_name="kit_items")
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])

    class Meta:
        ordering = ("entry__name", "pk")
        constraints = (models.UniqueConstraint(fields=("kit", "entry"), name="unique_kit_entry"),)

    def __str__(self):
        return f"{self.entry} in {self.kit}"


class KitLoan(models.Model):
    """One time a kit was reserved or lent out. It ties the reservations and loans of its items together.

    The items are the reservations and loans themselves, so changing or deleting the kit later changes nothing here.
    """

    kit = models.ForeignKey(Kit, on_delete=models.SET_NULL, null=True, blank=True, related_name="kit_loans")
    # The name at that time.
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name


class Loan(models.Model):
    """A record of an inventory article or box being borrowed by a user."""

    entry = models.ForeignKey(
        "inventory.InventoryEntry",
        on_delete=models.CASCADE,
        related_name="loans",
    )
    lent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="issued_loans",
    )
    quantity = models.PositiveIntegerField(default=1)
    lent_at = models.DateTimeField(default=timezone.now)
    due_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    # Set when the entry was lent out as part of a kit.
    kit_loan = models.ForeignKey(KitLoan, on_delete=models.SET_NULL, null=True, blank=True, related_name="loans")

    class Meta:
        ordering = ("-lent_at",)
        constraints = ()

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.entry_id and self.entry.type not in LENDABLE_TYPES:
            raise ValidationError({"entry": "Only articles and boxes can be loaned."})

    @property
    def is_returned(self):
        return self.returned_at is not None

    def __str__(self):
        return f"{self.entry} lent by {self.lent_by}"


class ReservationQuerySet(models.QuerySet):
    def open(self):
        """Neither cancelled nor lent out. May be over: compare ends_on with today for that."""
        return self.filter(cancelled_at__isnull=True, loan__isnull=True)


class Reservation(models.Model):
    """An article or box that a member wants to lend out in a later period of whole days.

    It ends by being cancelled, by becoming a loan, or by passing without being used.
    """

    entry = models.ForeignKey("inventory.InventoryEntry", on_delete=models.CASCADE, related_name="reservations")
    reserved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reservations",
    )
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    # Whole days, both included.
    starts_on = models.DateField()
    ends_on = models.DateField()
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # The loan this reservation became. Deleting the loan deletes the reservation, it doesn't reopen it.
    loan = models.OneToOneField(Loan, on_delete=models.CASCADE, null=True, blank=True, related_name="reservation")
    # Set when the entry was reserved as part of a kit. The loan it becomes gets the same one.
    kit_loan = models.ForeignKey(
        KitLoan, on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations",
    )

    objects = ReservationQuerySet.as_manager()

    class Meta:
        ordering = ("starts_on", "pk")
        constraints = (
            models.CheckConstraint(condition=Q(ends_on__gte=F("starts_on")), name="reservation_ends_after_start"),
        )
        indexes = (models.Index(fields=("entry", "ends_on"), name="reservation_entry_ends_on"),)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.entry_id and self.entry.type not in LENDABLE_TYPES:
            raise ValidationError({"entry": "Only articles and boxes can be reserved."})

    def __str__(self):
        return f"{self.entry} reserved from {self.starts_on} to {self.ends_on}"


class LoanSettings(models.Model):
    """The loan settings of one inventory. An inventory without a row uses the defaults."""

    inventory = models.OneToOneField(
        "inventory.Inventory", on_delete=models.CASCADE, primary_key=True, related_name="loan_settings",
    )
    # Whether members see who made the loans and reservations of others.
    show_names = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "Loan settings"

    def __str__(self):
        return f"Loan settings: {self.inventory}"


class CalendarFeed(models.Model):
    """A member's secret link to the iCal feed of one inventory.

    Calendar apps can't sign in, so the token in the link is all the feed asks for. Only its hash is stored:
    the link is shown once, and a new one replaces it.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="loan_calendar_feeds")
    inventory = models.ForeignKey(
        "inventory.Inventory", on_delete=models.CASCADE, related_name="loan_calendar_feeds",
    )
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = (models.UniqueConstraint(fields=("user", "inventory"), name="unique_loan_calendar_feed"),)

    @staticmethod
    def hash_token(token):
        # The token is long and random, so a plain hash is enough; it can't be guessed like a password.
        return hashlib.sha256(token.encode()).hexdigest()

    @classmethod
    def issue(cls, user, inventory):
        """Create or replace the member's link and return its token."""
        token = secrets.token_urlsafe(32)
        cls.objects.update_or_create(
            user=user,
            inventory=inventory,
            defaults={"token_hash": cls.hash_token(token), "created_at": timezone.now()},
        )
        return token

    @classmethod
    def for_token(cls, token):
        """The feed of a link, or None once its user is inactive or no longer a member of the inventory."""
        return cls.objects.filter(
            token_hash=cls.hash_token(token), user__is_active=True, inventory__users=models.F("user"),
        ).select_related("inventory", "user").first()

    def __str__(self):
        return f"Calendar feed of {self.user} for {self.inventory}"
