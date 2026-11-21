from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .drivers.oepl import normalize_mac, validate_base_url
from .layouts import LAYOUT_AUTO, LAYOUT_CONTENTS, LAYOUT_SELF

MAX_PANEL_PIXELS = 4000


class EpaperAccessPoint(models.Model):
    """An OpenEPaperLink access point on the local network, shared by the whole instance."""

    name = models.CharField(max_length=100, unique=True)
    base_url = models.CharField(
        max_length=200, help_text="For example http://192.0.2.10"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name",)

    def clean(self):
        super().clean()
        try:
            self.base_url = validate_base_url(self.base_url)
        except ValueError as exc:
            raise ValidationError({"base_url": str(exc)}) from exc

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class EpaperDisplay(models.Model):
    """An e-paper tag that shows an inventory entry: its contents, or the entry itself."""

    LAYOUT_CHOICES = (
        (LAYOUT_AUTO, "Automatic"),
        (LAYOUT_CONTENTS, "Contents"),
        (LAYOUT_SELF, "The entry itself"),
    )
    ROTATE_CHOICES = ((0, "0°"), (90, "90°"), (180, "180°"), (270, "270°"))
    DITHER_CHOICES = ((0, "Off"), (1, "Error diffusion"), (2, "Ordered"))

    entry = models.ForeignKey(
        "inventory.InventoryEntry",
        on_delete=models.CASCADE,
        related_name="epaper_displays",
    )
    access_point = models.ForeignKey(
        EpaperAccessPoint, on_delete=models.PROTECT, related_name="displays"
    )
    mac = models.CharField(
        max_length=32,
        help_text="The tag's address, 12 or 16 hex digits, separators allowed",
    )
    name = models.CharField(max_length=100, blank=True)

    # The panel's native resolution: the access point wants a JPEG of exactly this size.
    width = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_PANEL_PIXELS)]
    )
    height = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_PANEL_PIXELS)]
    )
    # The label is drawn upright and then turned clockwise by this angle to match how the tag is mounted.
    rotate = models.PositiveSmallIntegerField(choices=ROTATE_CHOICES, default=0)
    layout = models.CharField(
        max_length=10, choices=LAYOUT_CHOICES, default=LAYOUT_AUTO
    )
    show_qr = models.BooleanField(default=True)
    dither = models.PositiveSmallIntegerField(choices=DITHER_CHOICES, default=0)

    # Sync state, written by the worker (see sync.py).
    needs_refresh = models.BooleanField(default=True)
    retry_at = models.DateTimeField(null=True, blank=True)
    failures = models.PositiveIntegerField(default=0)
    content_hash = models.CharField(max_length=64, blank=True)
    last_pushed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)
    battery_mv = models.PositiveIntegerField(null=True, blank=True)
    status_checked_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("access_point", "mac")
        constraints = (
            models.UniqueConstraint(
                fields=("access_point", "mac"), name="unique_epaper_display_mac"
            ),
        )

    @property
    def reading_size(self):
        """Width and height of the label as it is read, before it is turned to the panel's orientation."""
        return (
            (self.height, self.width)
            if self.rotate in (90, 270)
            else (self.width, self.height)
        )

    def clean(self):
        super().clean()
        try:
            self.mac = normalize_mac(self.mac)
        except ValueError as exc:
            raise ValidationError({"mac": str(exc)}) from exc

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name or f"{self.mac} on {self.access_point}"
