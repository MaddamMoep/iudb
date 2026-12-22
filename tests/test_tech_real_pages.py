"""Real page copies from 2026-12-08/09: ship research, research overview, full buildings page."""

import pytest

from ingest.parsers.building_info import BuildingInfoParser
from ingest.parsers.research_info import ResearchInfoParser
from ingest.parsers.research_overview import ResearchOverviewParser
from ingest.services import submit
from techtree.models import OwnedTech, Requirement, TechItem
from tests.helpers import fixture_text

INNER_RESEARCH = "research_info_innertext_2026-12-22.txt"

BUILDINGS = "buildings_all_2026-12-09.txt"


def test_ship_research_dialog():
    data = ResearchInfoParser().parse(fixture_text("research_dialog_ship_2026-12-09.txt")).records[0].data
    assert data["name"] == "Slayer (Zerstörer)"
    assert data["category"] == "Prototypen"
    assert data["fp"] == 50000
    assert data["costs"] == {"stahl": 3000, "chemische elemente": 1350, "energie": 3000}
    assert data["enables"] == [{"name": "slayer", "level": None, "kind": "ship"}]
    assert data["effects"] == []  # „Keine Angaben hinterlegt.“
    assert "first_researched" not in data["attributes"]  # „Noch niemand“


def test_research_overview_parse():
    record = ResearchOverviewParser().parse(fixture_text("research_overview_2026-12-09.txt")).records[0]
    items = record.data["items"]
    assert len(items) == 35
    assert items[0] == {"name": "Astronomie", "category": "Physik", "evo": 1, "status": "done"}
    by_name = {i["name"]: i for i in items}
    assert by_name["Wo finde ich die besten Pornoseiten?"]["status"] == "running"
    assert by_name["Atomraketen"]["status"] == "available"
    assert sum(i["status"] == "done" for i in items) == 23
    assert "Alle" not in by_name and "259 Technologien" not in by_name


def test_building_page_all_entries():
    records = BuildingInfoParser().parse(fixture_text(BUILDINGS)).records
    assert len(records) == 46
    by_name = {r.data["name"]: r for r in records}
    mine = by_name["kleine Eisenmine"].data
    assert mine["category"] == "Ressourcenproduktion"
    assert mine["costs"] == {"Eisen": 100, "Stahl": 50, "Energie": 50}
    assert mine["effects"] == ["+20 Eisen", "Betriebskosten: −1 Energie/h"]
    assert mine["owned"] is True
    assert mine["requires_known"] is False
    assert by_name["Universität"].data["attributes"]["limit"] == 1
    assert by_name["Sternwarte"].data["effects"] == [
        "Sichtweite: +4 Systeme in jede Richtung innerhalb derselben Galaxie",
        "Betriebskosten: −15 Energie/h",
    ]
    assert by_name["Universität"].data["category"] == "Forschung & Technologie"
    assert by_name["Hilfskiste Eisen"].data["attributes"]["free"] is True
    # level building from level 1 on: list costs only apply to the next level
    assert by_name["Energielager"].data["costs"] == {}
    # list costs are the submitter's own (government bonus, more expensive with every lab):
    # only "observed", also for buildings not owned yet
    lab = by_name["kleines Forschungslabor"]
    assert lab.data["costs_tentative"] is True
    assert lab.data["costs"]["Eisen"] == 850  # 1.000 × 0.85 (Demokratie)
    assert "Boni/Mali" in lab.warnings[0]
    assert by_name["Kraftwerk (Solar)"].data["costs_tentative"] is True
    # expanded detail in the middle of the list
    werft = by_name["kleine planetare Werft"].data
    assert werft["requires_known"] is True
    assert [r["name"] for r in werft["requires"]] == ["Raumfahrt", "Kontrollzentrum mit Startrampe"]
    assert werft["attributes"]["points"] == 106
    # status and "Es fehlt" lines do not end up in the description
    assert all("Bauplätze belegt" not in r.data["description"] for r in records)
    assert all("Es fehlt" not in r.data["description"] for r in records)


@pytest.mark.django_db
def test_building_list_keeps_known_requirements_and_costs(member):
    submit(fixture_text("building_section_2026-12-09.txt"), member)  # detail with requirement
    lab_text = fixture_text(BUILDINGS)
    submit(lab_text, member)
    bunker = TechItem.objects.get(name="Stahlbunker")
    assert bunker.requirements.filter(requires__name="Bunkerbau").exists()
    assert bunker.category == "Lager & Bunker"
    lab = TechItem.objects.get(name="kleines Forschungslabor")
    assert lab.attributes["costs_observed"] is True
    # a later observation with different costs does not overwrite
    submit(lab_text.replace("Eisen: 850", "Eisen: 900"), member)
    lab.refresh_from_db()
    assert {c.resource.key: c.amount for c in lab.costs.all()}["eisen"] == 850


