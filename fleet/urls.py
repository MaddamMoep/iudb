from django.urls import path

from . import views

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
    path("flugzeiten/", views.who_can_reach, name="who_can_reach"),
]
