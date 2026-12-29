"""Many unchanged records of a text are stored as one line."""

from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.db import connection
from django.urls import reverse

from ingest.models import Paste
from ingest.services import process, submit, summarize
from techtree.models import Cost
from tests.helpers import fixture_text


def _entry(number, status="unchanged", message="", warnings=()):
    return {
        "label": f"Gebäude {number}",
        "status": status,
        "status_label": {"unchanged": "unverändert"}.get(status, status),
        "message": message,
        "warnings": list(warnings),
        "url": f"/techtree/{number}/",
    }


def _mixed():
    special = [
        _entry("a", "updated", "geändert: costs"),
        _entry("b", message="ältere Angabe"),
        _entry("c", warnings=["?"]),
    ]
    return [_entry(1), special[0], *[_entry(n) for n in range(2, 12)], *special[1:]], special


def test_only_plain_unchanged_records_are_summarized():
    results, special = _mixed()
    *rest, line = summarize(results)
    assert rest == special
    assert (line["label"], line["count"], line["status"], line["url"]) == (
        "11 Einträge ohne Änderung",
        11,
        "unchanged",
        "",
    )


def test_short_results_stay_complete():
    results = [_entry(n) for n in range(10)]
    assert summarize(results) == results


@pytest.mark.django_db
def test_building_list_keeps_changes_and_the_number_of_records(member, member_client):
    text = fixture_text("api_buildings_2026-12-10.json")
    paste = submit(text, member).paste
    assert len(paste.result) == paste.record_count == 144  # all new
    changed = Cost.objects.filter(item__kind="building").first()
    Cost.objects.filter(pk=changed.pk).update(amount=1)
    process(paste)
    assert paste.record_count == 144 and paste.status == "ok"
    assert [e["status"] for e in paste.result] == ["updated", "unchanged"]
    assert changed.item.name in paste.result[0]["label"]
    body = member_client.get(reverse("paste_detail", args=[paste.pk])).content.decode()
    assert "143 Einträge ohne Änderung" in body
    # the numbers shown after pasting count records, not lines
    assert submit(text, member).counts == {"unverändert": 144}


@pytest.mark.django_db
def test_migration_shortens_stored_results(member):
    results, _ = _mixed()
    long = Paste.objects.create(raw_text="a", result=results, record_count=len(results))
    short = Paste.objects.create(raw_text="b", result=results[:5], record_count=5)
    none = Paste.objects.create(raw_text="c", result=[], record_count=0)
    migration = import_module("ingest.migrations.0003_shorten_results")
    for _ in range(2):  # running it again changes nothing
        migration.shorten(apps, SimpleNamespace(connection=connection))
    for paste in (long, short, none):
        paste.refresh_from_db()
    assert long.result == summarize(results) and long.record_count == len(results)
    assert short.result == results[:5] and none.result == []
