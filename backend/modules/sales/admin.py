from django.contrib import admin

from .models import (
    Hold,
    HoldItem,
    KitOffer,
    Offer,
    Sale,
    SaleItem,
    SalePiece,
    ViewCount,
)


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ("entry", "inventory", "price", "negotiable", "stock_mode", "stock_number", "ended_at")
    list_filter = ("negotiable", "stock_mode")
    search_fields = ("entry__name",)
    raw_id_fields = ("entry", "created_by")


@admin.register(KitOffer)
class KitOfferAdmin(admin.ModelAdmin):
    list_display = ("name", "inventory", "price", "negotiable", "ended_at")
    list_filter = ("negotiable",)
    search_fields = ("name",)
    raw_id_fields = ("created_by",)


class HoldItemInline(admin.TabularInline):
    model = HoldItem
    extra = 0
    raw_id_fields = ("entry",)


@admin.register(Hold)
class HoldAdmin(admin.ModelAdmin):
    list_display = ("__str__", "quantity", "created_at")
    raw_id_fields = ("offer", "kit_offer", "created_by")
    inlines = (HoldItemInline,)


# Whoever decides about the purchases of an inventory also decides who sees what things had cost. Purchases aren't in the
# admin site either.
COST_FIELDS = ("cost", "cost_currency", "cost_basis")


class SaleItemInline(admin.TabularInline):
    model = SaleItem
    extra = 0
    exclude = COST_FIELDS
    raw_id_fields = ("entry",)


class SalePieceInline(admin.TabularInline):
    model = SalePiece
    extra = 0
    raw_id_fields = ("item", "piece")


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("entry_name", "inventory", "quantity", "price", "currency", "sold_at")
    list_filter = ("sold_at",)
    search_fields = ("entry_name",)
    raw_id_fields = ("entry", "sold_by")
    exclude = COST_FIELDS
    inlines = (SaleItemInline, SalePieceInline)


@admin.register(ViewCount)
class ViewCountAdmin(admin.ModelAdmin):
    list_display = ("day", "inventory", "offer", "kit_offer", "views", "visitors")
    list_filter = ("day",)
    raw_id_fields = ("offer", "kit_offer")
