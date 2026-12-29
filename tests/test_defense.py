"""Joint defense: attacks and drills entered by hand, with promised ships."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from core.models import SiteSettings
from fleet.models import Attack, FleetSnapshot, Flight, Pledge, ShipStock
from mcp.tools import TOOLS, Context

pytestmark = pytest.mark.django_db

SLED = "Weihnachtsschlitten"  # speed known without a ship page


def stock(user, coords, **ships):
    galaxy, system, position = coords
    snapshot = FleetSnapshot.objects.create(
        user=user, galaxy=galaxy, system=system, position=position, observed_at=timezone.now()
    )
    for name, count in ships.items():
        ShipStock.objects.create(snapshot=snapshot, name=name, count=count)


def attack(hours=4, **values):
    arrival = timezone.now() + timedelta(hours=hours)
    return Attack.objects.create(**{"galaxy": 3, "system": 42, "position": 3, "arrival_at": arrival, **values})


def promise(client, entry, count, origin="3:42:5", ship=SLED):
    data = {"origin": origin, "ship": ship, "count": count}
    return client.post(reverse("pledge_save", args=[entry.pk]), data, follow=True).content.decode()


def form(hours=4, **values):
    arrival = timezone.localtime() + timedelta(hours=hours)
    return {"target": "3:42:3", "arrival_at": f"{arrival:%Y-%m-%dT%H:%M}", "attacker": "", "note": "", **values}


def test_create_a_drill(member_client, member):
    url = reverse("attack_create")
    assert "Zukunft" in member_client.post(url, form(hours=-1)).content.decode()
    assert "Koordinaten wie" in member_client.post(url, form(target="da")).content.decode()
    page = member_client.post(url, form(is_drill="on"), follow=True).content.decode()
    entry = Attack.objects.get()
    assert (entry.coords, entry.is_drill, entry.created_by) == ("3:42:3", True, member)
    assert "Das ist eine Übung" in page
    assert AuditEvent.objects.filter(action="attack.created").exists()
    home = member_client.get(reverse("home")).content.decode()
    assert "Übung: gedachter Angriff" in home and "⚠ Angriff" not in home

    # the same planet and time once more leads to the known entry, a real attack is another one
    assert "schon eingetragen" in member_client.post(url, form(is_drill="on"), follow=True).content.decode()
    member_client.post(url, form())
    assert Attack.objects.count() == 2
    assert "⚠ Angriff" in member_client.get(reverse("home")).content.decode()


def test_the_form_takes_over_an_incoming_fleet(member_client):
    query = {"target": "3:42:3", "arrival_at": "2026-12-30T18:42", "attacker": "SpielerB"}
    page = member_client.get(reverse("attack_create"), query).content.decode()
    assert all(value in page for value in query.values())


def test_promise_change_and_take_back(member_client, member):
    stock(member, (3, 42, 5), **{SLED: 5, "Lionheart": 2})
    entry = attack()
    assert "nur 5" in promise(member_client, entry, 6)
    assert "steht laut iudb nicht" in promise(member_client, entry, 1, origin="3:42:9")
    assert "Anzahl ab 0" in promise(member_client, entry, -1)
    assert not Pledge.objects.exists()

    promise(member_client, entry, 3)
    page = promise(member_client, entry, 4)
    assert Pledge.objects.get().count == 4 and f"4 × {SLED}" in page
    response = member_client.get(entry.get_absolute_url())
    (state,) = response.context["states"]
    assert state.departure == entry.arrival_at - timedelta(seconds=7798)
    assert "müssen spätestens" in member_client.get(reverse("home")).content.decode()

    promise(member_client, entry, 1, ship="Lionheart")  # speed unknown: allowed, shown last
    states = member_client.get(entry.get_absolute_url()).context["states"]
    assert [s.departure is None for s in states] == [False, True]
    promise(member_client, entry, 0)
    assert Pledge.objects.get().ship == "Lionheart"


def test_ships_that_come_too_late(member_client, member):
    stock(member, (3, 42, 5), **{SLED: 5})
    entry = attack(hours=1)
    assert "zu spät" in promise(member_client, entry, 1)
    assert not Pledge.objects.exists()


def test_a_flight_under_way_is_recognised(member_client, member):
    stock(member, (3, 42, 5), **{SLED: 5})
    entry = attack()
    promise(member_client, entry, 2)
    Flight.objects.create(
        user=member,
        mission="Transport",
        direction="Hinflug",
        origin="3:42:5",
        galaxy=3,
        system=42,
        position=3,
        arrival_at=timezone.now() + timedelta(hours=2),
        ships=[{"name": SLED, "count": 2}],
        observed_at=timezone.now(),
    )
    page = member_client.get(entry.get_absolute_url()).content.decode()
    assert "unterwegs, an" in page and "Flüge der Mitglieder zum Ziel" in page
    home = member_client.get(reverse("home")).content.decode()
    assert "müssen spätestens" not in home and "Du hast Schiffe zugesagt" in home


def test_only_the_author_or_a_manager_changes_it(client, member, admin_user, make_user):
    stock(member, (3, 42, 5), **{SLED: 5})
    entry = attack(created_by=member)
    client.force_login(member)
    promise(client, entry, 2)
    pledge = Pledge.objects.get()

    client.force_login(make_user("anderer"))
    client.post(reverse("attack_close", args=[entry.pk]))
    client.post(reverse("attack_edit", args=[entry.pk]), form(target="3:42:4"))
    client.post(reverse("pledge_delete", args=[pledge.pk]))
    entry.refresh_from_db()
    assert entry.is_open and entry.coords == "3:42:3" and Pledge.objects.exists()

    client.force_login(admin_user)
    client.post(reverse("attack_edit", args=[entry.pk]), form(hours=6, target="3:42:4"))
    entry.refresh_from_db()
    assert entry.coords == "3:42:4" and entry.created_by == member
    client.post(reverse("pledge_delete", args=[pledge.pk]))
    assert not Pledge.objects.exists()
    client.post(reverse("attack_close", args=[entry.pk]))
    entry.refresh_from_db()
    assert not entry.is_open
    client.force_login(member)
    assert "nicht mehr offen" in promise(client, entry, 1)
    assert "Angriff" not in client.get(reverse("home")).content.decode()
    assert "beendet" in client.get(reverse("attack_list")).content.decode()


def test_guests(client, guest):
    entry = attack()
    client.force_login(guest)
    assert client.get(reverse("attack_list")).status_code == 403
    site = SiteSettings.load()
    site.guests_see_economy = True
    site.save()
    assert client.get(entry.get_absolute_url()).status_code == 200
    assert client.get(reverse("attack_create")).status_code == 403
    assert client.post(reverse("pledge_save", args=[entry.pk]), {}).status_code == 403


def test_mcp(member_client, member):
    stock(member, (3, 42, 5), **{SLED: 5})
    entry = attack(is_drill=True)
    promise(member_client, entry, 2)
    ctx = Context(user=member, site=SiteSettings.load(), base_url=str)
    (plan,) = TOOLS["defense_plans"].run(ctx, {})["plans"]
    assert plan["drill"] and plan["target"] == "3:42:3"
    assert plan["pledges"][0]["count"] == 2 and plan["pledges"][0]["leave_by"]


def test_helpers_are_sorted_by_departure(member_client, member, make_user):
    stock(make_user("nah"), (3, 42, 4), **{SLED: 1, "Lionheart": 1})
    stock(member, (3, 42, 9), **{SLED: 1})
    stock(make_user("fern"), (3, 90, 9), **{SLED: 1})
    entry = attack(is_drill=True)
    rows = member_client.get(entry.get_absolute_url()).context["rows"]
    assert [r.snapshot.user.username for r in rows] == ["mitglied", "nah", "nah", "fern"]
    assert rows[2].ship == "Lionheart" and rows[3].too_late
    promise(member_client, entry, 1, origin="3:42:9")
    assert "müssten spätestens" in member_client.get(reverse("home")).content.decode()
