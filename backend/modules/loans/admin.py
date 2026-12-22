from django.contrib import admin

from .models import Loan, LoanSettings, Reservation


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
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
    list_display = ("inventory", "show_names")
