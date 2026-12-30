from django.contrib import admin

from .models import BuildPlan, PlanGoal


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
