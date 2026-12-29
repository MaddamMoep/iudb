from django.contrib import admin

from .models import Alliance, Galaxy, Occupation, PlanetEvent, Player, Reservation, SolarSystem


@admin.register(Alliance)
class AllianceAdmin(admin.ModelAdmin):
    list_display = ["tag", "name", "status", "member_count", "points", "rank"]
    list_filter = ["status"]
    search_fields = ["tag", "name"]


@admin.register(Player)
class PlayerAdmin(admin.ModelAdmin):
    list_display = ["name", "alliance", "alliance_rank", "mark", "points", "rank", "last_seen_at"]
    list_filter = ["mark", "alliance"]
    search_fields = ["name"]


@admin.register(Galaxy)
class GalaxyAdmin(admin.ModelAdmin):
    list_display = ["number", "kind", "unlocked", "system_count", "stargate_count", "seen_at"]


@admin.register(SolarSystem)
class SolarSystemAdmin(admin.ModelAdmin):
    list_display = ["__str__", "discovered", "kind", "feature", "scanned_at", "mapped_at"]
    list_filter = ["galaxy", "discovered", "kind"]


@admin.register(Occupation)
class OccupationAdmin(admin.ModelAdmin):
    list_display = ["planet", "owner", "planet_name", "points", "seen_at"]
    raw_id_fields = ["planet", "owner", "paste"]


@admin.register(PlanetEvent)
class PlanetEventAdmin(admin.ModelAdmin):
    list_display = ["planet", "kind", "old_owner", "new_owner", "seen_at"]
    list_filter = ["kind"]
    raw_id_fields = ["planet", "paste"]


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ["planet", "user", "expires_at", "released_at", "release_reason"]
    raw_id_fields = ["planet"]
