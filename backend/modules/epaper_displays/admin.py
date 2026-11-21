from django.contrib import admin

from .models import EpaperAccessPoint, EpaperDisplay


@admin.register(EpaperAccessPoint)
class EpaperAccessPointAdmin(admin.ModelAdmin):
    list_display = ("name", "base_url", "created_at")
    search_fields = ("name", "base_url")


@admin.register(EpaperDisplay)
class EpaperDisplayAdmin(admin.ModelAdmin):
    list_display = (
        "__str__",
        "entry",
        "access_point",
        "needs_refresh",
        "last_pushed_at",
        "last_error",
    )
    list_filter = ("access_point", "needs_refresh")
    search_fields = ("name", "mac", "entry__name")
    raw_id_fields = ("entry",)
    readonly_fields = (
        "content_hash",
        "last_pushed_at",
        "failures",
        "retry_at",
        "last_error",
        "battery_mv",
        "status_checked_at",
        "created_at",
        "updated_at",
    )
