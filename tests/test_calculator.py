"""Transport calculator: transporters needed for an amount of resources."""

from datetime import timedelta

import pytest
from django.urls import reverse

from fleet.models import ShipStock
from ingest.services import process, submit
from logistics.calculator import capacities, is_gift, plan, transporters
from logistics.models import Order, OrderLine
from techtree.models import Requirement, Resource, TechItem

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

SHIPYARD = "api_shipyard_2026-12-18.json"
FLEET = "api_fleet_2026-12-23.json"
SLEIGH = "Weihnachtsschlitten"
EISBAER = "Eisbär (Hyperraumtransporter Klasse 2)"
SYSTRANS = "Systrans (Systemtransporter Klasse 1)"
LURCH = "Lurch (Systemtransporter Klasse 2)"
KIS = "KIS-01 (Systemkolonieschiff)"
CRUX = "Crux (Systemtransporter Kolonisten)"


@pytest.fixture
def shipyard(member):
    """The ship catalogue of the real shipyard JSON: Crux, KIS-01, Lurch, Scout, Systrans."""
    assert submit(fixture_text(SHIPYARD), member).paste.status == "ok"
    return {ship.name: ship for ship in TechItem.objects.filter(kind=TechItem.Kind.SHIP)}


def test_capacities_from_the_shipyard_json(shipyard):
    assert capacities(shipyard[SYSTRANS]) == {"Klasse 1": 5000}
    assert capacities(shipyard[LURCH]) == {"Klasse 2": 2000}
    assert capacities(shipyard[KIS]) == {"Klasse 1": 10000, "Klasse 2": 1000, "Bevölkerung": 150}
    assert capacities(shipyard[CRUX]) == {"Bevölkerung": 500}
    assert capacities(shipyard["Scout"]) == {}
    assert [ship.name for ship in transporters()] == [CRUX, KIS, LURCH, SYSTRANS]


def test_plan_counts_each_cargo_class_apart(shipyard):
    # space: Stahl 2 and Chemie 3 per unit, Eis 1
    cargo, needs, mix = plan({"stahl": 12000, "chemie": 3000, "eis": 3000}, transporters())
    assert cargo == {"Klasse 1": 33000, "Klasse 2": 3000}
    by_name = {need.ship.name: need for need in needs}
    assert by_name[SYSTRANS].per_class == {"Klasse 1": 7, "Klasse 2": None}
    assert by_name[SYSTRANS].total is None and by_name[SYSTRANS].missing == ["Klasse 2"]
    # KIS-01 loads both classes at once: 4 for class 1, 3 for class 2
    assert by_name[KIS].total == 4
    assert needs[0].ship.name == KIS
    # four KIS-01 for both classes beat seven Systrans plus two Lurch
    assert [(ship.name, count, loads) for ship, count, loads in mix] == [
        (KIS, 4, [("Klasse 1", 33000), ("Klasse 2", 3000)])
    ]
    # without the KIS-01: one type per class
    _, _, mix = plan({"stahl": 12000, "eis": 3000}, [shipyard[SYSTRANS], shipyard[LURCH]])
    assert [(ship.name, count) for ship, count, _ in mix] == [(SYSTRANS, 5), (LURCH, 2)]


def test_space_per_unit_matches_the_fleet_dispatch(shipyard):
    """Maxima the game shows for one Systrans (5,000) and one Lurch (2,000)."""
    systrans, lurch = [shipyard[SYSTRANS]], [shipyard[LURCH]]
    for key, most in (("eisen", 5000), ("stahl", 2500), ("chemie", 1666), ("vv4a", 1250)):
        assert plan({key: most}, systrans)[1][0].total == 1
        assert plan({key: most + 1}, systrans)[1][0].total == 2
    for key, most in (("eis", 2000), ("energie", 2000), ("wasser", 1000)):
        assert plan({key: most}, lurch)[1][0].total == 1
        assert plan({key: most + 1}, lurch)[1][0].total == 2
    # the resources of a class share the hold: 1,000 Eisen leave room for 2,000 Stahl
    assert plan({"eisen": 1000, "stahl": 2000}, systrans)[1][0].total == 1
    assert plan({"eisen": 1000, "stahl": 2001}, systrans)[1][0].total == 2


def test_plan_takes_one_type_once_for_several_classes(shipyard):
    _, _, mix = plan({"eisen": 5000, "eis": 500, "bevoelkerung": 100}, transporters())
    # one KIS-01 loads all three; on a tie for class 1 the larger hold wins over the Systrans
    assert [(ship.name, count) for ship, count, _ in mix] == [(KIS, 1)]


