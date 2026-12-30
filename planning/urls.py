from django.urls import path

from . import team_views, views

urlpatterns = [
    path("", views.plan_list, name="plan_list"),
    path("<int:pk>/", views.plan_detail, name="plan_detail"),
    path("<int:pk>/bearbeiten/", views.plan_edit, name="plan_edit"),
    path("<int:pk>/loeschen/", views.plan_delete, name="plan_delete"),
    path("<int:pk>/ziel/", views.goal_add, name="goal_add"),
    path("team/", team_views.team_goals, name="team_goals"),
    path("team/neu/", team_views.team_goal_create, name="team_goal_create"),
    path("team/bedarf/", team_views.team_need_view, name="team_need"),
    path("team/<int:pk>/bearbeiten/", team_views.team_goal_edit, name="team_goal_edit"),
    path("team/<int:pk>/abschliessen/", team_views.team_goal_close, name="team_goal_close"),
    path("team/<int:pk>/einteilen/", team_views.team_goal_assign, name="team_goal_assign"),
    path("team/<int:pk>/abhaken/", team_views.team_goal_done, name="team_goal_done"),
    path("ziel/<int:pk>/bearbeiten/", views.goal_edit, name="goal_edit"),
    path("ziel/<int:pk>/verschieben/", views.goal_move, name="goal_move"),
    path("ziel/<int:pk>/abhaken/", views.goal_done, name="goal_done"),
    path("ziel/<int:pk>/loeschen/", views.goal_delete, name="goal_delete"),
]
