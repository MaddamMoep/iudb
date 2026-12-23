"""Transport calculator: transporters needed for an amount of resources."""

import pytest
from django.urls import reverse

from ingest.services import submit
from logistics.calculator import capacities, plan, transporters
from logistics.models import Order, OrderLine
from techtree.models import Resource, TechItem

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

SHIPYARD = "api_shipyard_2026-12-18.json"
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
    cargo, needs, mix = plan({"stahl": 12000, "chemie": 3000, "eis": 3000}, transporters())
    assert cargo == {"Klasse 1": 15000, "Klasse 2": 3000}
    by_name = {need.ship.name: need for need in needs}
    assert by_name[SYSTRANS].per_class == {"Klasse 1": 3, "Klasse 2": None}
    assert by_name[SYSTRANS].total is None and by_name[SYSTRANS].missing == ["Klasse 2"]
    # KIS-01 loads both classes at once: 2 for class 1, 3 for class 2
    assert by_name[KIS].total == 3
    assert needs[0].ship.name == KIS
    # three KIS-01 for both classes beat two KIS-01 plus two Lurch
    assert [(ship.name, count, loads) for ship, count, loads in mix] == [
        (KIS, 3, [("Klasse 1", 15000), ("Klasse 2", 3000)])
    ]
    # without the KIS-01: one type per class
    _, _, mix = plan({"stahl": 12000, "eis": 3000}, [shipyard[SYSTRANS], shipyard[LURCH]])
    assert [(ship.name, count) for ship, count, _ in mix] == [(SYSTRANS, 3), (LURCH, 2)]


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
    assert response.context["cargo"] == {"Klasse 1": 7000}
    assert 'value="7.000"' in response.content.decode()
    detail = member_client.get(order.get_absolute_url()).content.decode()
    assert f"?bestellung={order.pk}" in detail


def test_calculator_rejects_invalid_amounts(shipyard, member_client):
    response = member_client.get(reverse("transport_calculator"), {"stahl": "viel"})
    assert response.context["cargo"] == {}
    assert "keine ganze Zahl" in response.content.decode()
