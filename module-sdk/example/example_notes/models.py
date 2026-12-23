from django.conf import settings
from django.db import models


class Note(models.Model):
    # The database deletes the rows itself, also while the module isn't loaded: see backend/modules/README.md.
    entry = models.ForeignKey("inventory.InventoryEntry", on_delete=models.DB_CASCADE, related_name="+")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.DB_SET_NULL, null=True, related_name="+")
    text = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
