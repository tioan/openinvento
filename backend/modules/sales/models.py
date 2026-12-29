import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from account_auth.roles import may
from inventory.models import SERIAL_NUMBER_MAX_LENGTH
from modules.costs import Basis
from modules.public_filters import PublicFilters
from modules.public_links import OwnedPublicLink
from modules.visitor_requests import RequestRetention, VisitorRequest

CURRENCY_PATTERN = r"^[A-Z]{3}\Z"
# Longer without an answer, and a request expires.
OPEN_REQUEST_DAYS = 60
PRICE = {"max_digits": 10, "decimal_places": 2, "validators": [MinValueValidator(0)]}


class SalesSettings(OwnedPublicLink, PublicFilters):
    """The sales settings of one inventory, and its sales page for visitors. Without a row, it has neither.

    Until someone makes the page public for the first time and so becomes its owner, all members are equal.
    """

    inventory = models.OneToOneField(
        "inventory.Inventory", on_delete=models.CASCADE, primary_key=True, related_name="sales_settings",
    )
    # ISO 4217, of all prices in the inventory. Nothing is converted when it changes.
    currency = models.CharField(
        max_length=3, blank=True, validators=[RegexValidator(CURRENCY_PATTERN, "Use a currency code of three letters.")],
    )
    # For visitors, above the offers.
    description = models.TextField(blank=True, max_length=1000)
    # Only counts while the user is a member of the inventory, see OwnedPublicLink.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    is_public = models.BooleanField(default=False)
    public_token = models.CharField(max_length=43, unique=True, null=True, blank=True, editable=False)
    # Every member who may edit offers and sells, not only the owner. What they offer is public with the page.
    members_offer = models.BooleanField(default=False)
    # Whether visitors can ask for what they see.
    requests_enabled = models.BooleanField(default=False)
    # Every member who may edit decides on requests, not only the owner.
    members_decide = models.BooleanField(default=False)
    request_retention_days = models.PositiveSmallIntegerField(
        choices=RequestRetention.choices, default=RequestRetention.MONTH,
    )
    # Whether the page counts how often it is looked at, see view_counts.py.
    count_views = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Sales settings"

    def had_owner(self):
        """Whether the page was public once. The account of its owner may be deleted since then."""
        return self.owner_id is not None or self.public_token is not None

    def permissions(self, user):
        """What the user can do with the page and the offers. Everything needs a role that may edit."""
        owner_id = self.current_owner_id()
        is_owner = owner_id == user.pk
        may_edit = is_owner or may(user, self.inventory, "edit")
        return {
            "is_owner": is_owner,
            # Before there is an owner, everyone who may edit can do everything.
            "can_manage": is_owner or (may_edit and not self.had_owner()),
            "can_offer": is_owner or (may_edit and (self.members_offer or not self.had_owner())),
            "can_take_over": may_edit and self.had_owner() and owner_id is None,
            # Contact data of visitors. Without an owner, nobody was named to them who sees it.
            "can_decide": is_owner or (may_edit and self.members_decide and owner_id is not None),
        }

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
    """An article that is for sale, on its own, as part of its kits or both."""

    entry = models.OneToOneField(
        "inventory.InventoryEntry", on_delete=models.CASCADE, primary_key=True, related_name="offer",
    )
    # Names the offer on the public page, so visitors never learn the article's own uuid.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # Where it was offered. In another inventory other people decide, so the offer doesn't count there.
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="offers")
    # Per piece. 0 means to give away, null that buyers make an offer.
    price = models.DecimalField(null=True, blank=True, **PRICE)
    negotiable = models.BooleanField(default=False)
    # For buyers: condition, what comes with it.
    note = models.TextField(blank=True, max_length=1000)
    # For the members only. No serializer of public.py may list it.
    internal_note = models.TextField(blank=True, max_length=1000)
    stock_mode = models.CharField(max_length=5, choices=StockMode.choices, default=StockMode.KEEP)
    stock_number = models.PositiveIntegerField(default=0)
    # Not sold on its own, only as part of a kit. Without a kit that is offered, nobody can buy it.
    only_in_kits = models.BooleanField(default=False)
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

    def __str__(self):
        return f"{self.entry} for sale"


