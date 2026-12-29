"""Copy all rows from one database to another, e.g. SQLite to PostgreSQL, and compare them.

Unlike ``dumpdata``/``loaddata`` this keeps every value as it is: timestamps with microseconds,
sessions, login logs and the ids of content types and permissions. Both databases must have the
same migrations applied. Only the ORM and Django's own backend helpers are used, so it works
between all supported databases, in both directions.
"""

from contextlib import contextmanager
from itertools import batched
from pathlib import Path

import dj_database_url
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.core.management.color import no_style
from django.db import connections, transaction
from django.db.migrations.recorder import MigrationRecorder

CHUNK = 500


class CopyError(Exception):
    """The copy was refused or differs from the source; the target is unchanged."""


@contextmanager
def open_database(url: str, alias: str = "copy_source"):
    """Make the database at ``url`` available as ``alias`` while the block runs."""
    config = dj_database_url.parse(url)
    if config["ENGINE"].endswith("sqlite3") and not Path(config["NAME"]).is_file():
        # SQLite would silently create an empty database.
        raise CopyError(f"SQLite-Datei nicht gefunden: {config['NAME']}")
    defaults = connections.configure_settings({"default": {}, alias: config})
    connections.settings[alias] = defaults[alias]
    try:
        yield alias
    finally:
        connections[alias].close()
        del connections[alias]
        del connections.settings[alias]


def copied_models() -> list:
    """Every model with a table of its own, including the hidden ones of many-to-many fields."""
    models = apps.get_models(include_auto_created=True)
    return [m for m in models if m._meta.managed and not m._meta.proxy]


def check_migrations(source: str, target: str) -> None:
    old, new = (set(MigrationRecorder(connections[alias]).applied_migrations()) for alias in (source, target))
    if old != new:
        names = ", ".join(f"{app}.{name}" for app, name in sorted(old ^ new)[:5])
        raise CopyError(f"Quelle und Ziel haben einen verschiedenen Migrationsstand: {names}")


def copy_all(source: str, target: str) -> dict[str, int]:
    """Replace all rows in ``target`` by those of ``source``; rows per model label.

    Runs in one transaction including the comparison: on any error the target stays as it was."""
    check_migrations(source, target)
    models = copied_models()
    connection = connections[target]
    tables = [m._meta.db_table for m in models]
    counts = {}
    # A transaction on the source as well, so all tables are read from the same state (SQLite, MariaDB).
    with transaction.atomic(using=source), transaction.atomic(using=target):
        with connection.constraint_checks_disabled():
            for model in models:
                # No cascades and no signals: every table is emptied anyway.
                _rows(model, target)._raw_delete(target)
            for model in models:
                counts[model._meta.label] = _copy_model(model, source, target)
        connection.check_constraints(table_names=tables)
        differences = [text for model in models for text in compare(model, source, target)]
        if differences:
            raise CopyError("Kopie weicht von der Quelle ab: " + "; ".join(differences[:10]))
        statements = connection.ops.sequence_reset_sql(no_style(), models)
        if statements:
            with connection.cursor() as cursor:
                for sql in statements:
                    cursor.execute(sql)
    ContentType.objects.clear_cache()
    return counts


def _rows(model, alias):
    return model._base_manager.using(alias).order_by()


def _copy_model(model, source, target) -> int:
    count = 0
    for obj in _rows(model, source).order_by("pk").iterator(chunk_size=CHUNK):
        # raw: as loaddata does, keeps auto_now fields and skips the model's own save()
        obj.save_base(raw=True, force_insert=True, using=target)
        count += 1
    return count


def compare(model, source, target) -> list[str]:
    """Differences between both tables, field by field; empty if they are equal."""
    label = model._meta.label
    old, new = _rows(model, source).count(), _rows(model, target).count()
    if old != new:
        return [f"{label}: {old} Zeilen in der Quelle, {new} im Ziel"]
    out = []
    for chunk in batched(_rows(model, source).order_by("pk").iterator(chunk_size=CHUNK), CHUNK):
        copies = {obj.pk: obj for obj in _rows(model, target).filter(pk__in=[obj.pk for obj in chunk])}
        for obj in chunk:
            copy = copies.get(obj.pk)
            if copy is None:
                out.append(f"{label} {obj.pk} fehlt")
                continue
            for field in model._meta.concrete_fields:
                if _value(obj, field) != _value(copy, field):
                    out.append(f"{label} {obj.pk}: {field.name}")
    return out


def _value(obj, field):
    value = getattr(obj, field.attname)
    return bytes(value) if isinstance(value, memoryview) else value  # PostgreSQL returns memoryview
