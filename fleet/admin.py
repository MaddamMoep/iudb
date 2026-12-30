from django.contrib import admin

from .models import (
    Attack,
    FleetSnapshot,
    Flight,
    ForeignFleet,
    PlanetWatch,
    Pledge,
    ShipOrder,
    ShipStock,
    ShipyardSnapshot,
    Strike,
    Wave,
    WavePledge,
    Yard,
    YardSnapshot,
)


class ShipStockInline(admin.TabularInline):
    model = ShipStock
    extra = 0
    raw_id_fields = ["item"]


@admin.register(FleetSnapshot)
class FleetSnapshotAdmin(admin.ModelAdmin):
    list_display = ["user", "planet_name", "galaxy", "system", "position", "observed_at"]
    search_fields = ["user__username", "planet_name"]
    raw_id_fields = ["paste"]
    inlines = [ShipStockInline]


@admin.register(Flight)
class FlightAdmin(admin.ModelAdmin):
    list_display = ["user", "mission", "direction", "origin", "galaxy", "system", "position", "arrival_at"]
    list_filter = ["mission", "direction"]
    search_fields = ["user__username"]
    raw_id_fields = ["paste"]


class ShipOrderInline(admin.TabularInline):
    model = ShipOrder
    extra = 0
    raw_id_fields = ["item"]


@admin.register(ShipyardSnapshot)
class ShipyardSnapshotAdmin(admin.ModelAdmin):
    list_display = ["user", "planet_name", "running", "waiting", "observed_at"]
    search_fields = ["user__username"]
    raw_id_fields = ["paste"]
    inlines = [ShipOrderInline]


class YardInline(admin.TabularInline):
    model = Yard
    extra = 0
    raw_id_fields = ["building"]


@admin.register(YardSnapshot)
class YardSnapshotAdmin(admin.ModelAdmin):
    list_display = ["user", "observed_at"]
    search_fields = ["user__username"]
    raw_id_fields = ["paste"]
    inlines = [YardInline]


class ForeignFleetInline(admin.TabularInline):
    model = ForeignFleet
    extra = 0


@admin.register(PlanetWatch)
class PlanetWatchAdmin(admin.ModelAdmin):
    list_display = ["user", "coords", "planet_name", "warning_minutes", "scanners", "observed_at"]
    search_fields = ["user__username", "planet_name"]
    raw_id_fields = ["paste"]
    inlines = [ForeignFleetInline]


class PledgeInline(admin.TabularInline):
    model = Pledge
    extra = 0
    raw_id_fields = ["user", "item"]


@admin.register(Attack)
class AttackAdmin(admin.ModelAdmin):
    list_display = ["coords", "arrival_at", "is_drill", "attacker", "created_by", "closed_at"]
    list_filter = ["is_drill"]
    raw_id_fields = ["created_by"]
    inlines = [PledgeInline]


class WaveInline(admin.TabularInline):
    model = Wave
    extra = 0


@admin.register(Strike)
class StrikeAdmin(admin.ModelAdmin):
    list_display = ["coords", "is_drill", "created_by", "created_at", "closed_at"]
    list_filter = ["is_drill"]
    raw_id_fields = ["created_by"]
    inlines = [WaveInline]


@admin.register(WavePledge)
class WavePledgeAdmin(admin.ModelAdmin):
    list_display = ["wave", "user", "origin", "ship", "count"]
    raw_id_fields = ["wave", "user", "item"]
