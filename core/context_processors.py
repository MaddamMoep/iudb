from django.db.utils import DatabaseError

from .models import SiteSettings
from .version import iudb_version


def site(request):
    try:
        settings_obj = SiteSettings.load()
    except DatabaseError:  # e.g. before the first migration
        settings_obj = SiteSettings()
    # Do not call it "site": Django's LoginView already uses that name.
    return {"alliance": settings_obj, "iudb_version": iudb_version()}
