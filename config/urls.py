from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("", include("core.urls")),
    path("konto/", include("accounts.urls")),
    path("einfuegen/", include("ingest.urls")),
    path("sondierungen/", include("scans.urls")),
    path("techtree/", include("techtree.urls")),
    path("universum/", include("universe.urls")),
    path("bestellungen/", include("logistics.urls")),
    path("wirtschaft/", include("economy.urls")),
    path("flotte/", include("fleet.urls")),
    path("mcp/", include("mcp.urls")),
    path("", include("mcp.oauth_urls")),
    path("django-admin/", admin.site.urls),
]
