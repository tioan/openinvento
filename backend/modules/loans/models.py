import hashlib
import secrets
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import F, Q
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from account_auth.roles import user_may
from inventory.days import today, tolerance
from modules.visitor_requests import DecidableRequest

# Entry types that can be lent out and reserved.
LENDABLE_TYPES = ("article", "box")


class Kit(models.Model):
    """Entries of one inventory that are lent out together, like a camera with its batteries."""

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="kits")
    name = models.CharField(max_length=100)
    # What visitors of public pages and what only the members should know about borrowing it, as in LendingNote.
    public_note = models.TextField(blank=True, max_length=1000)
    internal_note = models.TextField(blank=True, max_length=1000)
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


class LendingNoteQuerySet(models.QuerySet):
    def current(self):
        """Without the notes of entries that were moved to another inventory, where other people decide."""
        return self.filter(entry__inventory_id=F("inventory_id"))


class LendingNote(models.Model):
    """What to know about borrowing one entry. lending_notes.py removes the row when both texts are empty.

    A loan and a reservation have notes of their own.
    """

    entry = models.OneToOneField(
        "inventory.InventoryEntry", on_delete=models.CASCADE, primary_key=True, related_name="lending_note",
    )
    # Where it was written, see LendingNoteQuerySet.current().
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="+")
    # For the visitors of public pages that show the entry: a deposit, where to pick it up.
    public_note = models.TextField(blank=True, max_length=1000)
    # For the members only. Nothing that visitors can open may contain it.
    internal_note = models.TextField(blank=True, max_length=1000)
    updated_at = models.DateTimeField(auto_now=True)

    objects = LendingNoteQuerySet.as_manager()

    def clean(self):
        super().clean()
        if self.entry_id and self.entry.type not in LENDABLE_TYPES:
            raise ValidationError({"entry": "Only articles and boxes can be loaned."})

    def __str__(self):
        return f"Notes about lending {self.entry}"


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
    # What was noticed when it came back, next to the photos.
    return_note = models.TextField(blank=True)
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

    @property
    def inventory(self):
        return self.entry.inventory

    def __str__(self):
        return f"{self.entry} lent by {self.lent_by}"


def loan_photo_path(photo, filename):
    # Without the uploaded name, which can tell something about the person.
    extension = "png" if filename.lower().endswith(".png") else "jpg"
    return f"loan-photos/{uuid.uuid4()}.{extension}"


class LoanPhoto(models.Model):
    """A photo of how something came back. LoanPhotoView decides who sees it, the media URL never serves it."""

    MAX_PER_LOAN = 5

    loan = models.ForeignKey(Loan, on_delete=models.CASCADE, related_name="photos")
    # Without metadata: photos.py cleans it before it is stored.
    image = models.ImageField(upload_to=loan_photo_path)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("pk",)

    def __str__(self):
        return f"Photo of {self.loan}"


@receiver(post_delete, sender=LoanPhoto)
def delete_photo_file(sender, instance, **kwargs):
    # A rollback would bring the row back, but not the file.
    transaction.on_commit(lambda: instance.image.storage.delete(instance.image.name))


class ReservationQuerySet(models.QuerySet):
    def open(self):
        """Neither cancelled nor lent out. May be over: compare ends_on with today for that."""
        return self.filter(cancelled_at__isnull=True, loan__isnull=True)


class ReservationRequest(DecidableRequest):
    """A member asks for entries and kits of one inventory, usually because they may not lend.

    It takes no pieces. Once accepted, there are reservations of the member for it. member_requests.py has the rest.
    """

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="reservation_requests")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reservation_requests",
    )
    # Whole days, both included, for all its items.
    starts_on = models.DateField()
    ends_on = models.DateField()

    class Meta(DecidableRequest.Meta):
        abstract = False
        constraints = (
            models.CheckConstraint(
                condition=Q(ends_on__gte=F("starts_on")), name="reservation_request_ends_after_start",
            ),
        )

    def is_over(self):
        """Whether its last day has passed, for the member too."""
        return self.ends_on < today(self.inventory) - tolerance(self.inventory)

    def __str__(self):
        return f"Request of {self.requested_by} from {self.starts_on} to {self.ends_on}"