class KitOffer(models.Model):
    """A kit that is for sale as a whole, at its own price. How many depends on the pieces of its articles."""

    # From modules.lending.kits(). Not a foreign key, because kits belong to another module.
    kit_id = models.PositiveBigIntegerField(primary_key=True)
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="kit_offers")
    # As it was called when the offer was saved, for the time after the kit is gone.
    name = models.CharField(max_length=100)
    # Per kit, with the same meaning as the price of an Offer.
    price = models.DecimalField(null=True, blank=True, **PRICE)
    negotiable = models.BooleanField(default=False)
    note = models.TextField(blank=True, max_length=1000)
    # For the members only, see Offer.
    internal_note = models.TextField(blank=True, max_length=1000)
    # Set when a sale took the last kit, see Offer.
    ended_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name", "pk")

    def __str__(self):
        return f"{self.name} for sale"


class ViewCount(models.Model):
    """How often the public page, or the photos of one offer, were opened on one day. Nothing about who did it."""

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="+")
    # In the time zone of the server.
    day = models.DateField(db_index=True)
    # Both null for the page itself.
    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    kit_offer = models.ForeignKey(KitOffer, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    views = models.PositiveIntegerField(default=0)
    # Everyone counts once a day.
    visitors = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = (
            # Two nulls are never equal, so each kind needs its own.
            models.UniqueConstraint(
                fields=("inventory", "day"), condition=Q(offer=None, kit_offer=None), name="sales_views_page_once_a_day",
            ),
            models.UniqueConstraint(
                fields=("inventory", "offer", "day"), condition=Q(offer__isnull=False), name="sales_views_offer_once_a_day",
            ),
            models.UniqueConstraint(
                fields=("inventory", "kit_offer", "day"), condition=Q(kit_offer__isnull=False),
                name="sales_views_kit_once_a_day",
            ),
            models.CheckConstraint(condition=Q(offer=None) | Q(kit_offer=None), name="sales_views_offer_or_kit"),
        )

    def __str__(self):
        return f"{self.day}: {self.views}"


class Hold(models.Model):
    """Pieces or kits that are kept for a buyer until they are sold or released.

    Afterwards the row is gone, with its note.
    """

    # One of the two.
    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, null=True, blank=True, related_name="holds")
    kit_offer = models.ForeignKey(KitOffer, on_delete=models.CASCADE, null=True, blank=True, related_name="holds")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    # For the members, for example for whom.
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")
        constraints = (
            models.CheckConstraint(
                condition=Q(offer__isnull=False, kit_offer__isnull=True) | Q(offer__isnull=True, kit_offer__isnull=False),
                name="hold_of_an_article_or_a_kit",
            ),
        )

    def __str__(self):
        return f"{self.quantity} held: {self.offer or self.kit_offer}"


class HoldItem(models.Model):
    """What a held kit consists of. Changing the kit later doesn't change what the buyer was promised."""

    hold = models.ForeignKey(Hold, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey("inventory.InventoryEntry", on_delete=models.CASCADE, related_name="+")
    # In each kit.
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ("entry__name", "pk")

    def __str__(self):
        return f"{self.quantity} x {self.entry}"


class SavedCost(models.Model):
    """What sold pieces of an article had cost together, from modules/costs.py at the time of the sale.

    A later purchase doesn't change it, only CostView does. Not every member may see it, see costs.py.
    """

    # Room for the highest price times the highest number of pieces. Null while the basis has no amount.
    cost = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    # Empty without a cost. It can differ from the currency of the sale.
    cost_currency = models.CharField(max_length=3, blank=True)
    cost_basis = models.CharField(max_length=10, choices=Basis.choices, default=Basis.UNKNOWN, blank=True)

    class Meta:
        abstract = True


class Sale(SavedCost):
    """Pieces of an article, or kits, that were sold. It stays when they are deleted, and doesn't name the buyer.

    The cost of a kit is saved with its items.
    """

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="sales")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="sales",
    )
    # Set for a kit instead of the entry, see KitOffer. Its articles are the items.
    kit_id = models.PositiveBigIntegerField(null=True, blank=True)
    # Of the article or kit, at that time.
    entry_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    # Per piece or kit, in the currency at that time. Without a currency it was given away.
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
        """Whether an article is still there, in the same inventory, to get its pieces back."""
        entries = [self.entry] if self.kit_id is None else [item.entry for item in self.items.all()]
        return any(entry is not None and entry.inventory_id == self.inventory_id for entry in entries)

    def __str__(self):
        return f"{self.quantity} x {self.entry_name}"


