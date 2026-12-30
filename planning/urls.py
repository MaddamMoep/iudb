from django.urls import path

from . import views

urlpatterns = [
    path("", views.plan_list, name="plan_list"),
    path("<int:pk>/", views.plan_detail, name="plan_detail"),
    path("<int:pk>/bearbeiten/", views.plan_edit, name="plan_edit"),
    path("<int:pk>/loeschen/", views.plan_delete, name="plan_delete"),
    path("<int:pk>/ziel/", views.goal_add, name="goal_add"),
    path("ziel/<int:pk>/bearbeiten/", views.goal_edit, name="goal_edit"),
    path("ziel/<int:pk>/verschieben/", views.goal_move, name="goal_move"),
    path("ziel/<int:pk>/abhaken/", views.goal_done, name="goal_done"),
    path("ziel/<int:pk>/loeschen/", views.goal_delete, name="goal_delete"),
]
