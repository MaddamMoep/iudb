from django.urls import path

from . import views

urlpatterns = [
    path("", views.tech_list, name="tech_list"),
    path("graph/", views.tech_graph, name="tech_graph"),
    path("graph.json", views.tech_graph_json, name="tech_graph_json"),
    path("planer/", views.planner, name="planner"),
    path("aenderungen/", views.tech_changes, name="tech_changes"),
    path("mitglieder/", views.member_buildings, name="member_buildings"),
    path("mitglieder/bau/", views.member_constructions, name="member_constructions"),
    path("staatsformen/", views.governments, name="governments"),
    path("<slug:slug>/", views.tech_detail, name="tech_detail"),
    path("<slug:slug>/vorhanden/", views.toggle_owned, name="tech_toggle_owned"),
]
