"""Attack plans: waves with a time window, promised ships and what is known of the target."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from core.models import SiteSettings
from fleet import strike
from fleet.models import Flight, Strike, Wave, WavePledge
from scans.models import Planet
from techtree.models import MemberPlanet, PlanetBuilding, TechItem
from universe.models import Alliance, Occupation, Player

from .test_defense import SLED, stock

pytestmark = pytest.mark.django_db

SECONDS = 7798  # sled from 3:42:5 to 3:42:3


def plan(*hours, **values):
    entry = Strike.objects.create(**{"galaxy": 3, "system": 42, "position": 3, **values})
    for number, offset in enumerate(hours, start=1):
        arrival = timezone.now() + timedelta(hours=offset)
        Wave.objects.create(strike=entry, name=f"Welle {number}", arrival_at=arrival)
    return entry


def promise(client, wave, count, origin="3:42:5", ship=SLED):
    data = {"origin": origin, "ship": ship, "count": count}
    return client.post(reverse("wave_pledge_save", args=[wave.pk]), data, follow=True).content.decode()


def wave_data(hours=4, name="Bomber"):
    return {"name": name, "arrival_at": f"{timezone.localtime() + timedelta(hours=hours):%Y-%m-%dT%H:%M}"}


def fly(user, arrival_at, origin="3:42:5"):
    return Flight.objects.create(
        user=user,
        mission="Angriff",
        direction="Hinflug",
        origin=origin,
        galaxy=3,
        system=42,
        position=3,
        arrival_at=arrival_at,
        observed_at=timezone.now(),
        ships=[{"name": SLED, "count": 2}],
    )


def occupy(coords, owner):
    planet = Planet.objects.create(galaxy=coords[0], system=coords[1], position=coords[2])
    return Occupation.objects.create(planet=planet, owner=owner, seen_at=timezone.now())


def test_create_with_a_first_wave(member_client, member):
    url = reverse("strike_create")
    data = {"target": "3:42:3", "window_minutes": 15, "note": "", **wave_data()}
    assert "Zukunft" in member_client.post(url, {**data, **wave_data(-1)}).content.decode()
    assert "Koordinaten wie" in member_client.post(url, {**data, "target": "da"}).content.decode()
    assert not Strike.objects.exists()
    assert 'value="3:42:3"' in member_client.get(url, {"target": "3:42:3"}).content.decode()
    page = member_client.post(url, data, follow=True).content.decode()
    entry = Strike.objects.get()
    assert (entry.coords, entry.created_by, entry.waves.get().name) == ("3:42:3", member, "Bomber")
    assert "Bomber: Ankunft" in page and "keinem Mitglied" in page
    assert AuditEvent.objects.filter(action="strike.created").exists()
    assert "Gemeinsamer Angriff auf 3:42:3" in member_client.get(reverse("home")).content.decode()
    assert "3:42:3" in member_client.get(reverse("strike_list")).content.decode()


def test_departures_lie_within_the_window(member_client, member):
    stock(member, (3, 42, 5), **{SLED: 5})
    entry = plan(4, 8, window_minutes=20)
    first, second = entry.waves.all()
    promise(member_client, first, 3)
    page = member_client.get(entry.get_absolute_url())
    (state,) = page.context["waves"][0]["states"]
    assert state.departure == first.arrival_at - timedelta(seconds=SECONDS)
    assert state.first_departure == state.departure - timedelta(minutes=20)
    assert "müssen spätestens" in member_client.get(reverse("home")).content.decode()

    # the same ships cannot be promised to two waves
    assert "schon für eine andere Welle" in promise(member_client, second, 3)
    assert f"2 × {SLED}" in promise(member_client, second, 2)
    promise(member_client, first, 0)
    assert "nur 5" in promise(member_client, second, 6)
    assert WavePledge.objects.get().wave == second


@pytest.fixture
def other(make_user):
    return make_user("anderer")


def test_flights_are_checked_against_their_wave(member, other, member_client):
    entry = plan(4, 8)
    first, second = entry.waves.all()
    for wave, user in ((first, member), (second, member), (second, other)):
        WavePledge.objects.create(wave=wave, user=user, origin="3:42:5", ship=SLED, count=2)
    fly(member, first.arrival_at - timedelta(minutes=10))
    fly(other, second.arrival_at + timedelta(minutes=1))
    early = fly(member, second.arrival_at - timedelta(minutes=16))
    waves = member_client.get(entry.get_absolute_url()).context["waves"]
    assert [s.off for s in waves[0]["states"]] == [""] and waves[0]["states"][0].flight
    assert {s.pledge.user: s.off for s in waves[1]["states"]} == {member: "zu früh", other: "zu spät"}
    early.delete()
    waves = member_client.get(entry.get_absolute_url()).context["waves"]
    assert {s.pledge.user: s.flight is None for s in waves[1]["states"]} == {member: True, other: False}


def test_only_the_creator_and_managers_change_a_plan(member_client, other, admin_user):
    entry = plan(4, created_by=other)
    wave = entry.waves.get()
    for name, pk in (("strike_edit", entry.pk), ("strike_close", entry.pk), ("wave_add", entry.pk)):
        page = member_client.post(reverse(name, args=[pk]), wave_data(), follow=True).content.decode()
        assert "Nur den eigenen Plan" in page
    for name in ("wave_edit", "wave_delete"):
        member_client.post(reverse(name, args=[wave.pk]), wave_data(), follow=True)
    entry.refresh_from_db()
    assert entry.closed_at is None and entry.waves.get().name == "Welle 1"

    member_client.force_login(admin_user)
    admin_client = member_client
    admin_client.post(reverse("wave_add", args=[entry.pk]), wave_data(name="Transporter"))
    admin_client.post(reverse("wave_edit", args=[wave.pk]), wave_data(5, name="Sonden"))
    assert {w.name for w in entry.waves.all()} == {"Sonden", "Transporter"}
    data = {"target": "3:42:4", "window_minutes": 5, "note": "neu"}
    admin_client.post(reverse("strike_edit", args=[entry.pk]), data)
    admin_client.post(reverse("wave_delete", args=[wave.pk]))
    entry.refresh_from_db()
    assert (entry.coords, entry.window_minutes, entry.waves.count()) == ("3:42:4", 5, 1)
    admin_client.post(reverse("strike_close", args=[entry.pk]))
    assert not Strike.objects.open().exists()
    assert "nicht mehr offen" in promise(admin_client, entry.waves.get(), 1)


def test_pledges_belong_to_their_member(member_client, other):
    entry = plan(4)
    pledge = WavePledge.objects.create(wave=entry.waves.get(), user=other, origin="3:42:5", ship=SLED, count=1)
    url = reverse("wave_pledge_delete", args=[pledge.pk])
    assert "Nur die eigene Zusage" in member_client.post(url, follow=True).content.decode()
    assert WavePledge.objects.exists()


def test_open_until_the_last_wave(member_client):
    over, running, empty = plan(-3, -1), plan(-1, 2), plan()
    assert set(Strike.objects.open()) == {running, empty}
    response = member_client.get(reverse("strike_list"))
    assert list(response.context["past"]) == [over]
    assert {p.pk: p.wave_count for p in response.context["current"]} == {running.pk: 2, empty.pk: 0}


def test_guests_never_see_plans(client, guest):
    SiteSettings.objects.update_or_create(pk=1, defaults={"guests_see_economy": True})
    client.force_login(guest)
    entry = plan(4)
    for url in (reverse("strike_list"), entry.get_absolute_url(), reverse("strike_create")):
        assert client.get(url).status_code in (302, 403)
    assert "Gemeinsamer Angriff" not in client.get(reverse("home")).content.decode()


def test_what_is_known_of_the_target(member_client, member):
    SiteSettings.objects.update_or_create(pk=1, defaults={"alliance_tag": "WIR"})
    enemies = Alliance.objects.create(tag="DIE", status="nap")
    owner = Player.objects.create(name="SpielerA", alliance=enemies)
    mate = Player.objects.create(name="SpielerB", alliance=enemies)
    occupy((3, 42, 3), owner)
    occupy((5, 1, 1), owner)
    occupy((3, 50, 1), mate)
    occupy((3, 60, 1), mate)
    entry = plan(4)
    small, large = (
        TechItem.objects.create(name=name, slug=name.lower(), kind="building", effects=[f"sol sichtweite: {reach}"])
        for name, reach in (("Sternwarte", 4), ("Teleskop", 9))
    )
    home = MemberPlanet.objects.create(user=member, game_id=1, name="Heim", galaxy=3, system=51, position=1)

    info = strike.target_info(entry)
    assert (info.diplomacy, info.friendly, info.watchers) == ("nap", True, [])
    assert [o.planet.coords for o in info.owner_planets] == ["5:1:1"]
    assert [o.planet.coords for o in info.alliance_planets] == ["3:50:1"]
    assert [s.system for s in info.in_their_sight] == [51]
    (lookout,) = info.lookouts
    assert lookout.missing == 4
    assert [(o.building, o.needed, o.total) for o in lookout.options] == [(small, 1, 1), (large, 1, 1)]
    page = member_client.get(entry.get_absolute_url()).content.decode()
    assert "?ziel=sternwarte&amp;anzahl=1" in page and "Nichtangriffspakt" in page

    # further away: what stands there already counts for the plan and for the limit of the game
    home.system = 60
    home.save()
    built = PlanetBuilding.objects.create(planet=home, item=small, game_id="s", name="Sternwarte", count=1, active=0)
    (lookout,) = strike.target_info(entry).lookouts
    assert [(o.building, o.needed, o.total) for o in lookout.options] == [(small, 4, 5), (large, 2, 2)]
    small.attributes = {"limit": 4, "limit_scope": "Planet"}
    small.save()
    large.attributes = {"colony_types": "Kampfbasis"}
    large.save()
    assert strike.target_info(entry).lookouts[0].options == []
    built.active = built.count = 4
    built.save()
    info = strike.target_info(entry)
    assert info.watchers == [member] and info.lookouts == []
