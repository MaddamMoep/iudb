from django.urls import path

from . import views

urlpatterns = [
    path("", views.overview, name="economy_overview"),
    path("kasse/", views.treasury, name="treasury"),
]
