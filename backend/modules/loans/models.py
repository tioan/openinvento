from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

# Entry types that can be lent out and reserved.
LENDABLE_TYPES = ("article", "box")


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
