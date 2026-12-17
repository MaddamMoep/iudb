from django.urls import path

from . import views

urlpatterns = [
    path("", views.scan_list, name="scan_list"),
    path("filter/speichern/", views.preset_save, name="scan_preset_save"),
    path("filter/<int:pk>/loeschen/", views.preset_delete, name="scan_preset_delete"),
    path("filter/<int:pk>/standard/", views.preset_default, name="scan_preset_default"),
    path("highscore/", views.highscore, name="scan_highscore"),
    path("offen/", views.unscanned_list, name="scan_unscanned"),
    path("export.csv", views.scan_csv, name="scan_csv"),
    path("planet/<int:galaxy>/<int:system>/<int:position>/", views.planet_detail, name="planet_detail"),
]
