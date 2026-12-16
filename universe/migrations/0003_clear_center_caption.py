"""Before galaxy_system parser version 4 the caption "Zentralstern" was stored as the central
object. Clear it, so that ``reparse --parser galaxy_system`` fills in the real one, also for
systems with a newer API view (which names no central object)."""

from django.db import migrations


def clear_caption(apps, schema_editor):
    SolarSystem = apps.get_model("universe", "SolarSystem")
    SolarSystem.objects.filter(center__iexact="Zentralstern").update(center="")


class Migration(migrations.Migration):
    dependencies = [
        ("universe", "0002_galaxy"),
    ]

    operations = [
        migrations.RunPython(clear_caption, migrations.RunPython.noop),
    ]
