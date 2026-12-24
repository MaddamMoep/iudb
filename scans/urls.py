from django.urls import path

from . import views

urlpatterns = [
    path("", views.scan_list, name="scan_list"),
    path("filter/speichern/", views.preset_save, name="scan_preset_save"),
    path("filter/<int:pk>/loeschen/", views.preset_delete, name="scan_preset_delete"),
    path("filter/<int:pk>/standard/", views.preset_default, name="scan_preset_default"),
    path("highscore/", views.highscore, name="scan_highscore"),
    path("offen/", views.unscanned_list, name="scan_unscanned"),
    path("offen/<int:pk>/uebernehmen/", views.claim_planet, name="scan_claim"),
    path("offen/system/<int:galaxy>/<int:system>/uebernehmen/", views.claim_system, name="scan_claim_system"),
    path("offen/uebernahme/<int:pk>/freigeben/", views.claim_release, name="scan_claim_release"),
    path("offen/uebernahme/<int:pk>/verlaengern/", views.claim_extend, name="scan_claim_extend"),
    path("export.csv", views.scan_csv, name="scan_csv"),
    path("planet/<int:galaxy>/<int:system>/<int:position>/", views.planet_detail, name="planet_detail"),
]
