import uuid

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models import Q
from rest_framework_api_key.models import AbstractAPIKey

from .api_key_scopes import ApiKeyScope


class CustomUserManager(UserManager):
    @classmethod
    def normalize_email(cls, email):
        # Django's BaseUserManager.normalize_email() converts None to ''.
        # Preserve NULL for this nullable, unique field.
        normalized_email = super().normalize_email(email)
        return normalized_email or None


class CustomUser(AbstractUser):
    objects = CustomUserManager()

    uuid = models.UUIDField(null=False, blank=False, default=uuid.uuid4, unique=True)
    email = models.EmailField(unique=True, blank=True, null=True, default=None) # Depends on email login is enabled/ disabled
    password = models.CharField(max_length=300)
    name = models.CharField(max_length=35)
    require_reset = models.BooleanField(default=False) # For example used for init admin account
    inventories = models.ManyToManyField('inventory.Inventory', blank=True, related_name='users')
    last_login = models.DateTimeField(null=True, blank=True)
    is_superuser = models.BooleanField(default=False)
    # Set with profile_images.py, which cleans it first. Null and not empty, so that versions without it can add users.
    image = models.ImageField(null=True, blank=True, editable=False)


class OIDCIdentity(models.Model):
    """Links a user to an account at the OpenID provider.

    OpenID Connect Core 1.0 (section 5.7) only guarantees that issuer + subject
    identify an end user; the email address may change or be reassigned.
    """
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="oidc_identities")
    issuer = models.CharField(max_length=255)
    subject = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    # The picture of the provider that was fetched last, and the file it became here (oidc_pictures.py). The defaults
    # are in the database as well, so that an older version can still create identities.
    picture_hash = models.CharField(max_length=64, blank=True, default="", db_default="", editable=False)
    picture_file = models.CharField(max_length=100, blank=True, default="", db_default="", editable=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("issuer", "subject"), name="unique_oidc_identity"),
        )

    def __str__(self):
        return f"{self.issuer} {self.subject} ({self.user})"


class UserAPIKey(AbstractAPIKey):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="api_keys")
    scope = models.CharField(max_length=10, choices=ApiKeyScope.choices, default=ApiKeyScope.WRITE)


class EntryHistoryKept(models.TextChoices):
    """How long the history of entries is kept. OFF records nothing new and leaves what is there."""

    FOREVER = "forever", "Forever"
    ONE_YEAR = "1_year", "1 year"
    TWO_YEARS = "2_years", "2 years"
    FIVE_YEARS = "5_years", "5 years"
    OFF = "off", "Off"


class InstanceSettings(models.Model):
    allow_email_login = models.BooleanField(default=False)
    enabled_modules = models.JSONField(default=list, blank=True)
    qr_codes_include_url = models.BooleanField(default=True)
    entry_history = models.CharField(max_length=10, choices=EntryHistoryKept.choices, default=EntryHistoryKept.FOREVER)
    # Otherwise the name of a deleted account disappears from the history.
    history_keeps_names = models.BooleanField(default=False)
    # Otherwise the history only shows the name an attachment has now, and none once it is deleted.
    history_keeps_attachment_names = models.BooleanField(default=False)

    @classmethod
    def get_solo(cls):
        from django.conf import settings as django_settings

        defaults = {
            "enabled_modules": [module.name for module in getattr(django_settings, "DEFAULT_ENABLED_MODULES", ())]
        }
        settings, _ = cls.objects.get_or_create(pk=1, defaults=defaults)
        return settings


class ModuleSetting(models.Model):
    """A setting of a module that somebody changed. Its module.json says which there are and their defaults.

    Read and written with modules/module_settings.py.
    """

    module = models.CharField(max_length=100)
    # Empty for a setting of the whole instance.
    inventory = models.ForeignKey(
        "inventory.Inventory", on_delete=models.CASCADE, null=True, blank=True, related_name="module_settings",
    )
    key = models.CharField(max_length=50)
    # The value of a secret is encrypted.
    value = models.JSONField()

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=("module", "key"), condition=Q(inventory__isnull=True), name="unique_module_setting_of_instance",
            ),
            models.UniqueConstraint(
                fields=("module", "inventory", "key"), condition=Q(inventory__isnull=False),
                name="unique_module_setting_of_inventory",
            ),
        )

    def __str__(self):
        return f"{self.module}.{self.key}"


class Notification(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=40)
    title = models.CharField(max_length=160)
    message = models.TextField(blank=True)
    link = models.CharField(max_length=300, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    source_key = models.CharField(max_length=255, blank=True)
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = (
            models.UniqueConstraint(
                fields=("user", "source_key"),
                condition=Q(source_key__gt=""),
                name="unique_notification_source_per_user",
            ),
        )

    def __str__(self):
        return f"{self.title} ({self.user})"
