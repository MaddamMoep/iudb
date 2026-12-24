from django.contrib import admin

from .models import (
    Construction,
    Cost,
    CostFactor,
    Government,
    MemberGovernment,
    MemberPlanet,
    PlanetBuilding,
    Requirement,
    Resource,
    TechItem,
    TechItemRevision,
)


class CostInline(admin.TabularInline):
    model = Cost
    extra = 0


class RequirementInline(admin.TabularInline):
    model = Requirement
    fk_name = "item"
    extra = 0
    raw_id_fields = ["requires", "origin"]


@admin.register(TechItem)
class TechItemAdmin(admin.ModelAdmin):
    list_display = ["name", "kind", "category", "fp", "is_placeholder", "last_confirmed"]
    list_filter = ["kind", "is_placeholder", "category"]
    search_fields = ["name", "game_id"]
    prepopulated_fields = {"slug": ["name"]}
    inlines = [CostInline, RequirementInline]


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ["name", "key", "order"]
    list_editable = ["order"]


@admin.register(TechItemRevision)
class TechItemRevisionAdmin(admin.ModelAdmin):
    list_display = ["item", "created_at", "paste"]
    raw_id_fields = ["item", "paste"]


@admin.register(CostFactor)
class CostFactorAdmin(admin.ModelAdmin):
    list_display = ["user", "item", "government", "cost", "time", "observed_at"]
    list_filter = ["government"]
    search_fields = ["user__username", "item__name"]
    raw_id_fields = ["item", "paste"]


@admin.register(Government)
class GovernmentAdmin(admin.ModelAdmin):
    list_display = ["name", "key", "updated_at"]


@admin.register(MemberGovernment)
class MemberGovernmentAdmin(admin.ModelAdmin):
    list_display = ["user", "government", "observed_at"]
    list_filter = ["government"]
    raw_id_fields = ["paste"]


class ConstructionInline(admin.TabularInline):
    model = Construction
    extra = 0
    fields = ("name", "level", "started_at", "completes_at", "cancellable")
    readonly_fields = fields


class PlanetBuildingInline(admin.TabularInline):
    model = PlanetBuilding
    extra = 0
    fields = ("name", "count", "active", "in_progress", "level")
    readonly_fields = fields


@admin.register(MemberPlanet)
class MemberPlanetAdmin(admin.ModelAdmin):
    list_display = ("user", "name", "coords", "game_id", "slots", "queue_seen_at", "buildings_seen_at")
    list_filter = ("user",)
    inlines = [ConstructionInline, PlanetBuildingInline]
