from django.apps import AppConfig


class FleetConfig(AppConfig):
    name = "fleet"
    verbose_name = "Flotte"

    def ready(self):
        from . import handlers  # noqa: F401
