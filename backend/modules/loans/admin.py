from django.contrib import admin

from .models import (
    CalendarFeed,
    Checklist,
    ChecklistItem,
    Kit,
    KitItem,
    Loan,
    LoanCheck,
    LoanSettings,
    Reservation,
)


class LoanCheckInline(admin.TabularInline):
    model = LoanCheck
    raw_id_fields = ("recorded_by", "resolved_by")
    extra = 0


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    inlines = (LoanCheckInline,)
    list_display = ("entry", "entry_type", "quantity", "lent_at", "due_at", "returned_at")
    list_filter = ("lent_at", "due_at", "returned_at")
    search_fields = ("entry__name", "lent_by__username", "lent_by__email")

    @admin.display(description="Entry type")
    def entry_type(self, loan):
        return loan.entry.get_type_display()


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ("entry", "quantity", "starts_on", "ends_on", "reserved_by", "cancelled_at", "loan")
    list_filter = ("starts_on", "cancelled_at")
    search_fields = ("entry__name", "reserved_by__username", "reserved_by__email")
    raw_id_fields = ("entry", "loan")


@admin.register(LoanSettings)
class LoanSettingsAdmin(admin.ModelAdmin):
    list_display = ("inventory", "show_names", "lending_checklists", "return_checklists", "ask_on_return", "reminder_days")


@admin.register(CalendarFeed)
class CalendarFeedAdmin(admin.ModelAdmin):
    list_display = ("user", "inventory", "created_at")
    readonly_fields = ("user", "inventory", "created_at")

    def has_add_permission(self, request):
        return False  # The token is only known when the member creates the link.


class KitItemInline(admin.TabularInline):
    model = KitItem
    raw_id_fields = ("entry",)
    extra = 0


@admin.register(Kit)
class KitAdmin(admin.ModelAdmin):
    list_display = ("name", "inventory")
    list_filter = ("inventory",)
    search_fields = ("name",)
    inlines = (KitItemInline,)


class ChecklistItemInline(admin.TabularInline):
    model = ChecklistItem
    extra = 0


@admin.register(Checklist)
class ChecklistAdmin(admin.ModelAdmin):
    list_display = ("__str__", "kind", "add_general")
    list_filter = ("kind",)
    raw_id_fields = ("entry", "category")
    inlines = (ChecklistItemInline,)
