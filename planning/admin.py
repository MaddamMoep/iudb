from django.contrib import admin

from .models import BuildPlan, PlanGoal, TeamAssignment, TeamGoal


class PlanGoalInline(admin.TabularInline):
    model = PlanGoal
    extra = 0
    raw_id_fields = ["item"]


@admin.register(BuildPlan)
class BuildPlanAdmin(admin.ModelAdmin):
    list_display = ["name", "user", "from_scratch", "updated_at"]
    search_fields = ["name", "user__username"]
    raw_id_fields = ["user"]
    inlines = [PlanGoalInline]


class TeamAssignmentInline(admin.TabularInline):
    model = TeamAssignment
    extra = 0
    raw_id_fields = ["user"]


@admin.register(TeamGoal)
class TeamGoalAdmin(admin.ModelAdmin):
    list_display = ["item", "amount", "wanted", "due", "created_by", "closed_at"]
    raw_id_fields = ["item", "created_by"]
    inlines = [TeamAssignmentInline]
