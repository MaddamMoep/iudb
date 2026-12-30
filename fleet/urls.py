from django.urls import path

from . import strike_views, views

urlpatterns = [
    path("", views.member_ships, name="member_ships"),
    path("anfluege/", views.incoming_fleets, name="incoming_fleets"),
    path("abwehr/", views.attack_list, name="attack_list"),
    path("abwehr/neu/", views.attack_create, name="attack_create"),
    path("abwehr/<int:pk>/", views.attack_detail, name="attack_detail"),
    path("abwehr/<int:pk>/bearbeiten/", views.attack_edit, name="attack_edit"),
    path("abwehr/<int:pk>/beenden/", views.attack_close, name="attack_close"),
    path("abwehr/<int:pk>/zusage/", views.pledge_save, name="pledge_save"),
    path("abwehr/zusage/<int:pk>/loeschen/", views.pledge_delete, name="pledge_delete"),
    path("angriffe/", strike_views.strike_list, name="strike_list"),
    path("angriffe/neu/", strike_views.strike_create, name="strike_create"),
    path("angriffe/<int:pk>/", strike_views.strike_detail, name="strike_detail"),
    path("angriffe/<int:pk>/bearbeiten/", strike_views.strike_edit, name="strike_edit"),
    path("angriffe/<int:pk>/beenden/", strike_views.strike_close, name="strike_close"),
    path("angriffe/<int:pk>/welle/", strike_views.wave_add, name="wave_add"),
    path("angriffe/welle/<int:pk>/bearbeiten/", strike_views.wave_edit, name="wave_edit"),
    path("angriffe/welle/<int:pk>/loeschen/", strike_views.wave_delete, name="wave_delete"),
    path("angriffe/welle/<int:pk>/zusage/", strike_views.wave_pledge_save, name="wave_pledge_save"),
    path("angriffe/zusage/<int:pk>/loeschen/", strike_views.wave_pledge_delete, name="wave_pledge_delete"),
    path("flugzeiten/", views.who_can_reach, name="who_can_reach"),
]
