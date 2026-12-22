from django.contrib import admin

from .models import Hold, Offer, Sale


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ("entry", "inventory", "price", "negotiable", "stock_mode", "stock_number", "ended_at")
    list_filter = ("negotiable", "stock_mode")
    search_fields = ("entry__name",)
    raw_id_fields = ("entry", "created_by")


@admin.register(Hold)
class HoldAdmin(admin.ModelAdmin):
    list_display = ("offer", "quantity", "created_at")
    raw_id_fields = ("offer", "created_by")


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("entry_name", "inventory", "quantity", "price", "currency", "sold_at")
    list_filter = ("sold_at",)
    search_fields = ("entry_name",)
    raw_id_fields = ("entry", "sold_by")
