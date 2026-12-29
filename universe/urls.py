from django.urls import path

from . import views

urlpatterns = [
    path("", views.universe_overview, name="universe_overview"),
    path("mitgliederplaneten/", views.member_planets, name="member_planets"),
    path("statistik/", views.statistics, name="universe_statistics"),
    path("auffrischen/", views.system_refresh, name="system_refresh"),
    path("system/<int:galaxy>/<int:system>/", views.system_detail, name="system_detail"),
    path("spieler/", views.player_list, name="player_list"),
    path("spieler/<int:pk>/", views.player_detail, name="player_detail"),
    path("spieler/<int:pk>/markierung/", views.player_mark, name="player_mark"),
    path("allianzen/", views.alliance_list, name="alliance_list"),
    path("allianzen/<int:pk>/", views.alliance_detail, name="alliance_detail"),
    path("allianzen/<int:pk>/status/", views.alliance_status, name="alliance_status"),
    path("reservierungen/", views.reservation_list, name="reservation_list"),
    path("reservierungen/neu/", views.reservation_create, name="reservation_create"),
    path("reservierungen/<int:pk>/freigeben/", views.reservation_release, name="reservation_release"),
    path("reservierungen/<int:pk>/verlaengern/", views.reservation_extend, name="reservation_extend"),
]
