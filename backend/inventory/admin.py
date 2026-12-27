from django.contrib import admin

from .models import *

# Register your models here.


admin.site.register(Inventory)
admin.site.register(InventoryEntry)


class PrintedAdmin(admin.ModelAdmin):
    """For what is printed on labels, so it must not change."""

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        # Not from its own pages (delete view, bulk action). Deleting its entry or inventory asks too,
        # for the cascade, and must still work.
        match = getattr(request, "resolver_match", None)
        if match and (match.url_name or "").startswith(f"{self.opts.app_label}_{self.opts.model_name}_"):
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Label)
class LabelAdmin(PrintedAdmin):
    list_display = ("code", "entry", "batch", "created_at")
    search_fields = ("code",)
    readonly_fields = ("code", "entry", "batch", "created_at", "assigned_at")


@admin.register(LabelBatch)
class LabelBatchAdmin(PrintedAdmin):
    list_display = ("inventory", "count", "note", "created_by", "created_at")

    def has_change_permission(self, request, obj=None):
        return False
