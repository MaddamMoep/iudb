"""Pasted texts are stored as differences to a similar earlier text (cleanup task "texts")."""

import json
from importlib import import_module
from io import StringIO
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.core.management import call_command
from django.db import connection
from django.urls import reverse

from ingest import cleanup
from ingest.models import Paste, TextBase
from ingest.services import process, submit
from ingest.textdelta import Base, decode
from tests.helpers import fixture_text

RESEARCH = "api_research_2026-12-10.json"


def _pack(*args):
    out = StringIO()
    call_command("cleanup", "--only", "texts", *args, stdout=out)
    return out.getvalue()


def _list(changed=0, size=400):
    """A list like the game's, with one value depending on ``changed``."""
    rows = [{"id": n, "name": f"Gebäude {n}", "points": n * 7919 % 1000} for n in range(size)]
    rows[size // 2]["points"] = 5000 + changed
    return json.dumps(rows, ensure_ascii=False)


def _texts():
    return {pk: Paste.objects.get(pk=pk).raw_text for pk in Paste.objects.order_by("pk").values_list("pk", flat=True)}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "a",
        "a,b,c}\nd",
        "a,X,c}\nd",  # one value changed
        "0,a,b,c}\nd,1",  # inserted at both ends
        "c}\nd,a,b,b,b,",  # other order, repeated
        '[1,2],"\\",ä€🚀\t\x00}',  # looks like the format itself, not only ASCII
        "ganz anderer Text ohne Trennzeichen",
    ],
)
def test_encode_and_decode_restore_the_text(text):
    for base in ("a,b,c}\nd", "", text, "}},,\n\n"):
        assert decode(base, Base(base).encode(text)) == text


def test_similar_list_needs_little_space():
    assert len(Base(_list(1)).encode(_list(2))) < 100


@pytest.mark.django_db
def test_cleanup_packs_texts_and_keeps_every_character(member, make_user):
    other = make_user("andere")
    for user in (member, other):
        for n in range(3):
            Paste.objects.create(raw_text=_list(n), submitted_by=user, parser_key="liste")
    small = Paste.objects.create(raw_text="kurz", submitted_by=member, parser_key="liste")
    middle = Paste.objects.create(raw_text="Zeile ä\n" * 100, submitted_by=member)
    before = _texts()
    assert "7 würde umpacken" in _pack("--dry-run") and not TextBase.objects.exists()

    assert "7 umgepackt" in _pack()
    assert _texts() == before
    assert TextBase.objects.count() == 3  # one per member and page
    assert sum(len(bytes(p.text_zlib)) for p in Paste.objects.exclude(text_zlib=None)) < 700
    small.refresh_from_db()
    assert small.text_base is None and small.text_plain == "kurz"
    assert Paste.objects.get(pk=middle.pk).text_plain == ""

    # The next run only takes new texts and goes on with the same base.
    new = Paste.objects.create(raw_text=_list(9), submitted_by=member, parser_key="liste")
    assert "1 umgepackt" in _pack() and TextBase.objects.count() == 3
    assert Paste.objects.get(pk=new.pk).raw_text == _list(9)


@pytest.mark.django_db
def test_different_text_gets_a_base_of_its_own(member):
    texts = [_list(1), "\n".join(f"Zeile {n * n}" for n in range(300)), _list(2)]
    for text in texts:
        Paste.objects.create(raw_text=text, submitted_by=member, parser_key="liste")
    _pack()
    assert TextBase.objects.count() == 3
    assert list(_texts().values()) == texts


@pytest.mark.django_db
def test_deleting_pastes_keeps_the_others_and_removes_unused_bases(member):
    first, second = (Paste.objects.create(raw_text=_list(n), submitted_by=member) for n in (1, 2))
    _pack()
    first.delete()
    _pack()
    assert Paste.objects.get(pk=second.pk).raw_text == _list(2)
    second.delete()
    _pack()
    assert not TextBase.objects.exists()


@pytest.mark.django_db
def test_text_that_cannot_be_restored_stays_in_full(member, monkeypatch):
    paste = Paste.objects.create(raw_text=_list(1), submitted_by=member)
    monkeypatch.setattr(cleanup, "decode", lambda base, delta: "falsch")
    assert "0 umgepackt" in _pack()
    paste = Paste.objects.get(pk=paste.pk)
    assert paste.text_base is None and paste.raw_text == _list(1)


@pytest.mark.django_db
def test_packed_paste_works_like_before(member, member_client):
    text = fixture_text(RESEARCH)
    submit(text, member)
    _pack()
    paste = Paste.objects.get()
    assert paste.text_base_id and paste.raw_text == text.strip("\n")
    assert submit(text, member).already_known and Paste.objects.count() == 1
    process(Paste.objects.get())
    paste = Paste.objects.get()
    assert paste.status == "ok" and paste.text_base_id and paste.raw_text == text.strip("\n")
    assert member_client.get(reverse("paste_detail", args=[paste.pk])).status_code == 200
    assert member_client.get(reverse("paste_list")).status_code == 200

    paste.raw_text = "neuer Text"
    paste.save()
    paste = Paste.objects.get()
    assert paste.text_base_id is None and paste.raw_text == "neuer Text"


@pytest.mark.django_db
def test_admin_pages_of_a_packed_paste(admin_user, client):
    admin_user.is_staff = admin_user.is_superuser = True
    admin_user.save()
    client.force_login(admin_user)
    paste = Paste.objects.create(raw_text=_list(1), submitted_by=admin_user)
    _pack()
    assert client.get(reverse("admin:ingest_paste_changelist"), {"q": "liste"}).status_code == 200
    assert "Gebäude 399" in client.get(reverse("admin:ingest_paste_change", args=[paste.pk])).content.decode()


@pytest.mark.django_db
def test_reverse_migration_restores_full_texts(member):
    for n in range(3):
        Paste.objects.create(raw_text=_list(n), submitted_by=member)
    before = _texts()
    _pack()
    migration = import_module("ingest.migrations.0004_text_base")
    migration.restore_full_texts(apps, SimpleNamespace(connection=connection))
    assert not Paste.objects.exclude(text_base=None).exists()
    assert _texts() == before