class SaleItem(SavedCost):
    """The pieces of an article that were sold in kits."""

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    entry_name = models.CharField(max_length=255)
    # In all kits of the sale together.
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    # As in Sale, for the offer of the article.
    reduced_fixed_number = models.BooleanField(default=False)
    ended_offer = models.BooleanField(default=False)

    class Meta:
        ordering = ("entry_name", "pk")

    def __str__(self):
        return f"{self.quantity} x {self.entry_name}"


class SalePiece(models.Model):
    """A recorded piece that was sold. For the members only: buyers never see a serial number."""

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="pieces")
    # Set for a kit: the article it was sold as.
    item = models.ForeignKey(SaleItem, on_delete=models.CASCADE, null=True, blank=True, related_name="pieces")
    piece = models.ForeignKey(
        "inventory.Piece", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # Copies, still there when the piece is deleted. They follow its corrections, see update_sold_pieces().
    serial_number = models.CharField(max_length=SERIAL_NUMBER_MAX_LENGTH, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("pk",)

    def __str__(self):
        return self.serial_number or self.note


class PurchaseRequestQuerySet(models.QuerySet):
    def waiting(self):
        """Those that can still be answered."""
        return self.filter(
            status=PurchaseRequest.Status.OPEN, created_at__gt=timezone.now() - timedelta(days=OPEN_REQUEST_DAYS),
        )


class PurchaseRequest(VisitorRequest):
    """A visitor of the sales page wants to buy something, see PurchaseRequestItem."""

    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, related_name="purchase_requests")

    objects = PurchaseRequestQuerySet.as_manager()

    class Meta(VisitorRequest.Meta):
        abstract = False

    def is_over(self):
        return self.created_at <= timezone.now() - timedelta(days=OPEN_REQUEST_DAYS)

    def __str__(self):
        return f"Request to {self.inventory}"


class PurchaseRequestItem(models.Model):
    """Pieces of an article, or kits, that a visitor asks for."""

    class Decision(models.TextChoices):
        NONE = "", "None"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    request = models.ForeignKey(PurchaseRequest, on_delete=models.CASCADE, related_name="items")
    entry = models.ForeignKey(
        "inventory.InventoryEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # Set for a kit instead of the entry, see KitOffer.
    kit_id = models.PositiveBigIntegerField(null=True, blank=True)
    # Of the article or kit. Still there for the visitor when it is deleted.
    entry_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    # The offer as the visitor answered to it, per piece or kit. Changing it later changes nothing here.
    asking_price = models.DecimalField(null=True, blank=True, **PRICE)
    was_negotiable = models.BooleanField(default=False)
    # What the visitor offers for each. Null means the asking price.
    amount = models.DecimalField(null=True, blank=True, **PRICE)
    currency = models.CharField(max_length=3, blank=True)
    decision = models.CharField(max_length=10, choices=Decision.choices, default=Decision.NONE, blank=True)
    # What is kept once accepted. When it is gone, the item was sold or, without sold pieces, released.
    hold = models.OneToOneField(
        Hold, on_delete=models.SET_NULL, null=True, blank=True, related_name="request_item",
    )
    sold_quantity = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("pk",)

    def agreed_price(self):
        return self.asking_price if self.amount is None else self.amount

    def __str__(self):
        return self.entry_name