@pytest.mark.django_db
def test_owned_flags_from_overview_and_building_list(member):
    submit(fixture_text("research_overview_2026-12-09.txt"), member)
    submit(fixture_text(BUILDINGS), member)
    owned = set(OwnedTech.objects.filter(user=member).values_list("item__name", flat=True))
    assert {"Internet", "Raumfahrt", "Universität", "kleine Eisenmine"} <= owned
    assert "Atomraketen" not in owned and "Kraftwerk (Solar)" not in owned
    assert TechItem.objects.get(name="Atomraketen").category == "Militär"
    assert TechItem.objects.get(name="Atomraketen").is_placeholder


@pytest.mark.django_db
def test_building_page_of_a_colony_keeps_the_marks_of_other_planets(member):
    # The page counts the active planet only: a colony without a Universität must not remove
    # the mark of the home planet's Universität.
    submit(fixture_text(BUILDINGS), member)
    colony = fixture_text(BUILDINGS).replace("Vorhanden:\n1\n", "Vorhanden:\n0\n")
    assert BuildingInfoParser().parse(colony).records[0].data["owned"] is None
    submit(colony, member)
    owned = set(OwnedTech.objects.filter(user=member).values_list("item__name", flat=True))
    assert {"Universität", "kleine Eisenmine"} <= owned


@pytest.mark.django_db
def test_old_overview_does_not_undo_newer_mark(member):
    from datetime import timedelta

    from django.utils import timezone

    result = submit(fixture_text("research_overview_2026-12-09.txt"), member)
    atom = TechItem.objects.get(name="Atomraketen")
    OwnedTech.objects.create(user=member, item=atom)  # researched and marked later
    paste = result.paste
    paste.submitted_at = timezone.now() - timedelta(days=1)
    paste.save(update_fields=["submitted_at"])
    from ingest.services import process

    process(paste)
    assert OwnedTech.objects.filter(user=member, item=atom).exists()


def test_research_dialog_done_without_phantom_items():
    """Status "Forschung abgeschlossen" and "Keine Angaben hinterlegt." are not tech items."""
    data = ResearchInfoParser().parse(fixture_text("synthetic_research_dialog_done.txt")).records[0].data
    assert data["name"] == "Raumschiffchassis"
    assert data["requires"] == []
    assert data["enables"] == []
    assert data["effects"] == []
    assert data["attributes"]["first_researched"] == "SpielerA, 01.12.2026 18:05"


@pytest.mark.django_db
def test_reparse_removes_phantom_placeholders(member):
    # state left behind by the old parser version
    item = TechItem.objects.create(name="Raumschiffchassis", slug="raumschiffchassis")
    for phantom in ("Keine Angaben hinterlegt.", "Forschung abgeschlossen"):
        Requirement.objects.create(item=TechItem.get_or_placeholder(phantom), requires=item, origin=item)
    kept = TechItem.get_or_placeholder("Slayer (Zerstörer)")
    Requirement.objects.create(item=kept, requires=item, origin=TechItem.get_or_placeholder("Andere Quelle"))

    submit(fixture_text("synthetic_research_dialog_done.txt"), member)

    names = set(TechItem.objects.values_list("name", flat=True))
    assert "Keine Angaben hinterlegt." not in names
    assert "Forschung abgeschlossen" not in names
    assert "Slayer (Zerstörer)" in names  # still referenced by another page


def test_research_dialog_names_defense_unlocks_like_the_api():
    """ "verteidigungsanlagen: sdi atomraketen" is a group like in the game API (bookmarklet, 2026-12-22)."""
    (record,) = [r for r in ResearchInfoParser().parse(fixture_text(INNER_RESEARCH)).records if r.kind == "tech_item"]
    assert record.data["name"] == "Atomraketen"
    assert record.data["enables"] == [{"name": "sdi atomraketen", "level": None, "kind": "defense"}]


@pytest.mark.django_db
def test_text_and_api_give_the_same_tech_tree(member):
    """Text pages and the game API must not undo each other's values on every paste (2026-12-22)."""
    submit(fixture_text("api_research_2026-12-10.json"), member)
    submit(fixture_text("api_buildings_2026-12-10.json"), member)
    atom = TechItem.objects.get(name="Atomraketen")
    moon = TechItem.objects.get(name="Mondbergwerk")
    assert moon.attributes["limit_scope"] == "Planet mit Mond"
    revisions = (atom.revisions.count(), moon.revisions.count())

    submit(fixture_text(INNER_RESEARCH), member)
    submit(fixture_text("buildings_innertext_2026-12-22.txt"), member)
    atom.refresh_from_db()
    moon.refresh_from_db()
    # the page says "pro Planet", only the API knows that a moon is needed
    assert moon.attributes["limit_scope"] == "Planet mit Mond"
    changes = [r.changes for r in atom.revisions.all()[: atom.revisions.count() - revisions[0]]]
    assert not any("enables" in c for c in changes), changes
    changes = [r.changes for r in moon.revisions.all()[: moon.revisions.count() - revisions[1]]]
    assert not any("attr_limit_scope" in c for c in changes), changes