def test_plan_names_a_class_no_ship_loads():
    _, needs, mix = plan({"eis": 100}, [])
    assert needs == [] and mix == [(None, None, [("Klasse 2", 100)])]


def test_calculator_page(shipyard, member_client):
    response = member_client.get(reverse("transport_calculator"), {"stahl": "12.000", "eis": "3000"})
    assert response.status_code == 200
    content = response.content.decode()
    assert "3 × " in content and "Lurch" in content
    assert "lädt nicht" in content


def test_calculator_page_without_input_lists_transporters(shipyard, member_client):
    response = member_client.get(reverse("transport_calculator"))
    assert response.context["mix"] == [] and len(response.context["needs"]) == 4


def test_calculator_takes_the_open_amounts_of_an_order(shipyard, member, member_client):
    order = Order.objects.create(requester=member, galaxy=3, system=42, position=3)
    OrderLine.objects.create(order=order, resource=Resource.for_name("Stahl"), quantity=7000)
    OrderLine.objects.create(order=order, ship=shipyard[LURCH], quantity=1)  # ships are not cargo
    response = member_client.get(reverse("transport_calculator"), {"bestellung": order.pk})
    assert response.context["cargo"] == {"Klasse 1": 14000}  # Stahl takes 2 per unit
    assert 'value="7.000"' in response.content.decode()
    detail = member_client.get(order.get_absolute_url()).content.decode()
    assert f"?bestellung={order.pk}" in detail


def test_calculator_rejects_invalid_amounts(shipyard, member_client):
    response = member_client.get(reverse("transport_calculator"), {"stahl": "viel"})
    assert response.context["cargo"] == {}
    assert "keine ganze Zahl" in response.content.decode()


# --- ships known from the fleet API only -------------------------------------------------------


@pytest.fixture
def fleet(shipyard, member):
    """The real fleet with a Weihnachtsschlitten; Eisbär is a placeholder its research unlocks."""
    research = TechItem.objects.create(name=EISBAER, slug="eisbar-research", game_id="eisbaer", kind="research")
    placeholder = TechItem.get_or_placeholder("eisbaer", TechItem.Kind.SHIP, "eisbaer")
    Requirement.objects.create(item=placeholder, requires=research, origin=research)
    return submit(fixture_text(FLEET), member).paste


def test_fleet_gives_the_capacity_of_ships_without_a_page(fleet, shipyard):
    ships = {ship.name: ship for ship in transporters()}
    assert capacities(ships[SLEIGH]) == {"Klasse 1": 20000, "Klasse 2": 10000}
    assert capacities(ships[EISBAER]) == {"Klasse 2": 10000}  # placeholder took the name of its research
    assert is_gift(ships[SLEIGH]) and not is_gift(ships[EISBAER]) and not is_gift(ships[SYSTRANS])
    assert ShipStock.objects.filter(name=SLEIGH, item=ships[SLEIGH]).exists()
    assert ShipStock.objects.filter(name=EISBAER, item=ships[EISBAER]).exists()


def test_newer_fleet_and_ship_page_win(fleet, shipyard):
    sleigh = TechItem.objects.get(name=SLEIGH)
    newer = {"seen_at": (fleet.submitted_at + timedelta(days=1)).isoformat(), "capacity": {"Klasse 1": 1}}
    sleigh.attributes = {"fleet_cargo": newer}
    sleigh.save()
    count = TechItem.objects.count()
    process(fleet)
    sleigh.refresh_from_db()
    assert sleigh.attributes["fleet_cargo"] == newer and TechItem.objects.count() == count
    sleigh.attributes["ship_tables"] = {"Ladekapazität": [["Klasse 1", 7]]}
    assert capacities(sleigh) == {"Klasse 1": 7}


def test_mix_leaves_out_gift_ships(fleet):
    _, needs, mix = plan({"eis": 30000}, transporters())
    assert SLEIGH in [need.ship.name for need in needs if need.total == 3]
    assert [(ship.name, count) for ship, count, _ in mix] == [(EISBAER, 3)]
    # unless nothing else loads the class
    _, _, mix = plan({"eis": 30000}, [TechItem.objects.get(name=SLEIGH)])
    assert [(ship.name, count) for ship, count, _ in mix] == [(SLEIGH, 3)]


def test_pages_show_the_gift_ship(fleet, member_client):
    content = member_client.get(reverse("transport_calculator"), {"eis": "30000"}).content.decode()
    assert SLEIGH in content and "(kein Bauweg bekannt)" in content
    content = member_client.get(TechItem.objects.get(name=SLEIGH).get_absolute_url()).content.decode()
    assert "laut Flotten-API" in content and "20.000" in content
