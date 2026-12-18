"""Build orders of the shipyard ("Werft → Schiffe konstruieren", block "Bauaufträge") and its slots (JSON)."""

from datetime import timedelta

import pytest
from django.urls import reverse

from fleet.models import ShipOrder, ShipyardSnapshot, Yard, YardSnapshot
from ingest.parsers.api_json import ApiShipyardParser
from ingest.parsers.base import detect
from ingest.parsers.ship_info import ShipInfoParser
from ingest.parsers.shipyard import ShipyardParser, parse_orders, remaining_seconds
from ingest.services import process, submit
from techtree.models import TechItem

from .helpers import fixture_text

KIS = "shipyard_ship_2026-12-18.txt"  # one order: KIS-01 in production
SCOUT = "shipyard_ship_2026-12-13.txt"  # "Keine offenen Schiffbauaufträge."
REMAINING = 172670  # 1 T 23:57:50


def _without_opened_ship(name):
    """The shipyard page before a ship is opened: cut at the ship details."""
    text = fixture_text(name)
    return text[: text.index("Zurück zur Schiffsübersicht")]


@pytest.mark.parametrize(
    "text, seconds",
    [("1 T 23:57:50", REMAINING), ("00:05:00", 300), ("2 Tage 00:00:00", 172800), ("Wartend", None)],
)
def test_remaining_seconds(text, seconds):
    assert remaining_seconds(text) == seconds


def test_orders_of_the_shipyard_page():
    record = parse_orders(fixture_text(KIS))
    assert record.kind == "ship_orders" and record.warnings == []
    assert record.data == {
        "active_planet": "Homeworld",
        "running": 1,
        "waiting": 0,
        "orders": [
            {
                "number": 21,
                "ship": "KIS-01 (Systemkolonieschiff)",
                "planet": "Homeworld",
                "shipyard": "Kleine planetare Werft",
                "ships": [{"index": 1, "remaining_seconds": REMAINING}],
                "ordered": 1,
                "done": 0,
                "in_progress": 1,
                "waiting": 0,
            }
        ],
    }


def test_page_without_orders():
    record = parse_orders(fixture_text(SCOUT))
    assert record.data["orders"] == [] and record.warnings == []
    assert (record.data["running"], record.data["waiting"]) == (0, 0)


def test_opened_ship_page_brings_the_orders():
    kinds = [r.kind for r in ShipInfoParser().parse(fixture_text(KIS)).records]
    assert kinds == ["tech_item", "ship_orders"]


def test_shipyard_page_without_opened_ship_is_recognized():
    text = _without_opened_ship(KIS)
    assert detect(text).key == "shipyard"
    (record,) = ShipyardParser().parse(text).records
    assert record.data["orders"][0]["number"] == 21


def test_other_pages_are_not_shipyard():
    assert ShipyardParser().recognize(fixture_text("fleet_overview_2026-12-14.txt")) == 0.0


@pytest.mark.django_db
def test_orders_are_stored_and_shown(member, member_client):
    paste = submit(fixture_text(KIS), member).paste
    (order,) = ShipOrder.objects.filter(snapshot__user=member)
    assert (order.number, order.ship, order.planet_name, order.shipyard) == (
        21,
        "KIS-01 (Systemkolonieschiff)",
        "Homeworld",
        "Kleine planetare Werft",
    )
    assert (order.ordered, order.done, order.in_progress, order.waiting) == (1, 0, 1, 0)
    assert order.next_finish_at == order.last_finish_at == paste.submitted_at + timedelta(seconds=REMAINING)
    assert order.item is not None and order.item.name == "KIS-01 (Systemkolonieschiff)"
    assert any(entry["label"].startswith("Bauaufträge") and entry["status"] == "updated" for entry in paste.result)

    body = member_client.get(reverse("member_ships")).content.decode()
    assert "Bauaufträge in den Werften" in body and "#21" in body and "Kleine planetare Werft" in body


@pytest.mark.django_db
def test_newer_page_replaces_orders_and_older_does_not(member):
    old = submit(fixture_text(KIS), member).paste
    new = submit(fixture_text(SCOUT), member).paste
    assert new.submitted_at >= old.submitted_at
    assert not ShipOrder.objects.filter(snapshot__user=member).exists()
    assert ShipyardSnapshot.objects.get(user=member).paste == new

    # reparse of the older page must not bring back its order
    type(old).objects.filter(pk=old.pk).update(submitted_at=new.submitted_at - timedelta(hours=1))
    old.refresh_from_db()
    process(old)
    assert not ShipOrder.objects.filter(snapshot__user=member).exists()


@pytest.mark.django_db
def test_finished_orders_are_not_open(member):
    paste = submit(fixture_text(KIS), member).paste
    ShipOrder.objects.update(last_finish_at=paste.submitted_at - timedelta(minutes=1))
    assert not ShipOrder.objects.open().exists()


SHIPYARD_JSON = "api_shipyard_2026-12-18.json"  # one planet, one busy shipyard
SHIPYARD_JSON_EMPTY = "api_shipyard_2026-12-16.json"  # no shipyard


def test_shipyard_json_brings_the_slots():
    records = ApiShipyardParser().parse(fixture_text(SHIPYARD_JSON)).records
    (yards,) = [r for r in records if r.kind == "shipyard_slots"]
    assert yards.data == {
        "planets": [
            {
                "planet_id": 1,
                "name": "Homeworld",
                "yards": [{"type": "kleine_planetare_werft", "slots": 1, "occupied": 1, "available": 0}],
            }
        ]
    }


@pytest.mark.django_db
def test_slots_are_stored_and_shown(member, member_client):
    building = TechItem.objects.create(
        name="Kleine planetare Werft",
        slug="kleine-planetare-werft",
        kind=TechItem.Kind.BUILDING,
        game_id="kleine_planetare_werft",
    )
    submit(fixture_text(SHIPYARD_JSON), member)
    (yard,) = Yard.objects.filter(snapshot__user=member)
    assert (yard.planet_game_id, yard.planet_name, yard.yard_type, yard.building) == (
        1,
        "Homeworld",
        "kleine_planetare_werft",
        building,
    )
    assert (yard.slots, yard.occupied, yard.available) == (1, 1, 0)
    body = member_client.get(reverse("member_ships")).content.decode()
    assert "Werftplätze" in body and building.get_absolute_url() in body


@pytest.mark.django_db
def test_newer_json_without_shipyard_empties_the_slots_and_older_does_not_return(member):
    old = submit(fixture_text(SHIPYARD_JSON), member).paste
    new = submit(fixture_text(SHIPYARD_JSON_EMPTY), member).paste
    assert not Yard.objects.filter(snapshot__user=member).exists()
    type(old).objects.filter(pk=old.pk).update(submitted_at=new.submitted_at - timedelta(hours=1))
    old.refresh_from_db()
    process(old)
    assert not Yard.objects.filter(snapshot__user=member).exists()
    assert YardSnapshot.objects.get(user=member).paste == new


@pytest.mark.django_db
def test_slots_and_orders_do_not_block_each_other(member):
    """A text page pasted after the JSON keeps the slots; the JSON keeps the orders."""
    submit(fixture_text(SHIPYARD_JSON), member)
    submit(fixture_text(KIS), member)
    assert Yard.objects.filter(snapshot__user=member).count() == 1
    assert ShipOrder.objects.filter(snapshot__user=member).count() == 1
