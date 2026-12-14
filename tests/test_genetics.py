"""Ruler info "Genetik" (2026-12-14): parser and the member's colonizable gravity range."""

from datetime import timedelta

import pytest

from ingest.parsers.base import detect
from ingest.parsers.genetics import GeneticsParser
from ingest.parsers.government import GovernmentParser
from ingest.services import process, submit

from .helpers import fixture_text

GENETICS = "genetics_2026-12-14.txt"


def test_genetics_page_parse():
    text = fixture_text(GENETICS)
    assert detect(text).key == "genetics"
    assert GovernmentParser().recognize(text) == 0
    (record,) = GeneticsParser().parse(text).records
    assert record.warnings == []
    data = record.data
    assert (data["gravity_min"], data["gravity_max"]) == (0.5, 2.0)
    assert (data["points_received"], data["points_spent"], data["points_available"]) == (0, 0, 0)
    assert [t["name"] for t in data["traits"]] == ["Dont jump around", "Da bin ich platt", "Ich bin Platt V2.0"]
    last = data["traits"][2]
    assert last["effect"] == "Erhöht die zulässige Maximalgravitation für Kolonisationen auf 12 g."
    assert (last["cost"], last["requires"], last["research"]) == (5, "Da bin ich platt", "Genetik V2")
    assert "SpielerM" not in str(data)


def test_genetics_widened_range():
    text = fixture_text(GENETICS).replace("0,5 g – 2 g", "0 g – 12 g")
    (record,) = GeneticsParser().parse(text).records
    assert (record.data["gravity_min"], record.data["gravity_max"]) == (0.0, 12.0)
    assert record.label == "Genetik: Gravitation 0 g bis 12 g"


def test_genetics_unreadable_range_warns():
    text = fixture_text(GENETICS).replace("0,5 g – 2 g", "unbekannt")
    (record,) = GeneticsParser().parse(text).records
    assert record.data["gravity_min"] is None and record.warnings


@pytest.mark.django_db
def test_genetics_paste_sets_profile_range(member):
    text = fixture_text(GENETICS).replace("0,5 g – 2 g", "0 g – 5 g")
    paste = submit(text, member).paste
    assert paste.status == "ok"
    member.refresh_from_db()
    assert (member.gravity_min, member.gravity_max) == (0.0, 5.0)
    assert member.gravity_updated_at == paste.submitted_at

    # a newer manual entry in the profile is not undone by processing the older page again
    member.gravity_max, member.gravity_updated_at = 12.0, paste.submitted_at + timedelta(hours=1)
    member.save()
    process(paste)
    member.refresh_from_db()
    assert member.gravity_range == (0.0, 12.0)
