from django.contrib import admin

from .models import Collection, CollectionEntry, CollectionKit


class CollectionEntryInline(admin.TabularInline):
    model = CollectionEntry
    extra = 0
    raw_id_fields = ("entry", "added_by")


class CollectionKitInline(admin.TabularInline):
    model = CollectionKit
    extra = 0
    raw_id_fields = ("added_by",)


@admin.register(Collection)
class CollectionAdmin(admin.ModelAdmin):
    list_display = ("name", "inventory", "owner", "edit_mode", "is_public", "updated_at")
    list_filter = ("edit_mode", "is_public")
    search_fields = ("name", "inventory__name", "owner__username")
    raw_id_fields = ("inventory", "owner", "parent")
    inlines = (CollectionEntryInline, CollectionKitInline)
