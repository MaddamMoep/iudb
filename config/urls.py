from django.contrib import admin
from django.urls import include, path

from mcp import views as mcp_views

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
    path("ausbauplan/", include("planning.urls")),
    # without a trailing slash: clients POST to the URL as entered, and a redirect would turn the POST into a GET
    path("mcp", mcp_views.endpoint, name="mcp"),
    path("mcp/", mcp_views.endpoint),
    path("", include("mcp.oauth_urls")),
    path("django-admin/", admin.site.urls),
]
