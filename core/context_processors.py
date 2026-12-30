from django.db.utils import DatabaseError

from .models import SiteSettings
from .version import iudb_commit, iudb_version

# (path prefix, entry of the main navigation) to mark the current section; the first match wins.
NAV_SECTIONS = [
    ("/einfuegen/", "paste"),
    ("/sondierungen/", "scans"),
    ("/techtree/planer/", "planner"),
    ("/ausbauplan/", "planner"),
    ("/techtree/mitglieder/", "members"),
    ("/techtree/", "tech"),
    ("/universum/mitgliederplaneten/", "members"),
    ("/universum/spieler/", "players"),
    ("/universum/allianzen/", "players"),
    ("/universum/", "universe"),
    ("/bestellungen/transfers/", "economy"),
    ("/bestellungen/", "orders"),
    ("/wirtschaft/", "economy"),
    ("/flotte/", "members"),
    ("/konto/mitglieder/", "members"),
    ("/konto/einladungen/", "members"),
]


def nav_section(path: str) -> str:
    return next((section for prefix, section in NAV_SECTIONS if path.startswith(prefix)), "")


def site(request):
    try:
        settings_obj = SiteSettings.load()
    except DatabaseError:  # e.g. before the first migration
        settings_obj = SiteSettings()
    # Do not call it "site": Django's LoginView already uses that name.
    return {
        "alliance": settings_obj,
        "iudb_version": iudb_version(),
        "iudb_commit": iudb_commit(),
        "nav_section": nav_section(request.path),
    }
