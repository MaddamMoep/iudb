"""Ruler info "Staatsform" (2026-12-14): parser, member government and personal cost factors."""

from datetime import timedelta

import pytest
from django.urls import reverse

from ingest.parsers.base import detect
from ingest.parsers.government import GovernmentParser
from ingest.services import process, submit
from techtree.models import CostFactor, Government, MemberGovernment, TechItem

from .helpers import fixture_text

GOVERNMENT = "government_2026-12-14.txt"
BUILDINGS = "api_buildings_2026-12-10.json"


def test_government_page_parse():
    text = fixture_text(GOVERNMENT)
    assert detect(text).key == "government"
    (record,) = GovernmentParser().parse(text).records
    assert record.warnings == []
    data = record.data
    assert data["chosen"] == "demokratie"
    assert [g["key"] for g in data["governments"]] == ["demokratie", "diktatur", "kommunismus", "monarchie"]
    democracy = data["governments"][0]
    assert democracy["chosen"] is True
    assert democracy["summary"] == "Wissenschaft und technologischer Fortschritt."
    assert democracy["effects"] == [
        "+15 % Forschungspunkte pro Stunde",
        "−10 % Bauzeit für Forschungsgebäude",
        "−15 % Baukosten für Forschungsgebäude",
    ]
    assert data["governments"][3]["effects"][2] == "Kommerztempel: +100 % Steuereinnahmen"
    assert "SpielerM" not in str(data)  # the ruler's name is not passed on


def test_government_parser_ignores_other_pages():
    assert GovernmentParser().recognize(fixture_text("alliance_treasury_2026-12-14.txt")) == 0


@pytest.mark.django_db
def test_government_paste_stores_catalogue_and_choice(member):
    paste = submit(fixture_text(GOVERNMENT), member).paste
    assert paste.status == "ok"
    assert Government.objects.count() == 4
    assert Government.objects.get(key="kommunismus").effects == ["−10 % Schiffsbauzeit", "−5 % Schiffsbaukosten"]
    mark = MemberGovernment.objects.get(user=member)
    assert mark.government.key == "demokratie" and mark.observed_at == paste.submitted_at

    # an older page processed again does not undo a newer choice
    MemberGovernment.objects.filter(pk=mark.pk).update(
        government=Government.objects.get(key="diktatur"), observed_at=paste.submitted_at + timedelta(hours=1)
    )
    process(paste)
    assert MemberGovernment.objects.get(user=member).government.key == "diktatur"


@pytest.mark.django_db
def test_factors_learned_from_other_members_building_json(member, admin_user, client):
    submit(fixture_text(BUILDINGS), admin_user)  # Demokratie, with factors
    lab = TechItem.objects.get(name="grosses Forschungslabor")
    client.force_login(member)

    # without a known government: neutral values only
    assert "Für dich" not in client.get(lab.get_absolute_url()).content.decode()

    submit(fixture_text(GOVERNMENT), member)
    body = client.get(lab.get_absolute_url()).content.decode()
    assert "Für dich" in body and "2.550" in body and "Herrscherinfo" in body
    body = client.get(reverse("planner") + f"?ziel={lab.slug}&alles=1").content.decode()
    assert "2.550" in body and "Neutral:" in body

    # a newer change to Diktatur: no factors known for it yet
    MemberGovernment.objects.filter(user=member).update(
        government=Government.objects.get(key="diktatur"),
        observed_at=CostFactor.objects.latest("observed_at").observed_at + timedelta(days=1),
    )
    assert "Für dich" not in client.get(lab.get_absolute_url()).content.decode()
    body = client.get(reverse("planner") + f"?ziel={lab.slug}&alles=1").content.decode()
    assert "Gebäudefaktoren noch unbekannt" in body


@pytest.mark.django_db
def test_newer_building_json_overrides_older_ruler_info(member, member_client):
    government = submit(fixture_text(GOVERNMENT), member).paste
    MemberGovernment.objects.filter(user=member).update(
        government=Government.objects.get(key="diktatur"),
        observed_at=government.submitted_at - timedelta(days=1),
    )
    submit(fixture_text(BUILDINGS), member)  # newer: Demokratie
    lab = TechItem.objects.get(name="grosses Forschungslabor")
    body = member_client.get(lab.get_absolute_url()).content.decode()
    assert "Für dich" in body and "Gebäude-JSON" in body


@pytest.mark.django_db
def test_governments_page(member, admin_user, member_client):
    submit(fixture_text(GOVERNMENT), member)
    submit(fixture_text(BUILDINGS), admin_user)
    body = member_client.get(reverse("governments")).content.decode()
    assert "Kommunismus" in body and "−5 % Schiffsbaukosten" in body
    assert "Deine Staatsform: <strong>Demokratie</strong>" in body
    assert member.username in body and admin_user.username in body
    assert "grosses Forschungslabor" in body and "Kosten ×0,85" in body
