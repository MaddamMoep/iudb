from django.urls import path

from . import views

urlpatterns = [
    path("", views.member_ships, name="member_ships"),
    path("flugzeiten/", views.who_can_reach, name="who_can_reach"),
]
