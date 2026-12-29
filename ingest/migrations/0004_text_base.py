"""Let pastes store only their differences to a base text (``ingest/textdelta.py``).

Existing texts are repacked by the next ``manage.py cleanup``. The reverse migration restores
the full texts; run it before going back to an older version.
"""

import zlib

import django.db.models.deletion
from django.db import migrations, models

from ingest.textdelta import decode


def restore_full_texts(apps, schema_editor):
    pastes = apps.get_model("ingest", "Paste").objects.using(schema_editor.connection.alias)
    for pk in list(pastes.filter(text_base__isnull=False).values_list("pk", flat=True)):
        paste = pastes.select_related("text_base").only("text_zlib", "text_base__text_zlib").get(pk=pk)
        base = zlib.decompress(bytes(paste.text_base.text_zlib)).decode("utf-8")
        text = decode(base, bytes(paste.text_zlib))
        pastes.filter(pk=pk).update(text_zlib=zlib.compress(text.encode("utf-8"), 9), text_base=None)


class Migration(migrations.Migration):

    dependencies = [
        ('ingest', '0003_shorten_results'),
    ]

    operations = [
        migrations.CreateModel(
            name='TextBase',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text_zlib', models.BinaryField(verbose_name='Text (komprimiert)')),
            ],
            options={
                'verbose_name': 'Grundtext',
                'verbose_name_plural': 'Grundtexte',
            },
        ),
        migrations.AddField(
            model_name='paste',
            name='text_base',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='pastes', to='ingest.textbase'),
        ),
        migrations.RunPython(migrations.RunPython.noop, restore_full_texts),
    ]
