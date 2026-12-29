"""Store many unchanged records of a result as one line, like ``ingest.services.summarize``.

The dropped lines only said "unverändert"; processing a text again creates its result anew.
"""

from django.db import migrations

UNCHANGED_LINES = 10  # same value as ingest.services.UNCHANGED_LINES at the time of writing


def _summarize(result):
    plain = [
        entry
        for entry in result
        if entry.get("status") == "unchanged" and not entry.get("message") and not entry.get("warnings")
    ]
    if len(plain) <= UNCHANGED_LINES or any("count" in entry for entry in plain):
        return None
    line = {**plain[0], "label": f"{len(plain)} Einträge ohne Änderung", "url": "", "count": len(plain)}
    dropped = {id(entry) for entry in plain}
    return [entry for entry in result if id(entry) not in dropped] + [line]


def shorten(apps, schema_editor):
    pastes = apps.get_model("ingest", "Paste").objects.using(schema_editor.connection.alias)
    pks = list(pastes.filter(record_count__gt=UNCHANGED_LINES).order_by("pk").values_list("pk", flat=True))
    for start in range(0, len(pks), 100):
        for pk, result in list(pastes.filter(pk__in=pks[start : start + 100]).values_list("pk", "result")):
            short = _summarize(result or [])
            if short is not None:
                pastes.filter(pk=pk).update(result=short)


class Migration(migrations.Migration):
    dependencies = [
        ("ingest", "0002_paste_text_zlib"),
    ]

    operations = [
        migrations.RunPython(shorten, migrations.RunPython.noop),
    ]
