from django.db import migrations


def take_dates_from_source(apps, schema_editor):
    """``last_confirmed`` was the time of processing; now it is the time of the text. A text list
    of buildings ("building_info") may have stated no costs, so it sets no ``details_at``."""
    TechItem = apps.get_model("techtree", "TechItem")
    Paste = apps.get_model("ingest", "Paste")
    sources = set(TechItem.objects.exclude(source_paste=None).values_list("source_paste_id", flat=True))
    for pk, key, submitted_at in Paste.objects.filter(pk__in=sources).values_list("pk", "parser_key", "submitted_at"):
        values = {"last_confirmed": submitted_at}
        if key != "building_info":
            values["details_at"] = submitted_at
        TechItem.objects.filter(source_paste_id=pk).update(**values)


class Migration(migrations.Migration):
    dependencies = [
        ("techtree", "0010_item_details_at"),
        ("ingest", "0005_entered_by"),
    ]

    operations = [migrations.RunPython(take_dates_from_source, migrations.RunPython.noop)]
