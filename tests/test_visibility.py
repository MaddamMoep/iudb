"""Visibility range of the members, computed from planets and buildings."""

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from ingest.models import Paste
from mcp.tools import TOOLS, Context
from scans.models import GeoScan, Planet
from techtree.models import MemberPlanet, PlanetBuilding, TechItem
from universe.models import Occupation, Player, SolarSystem
from universe.visibility import merged, sights

pytestmark = pytest.mark.django_db

EFFECTS = {
    "sternwarte": ["sol sichtweite: 4", "Betriebskosten: −15 Energie/h"],
    "orbitales_teleskop": ["sol sichtweite: 5"],
    "kontrollzentrum": ["sol sichtweite: 10"],
    "galaxienscanner": ["gal sichtweite pro stufe: 1", "sol sichtweite pro ausbau pro galaxie: 20"],
    "textkopie": ["Sichtweite: +4 Systeme in jede Richtung innerhalb derselben Galaxie"],
    "mine": ["+10 Eisen/h"],
}


@pytest.fixture
def planet(db):
    items = {
        key: TechItem.objects.create(name=key, slug=key, game_id=key, kind="building", effects=effects)
        for key, effects in EFFECTS.items()
    }

    def factory(user, galaxy, system, position=1, **buildings):
        created = MemberPlanet.objects.create(
            user=user,
            game_id=MemberPlanet.objects.count() + 1,
            galaxy=galaxy,
            system=system,
            position=position,
            buildings_seen_at=timezone.now(),
        )
        for key, active in buildings.items():
            active, level = active if isinstance(active, tuple) else (active, 1)
            PlanetBuilding.objects.create(
                planet=created, item=items[key], game_id=key, name=key, count=active + 1, active=active, level=level
            )
        return created

    return factory


# As in the galaxy maps of five members on 2026-12-29 (120 systems per galaxy).
@pytest.mark.parametrize(
    ("system", "buildings", "expected"),
    [
        (72, {}, (67, 77)),
        (17, {"kontrollzentrum": 1, "sternwarte": 2}, (1, 40)),
        (1, {"kontrollzentrum": 1, "sternwarte": 9, "mine": 3}, (1, 52)),
        (3, {"kontrollzentrum": 1, "orbitales_teleskop": 7, "sternwarte": 2}, (1, 61)),
        (99, {"kontrollzentrum": 1, "sternwarte": 2}, (76, 122)),
        (50, {"textkopie": 1}, (41, 59)),
        (50, {"sternwarte": 0}, (45, 55)),  # built, but switched off
    ],
)
def test_reach(planet, member, system, buildings, expected):
    planet(member, 3, system, **buildings)
    assert merged(sights()) == [(3, *expected)]


def test_galaxy_scanner(planet, member):
    planet(member, 2, 50, galaxienscanner=(1, 2))
    # level 2: 40 systems in the next galaxy, 20 in the one after it; there is no galaxy 0
    assert merged(sights()) == [(1, 10, 90), (2, 45, 55), (3, 10, 90), (4, 30, 70)]


def test_ranges_merge_and_leave_out_who_is_gone(planet, member, make_user):
    planet(member, 3, 20)
    planet(member, 3, 31)
    planet(member, 1, 20)
    planet(make_user("ehemalig"), 4, 20)
    member.__class__.objects.filter(username="ehemalig").update(is_active=False)
    MemberPlanet.objects.create(user=member, game_id=99)  # coordinates not known yet
    assert merged(sights()) == [(1, 15, 25), (3, 15, 36)]


def scanned(galaxy, system):
    planet = Planet.objects.create(galaxy=galaxy, system=system, position=5, planet_type="Gesteinsplanet")
    paste = Paste.objects.create(raw_text=f"{galaxy}:{system}")
    GeoScan.objects.create(planet=planet, paste=paste, reported_at=timezone.now(), planet_type="Gesteinsplanet")
    planet.refresh_latest()
    return planet


def test_filters(client, planet, member, make_user):
    other = make_user("anderer")
    planet(member, 3, 20)
    home = Planet.objects.create(galaxy=3, system=60, position=2)  # only known from the system view
    Occupation.objects.create(planet=home, owner=Player.objects.create(name="Anderer"), seen_at=timezone.now())
    for system in (22, 62, 90):
        scanned(3, system)
        target = Planet.objects.create(galaxy=3, system=system, position=7, planet_type="Gesteinsplanet")
        Occupation.objects.create(
            planet=target, owner=Player.objects.create(name=f"Ziel{system}"), seen_at=timezone.now()
        )
    client.force_login(member)

    def found(url, names, whom):
        body = client.get(reverse(url), {"visible": whom}).content.decode()
        return [name for name in names if name in body]

    scans, targets, open_ = (
        ["3:22:5", "3:62:5", "3:90:5"],
        ["Ziel22", "Ziel62", "Ziel90"],
        ["3:22:7", "3:62:7", "3:90:7"],
    )
    for url, names in (("scan_list", scans), ("player_list", targets), ("scan_unscanned", open_)):
        assert found(url, names, "me") == names[:1], url
        assert found(url, names, "alliance") == names[:2], url
        assert found(url, names, "") == names, url
    ctx = Context(user=other, site=SiteSettings.load(), base_url=lambda path: path)
    assert [p["coords"] for p in TOOLS["search_scans"].run(ctx, {"visible": "me"})["planets"]] == ["3:62:5"]
    assert TOOLS["solar_system"].run(ctx, {"galaxy": 3, "system": 22})["visible_to"] == ["mitglied"]


def test_nothing_visible_without_planets(member_client):
    scanned(3, 22)
    assert "3:22:5" not in member_client.get(reverse("scan_list"), {"visible": "me"}).content.decode()


def test_map_and_pages(client, planet, member, make_user):
    planet(member, 3, 5)
    planet(make_user("anderer"), 3, 14)
    SolarSystem.objects.create(galaxy=3, system=30, discovered=True)
    own = Planet.objects.create(galaxy=3, system=5, position=1)
    Occupation.objects.create(planet=own, owner=Player.objects.create(name="Mitglied"), seen_at=timezone.now())
    client.force_login(member)
    body = client.get(reverse("universe_overview") + "?ansicht=sicht").content.decode()
    assert "10 für dich sichtbar · 19 für die Allianz" in body
    assert "in Sichtweite von anderer, mitglied" in body
    assert "In Sichtweite von mitglied<" in client.get(reverse("system_detail", args=[3, 2])).content.decode()
    assert "Für kein Mitglied in Sichtweite" in client.get(reverse("system_detail", args=[3, 30])).content.decode()
    assert "3:1 bis 10" in client.get(reverse("member_planets")).content.decode()
