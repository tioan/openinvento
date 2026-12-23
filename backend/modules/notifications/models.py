import uuid

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.db import models

from third_party_providers.secrets import decrypt_secret, encrypt_secret

from .services import describe_url


class Channel(models.Model):
    """Where one person gets notifications outside the app, and which kinds."""

    class Type(models.TextChoices):
        # To the email address of the account, through the mail server of the instance.
        EMAIL = "email"
        # To a chat or push service, with a URL of the Apprise library.
        APPRISE = "apprise"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_channels")
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=20, choices=Type.choices)
    # Encrypted, because it usually contains a password or token. It is never shown again, not even to
    # its owner. Only the name of the service and the host are.
    url = models.TextField(blank=True)
    service = models.CharField(max_length=100, blank=True)
    host = models.CharField(max_length=255, blank=True)
    # The kinds this channel gets. A kind that a module adds later isn't in here, so it stays off.
    kinds = models.JSONField(default=list, blank=True)
    enabled = models.BooleanField(default=True)
    # Notifications left out because of the hourly limit. One message sums them up later.
    suppressed = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")
        constraints = (
            models.UniqueConstraint(
                fields=("user",), condition=models.Q(type="email"), name="unique_email_channel_per_user",
            ),
        )

    def __str__(self):
        return f"{self.name} ({self.user})"

    def set_url(self, url):
        """Store a URL. Raises UnknownServiceError if messages can't go there."""
        self.service, self.host = describe_url(url)
        self.url = encrypt_secret(url)

    @property
    def needs_url(self):
        """Whether the URL has to be entered again, because SECRET_KEY has changed since."""
        if self.type != self.Type.APPRISE:
            return False
        try:
            decrypt_secret(self.url)
        except InvalidToken:
            return True
        return False


class Delivery(models.Model):
    """The outbox: one message to one channel. A row is stored with the notification and sent later."""

    # The kind of a message that somebody sends to check a channel.
    TEST = "test"

    class State(models.TextChoices):
        PENDING = "pending"
        SENDING = "sending"
        SENT = "sent"
        FAILED = "failed"

    # Stays the same over all attempts, so a receiver can recognize a message that arrives twice.
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="deliveries")
    # Only for members of this inventory. Checked again before sending.
    inventory = models.ForeignKey("inventory.Inventory", on_delete=models.CASCADE, null=True, related_name="+")
    kind = models.CharField(max_length=40, blank=True)
    # What is sent. Emptied as soon as the row is finished.
    payload = models.JSONField(default=dict, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    claimed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    # One of the codes in results.py, never a text from the receiver.
    error = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = (models.Index(fields=("state", "next_attempt_at"), name="delivery_due"),)

    def __str__(self):
        return f"{self.uuid} ({self.state})"

    @property
    def owner(self):
        """Whose messages are sent one after the other."""
        return self.channel.user_id
