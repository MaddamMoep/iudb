from django.contrib import admin

from .models import PlanetStatus, TreasurySnapshot, TreasuryTransaction


@admin.register(PlanetStatus)
class PlanetStatusAdmin(admin.ModelAdmin):
    list_display = ["coords", "planet_name", "user", "seen_at", "is_latest"]
    list_filter = ["is_latest"]
    search_fields = ["user__username", "planet_name"]


@admin.register(TreasurySnapshot)
class TreasurySnapshotAdmin(admin.ModelAdmin):
    list_display = ["seen_at", "balance", "user", "tax_model", "tax_rate", "income"]
    search_fields = ["user__username"]


@admin.register(TreasuryTransaction)
class TreasuryTransactionAdmin(admin.ModelAdmin):
    list_display = ["booked_at", "kind", "member_name", "member", "amount", "balance"]
    list_filter = ["kind"]
    search_fields = ["member_name"]