class ReservationRequestItem(models.Model):
    """An entry or a kit that a member asks for. Both are null once it was deleted."""

    request = models.ForeignKey(ReservationRequest, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    kit = models.ForeignKey(Kit, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # The name of the entry or kit at that time.
    name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    # Whether it was accepted. An item of an accepted request can be declined, and its reservations can be deleted.
    accepted = models.BooleanField(default=False)

    class Meta:
        ordering = ("pk",)

    def __str__(self):
        return self.name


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
    # Set when somebody accepted a request of the member for it. A kit has several reservations.
    request_item = models.ForeignKey(
        ReservationRequestItem, on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations",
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

    @property
    def inventory(self):
        return self.entry.inventory

    def __str__(self):
        return f"{self.entry} reserved from {self.starts_on} to {self.ends_on}"


class ReminderDays(models.IntegerChoices):
    """How many days before the start of a reservation and before the due date of a loan its member is reminded."""

    OFF = 0, "Off"
    ONE = 1, "1 day before"
    TWO = 2, "2 days before"
    THREE = 3, "3 days before"
    WEEK = 7, "7 days before"


class LoanSettings(models.Model):
    """The loan settings of one inventory. An inventory without a row uses the defaults."""

    inventory = models.OneToOneField(
        "inventory.Inventory", on_delete=models.CASCADE, primary_key=True, related_name="loan_settings",
    )
    # Whether members see who made the loans and reservations of others.
    show_names = models.BooleanField(default=False)
    # Whether the checklists for lending and for returning are used. Switching them off keeps the lists.
    lending_checklists = models.BooleanField(default=False)
    return_checklists = models.BooleanField(default=False)
    # Whether every return asks for a note and photos. Otherwise a return without a checklist is one tap.
    ask_on_return = models.BooleanField(default=False)
    # Whether only the person themselves gives back a loan and cancels a reservation. Otherwise every member who may edit
    # does it for others too. Those of somebody who left can always be closed.
    only_own_returns = models.BooleanField(default=False, db_default=False)
    # Whether members can ask for something without the right to lend, and whether only Admins decide on it.
    # Both switches below also count for what is open while asking is switched off.
    members_can_ask = models.BooleanField(default=True, db_default=True)
    only_admins_decide = models.BooleanField(default=False, db_default=False)
    # Whether only members who may edit turn an accepted request into a loan. Otherwise the member does it too.
    only_editors_hand_out = models.BooleanField(default=False, db_default=False)
    # Off also turns off the notice that a loan is overdue.
    reminder_days = models.PositiveSmallIntegerField(choices=ReminderDays.choices, default=ReminderDays.ONE)

    class Meta:
        verbose_name_plural = "Loan settings"

    def __str__(self):
        return f"Loan settings: {self.inventory}"


class ChecklistKind(models.TextChoices):
    LEND = "lend", "Lending"
    RETURN = "return", "Return"


class Checklist(models.Model):
    """What to do when something is lent out or comes back, for a whole inventory, a category or a single entry.

    checklists.py decides which list applies to an entry.
    """

    kind = models.CharField(max_length=10, choices=ChecklistKind.choices)
    # Exactly one of the three is set.
    inventory = models.ForeignKey(
        "inventory.Inventory", on_delete=models.CASCADE, null=True, blank=True, related_name="loan_checklists",
    )
    category = models.ForeignKey(
        "inventory.ArticleCategory", on_delete=models.CASCADE, null=True, blank=True, related_name="loan_checklists",
    )
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.CASCADE, null=True, blank=True, related_name="loan_checklists",
    )
    # Whether the list that would apply without this one is used too. Means nothing for an inventory.
    add_general = models.BooleanField(default=False)

    class Meta:
        ordering = ("pk",)
        constraints = (
            models.CheckConstraint(
                condition=(
                    Q(inventory__isnull=False, category__isnull=True, entry__isnull=True)
                    | Q(inventory__isnull=True, category__isnull=False, entry__isnull=True)
                    | Q(inventory__isnull=True, category__isnull=True, entry__isnull=False)
                ),
                name="checklist_has_one_place",
            ),
            models.UniqueConstraint(fields=("inventory", "kind"), name="unique_inventory_checklist"),
            models.UniqueConstraint(fields=("category", "kind"), name="unique_category_checklist"),
            models.UniqueConstraint(fields=("entry", "kind"), name="unique_entry_checklist"),
        )

    def __str__(self):
        return f"{self.get_kind_display()} checklist of {self.entry or self.category or self.inventory}"


class ChecklistItem(models.Model):
    checklist = models.ForeignKey(Checklist, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=200)
    # An open required item stops the lending or the return.
    required = models.BooleanField(default=False)
    # Only on return: whether a problem keeps the returned pieces from being lent out until it is resolved.
    blocks_lending = models.BooleanField(default=False)

    class Meta:
        ordering = ("position",)
        constraints = (models.UniqueConstraint(fields=("checklist", "position"), name="unique_checklist_position"),)

    def __str__(self):
        return self.text


class LoanCheckQuerySet(models.QuerySet):
    def open_problems(self):
        """Problems found on return that nobody has resolved yet."""
        return self.filter(state=LoanCheck.State.PROBLEM, resolved_at__isnull=True)


class LoanCheck(models.Model):
    """What was answered to one item of a checklist when an entry was lent out or came back.

    It copies the item, so changing or deleting the checklist later changes nothing here.
    """

    class State(models.TextChoices):
        OPEN = "open", "Open"
        DONE = "done", "Done"
        # Only on return: it was checked, and something is wrong.
        PROBLEM = "problem", "Problem"

    loan = models.ForeignKey(Loan, on_delete=models.CASCADE, related_name="checks")
    kind = models.CharField(max_length=10, choices=ChecklistKind.choices)
    position = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=200)
    required = models.BooleanField()
    blocks_lending = models.BooleanField(default=False)
    state = models.CharField(max_length=10, choices=State.choices)
    note = models.CharField(max_length=500, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="loan_checks",
    )
    recorded_at = models.DateTimeField(default=timezone.now)
    # Only for problems.
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="resolved_loan_checks",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    objects = LoanCheckQuerySet.as_manager()

    class Meta:
        ordering = ("kind", "position")
        constraints = (models.UniqueConstraint(fields=("loan", "kind", "position"), name="unique_loan_check"),)

    def __str__(self):
        return f"{self.text}: {self.get_state_display()}"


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
            user_may("read"), token_hash=cls.hash_token(token), user__is_active=True,
        ).select_related("inventory", "user").first()

    def __str__(self):
        return f"Calendar feed of {self.user} for {self.inventory}"
