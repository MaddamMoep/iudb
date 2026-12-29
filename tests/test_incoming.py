"""Deliveries on their way: cargo of the members' flights, page "Unterwegs" and open orders."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from fleet.models import Flight
from ingest.services import submit
from logistics.incoming import shipments
from logistics.models import Delivery, Order, OrderLine
from scans.models import Planet
from techtree.models import Resource, TechItem
from universe.models import Occupation, Player

from .helpers import fixture_text

pytestmark = pytest.mark.django_db
ENERGY = [{"resource": "Energie", "amount": 5000}]


def fly(user, target=(3, 41, 8), **values):
    galaxy, system, position = target
    defaults = {
        "mission": "Transport",
        "direction": "Hinflug",
        "origin": "3:42:3",
        "arrival_at": timezone.now() + timedelta(hours=2),
        "observed_at": timezone.now(),
        "ships": [{"name": "Weihnachtsschlitten", "count": 1}],
        "cargo": ENERGY,
    }
    return Flight.objects.create(user=user, galaxy=galaxy, system=system, position=position, **{**defaults, **values})


def own(name, target=(3, 41, 8)):
    planet = Planet.objects.create(galaxy=target[0], system=target[1], position=target[2])
    Occupation.objects.create(planet=planet, owner=Player.by_name(name), seen_at=timezone.now())


def order_for(user, target=(3, 41, 8), **lines):
    order = Order.objects.create(requester=user, galaxy=target[0], system=target[1], position=target[2])
    for name, quantity in lines.items():
        OrderLine.objects.create(order=order, resource=Resource.for_name(name), quantity=quantity)
    return order


def test_real_flights_show_what_is_on_its_way(member):
    submit(fixture_text("api_flights_outbound_2026-12-23.json"), member)
    Flight.objects.update(arrival_at=timezone.now() + timedelta(hours=1))
    (shipment,) = shipments()  # neither the surveys nor the transport flying back
    assert shipment.flight.cargo == ENERGY and shipment.flight.target == "3:41:8"
    submit(fixture_text("api_flights_scanning_2026-12-23.json"), member)
    Flight.objects.update(arrival_at=timezone.now() + timedelta(minutes=3))
    (shipment,) = shipments()
    assert shipment.flight.direction == "Entlädt"


def test_incoming_page(client, member, make_user):
    sender = make_user("sender")
    own("Mitglied")
    fly(sender)
    fly(member, target=(3, 41, 8), cargo=None)
    fly(sender, target=(9, 9, 9), cargo=[])
    fly(sender, arrival_at=timezone.now() - timedelta(minutes=1))  # arrived
    order = order_for(member, Energie=8000)
    client.force_login(member)
    body = client.get(reverse("incoming_list")).content.decode()
    assert "5.000 Energie" in body and f'href="{order.get_absolute_url()}"' in body
    assert "eigener Planet" in body and "Ladung unbekannt" in body and "leer" in body and "unbekannt</span>" in body
    assert len(client.get(reverse("incoming_list")).context["shipments"]) == 3
    assert len(client.get(reverse("incoming_list"), {"nur": "an-mich"}).context["shipments"]) == 2
    assert len(client.get(reverse("incoming_list"), {"nur": "von-mir"}).context["shipments"]) == 1


def test_order_shows_what_is_on_its_way(client, member, make_user):
    order = order_for(member, Energie=8000, Eisen=100)
    fly(make_user("sender"))
    fly(make_user("zweiter"), cargo=[{"resource": "Stahl", "amount": 10}])  # not ordered
    client.force_login(member)
    response = client.get(order.get_absolute_url())
    assert {str(line.item): line.under_way for line in response.context["lines"]} == {"Energie": 5000, "Eisen": 0}
    assert "sender: 5.000 Energie" in " ".join(response.content.decode().split())
    assert "1 unterwegs" in client.get(reverse("order_list")).content.decode()
    # only shown, never booked
    assert not Delivery.objects.exists()
    Order.objects.update(status="done")
    assert client.get(order.get_absolute_url()).context["shipments"] == []


def test_ship_transfer_brings_ships_not_transporters(client, member, make_user):
    lurch = TechItem.objects.create(name="Lurch", slug="lurch", kind="ship")
    order = Order.objects.create(requester=member, galaxy=3, system=41, position=8)
    OrderLine.objects.create(order=order, ship=lurch, quantity=3)
    sender, ships = make_user("sender"), [{"name": "Lurch", "count": 2}]
    fly(sender, ships=ships)  # a transport: its ships fly back
    fly(sender, ships=ships, mission="Schiffsübergabe", cargo=[])
    client.force_login(member)
    response = client.get(order.get_absolute_url())
    assert response.context["lines"][0].under_way == 2 and "2 × Lurch" in response.content.decode()


def test_guests_do_not_see_flights(client, guest, member):
    order = order_for(member, Energie=8000)
    fly(member)
    client.force_login(guest)
    assert client.get(reverse("incoming_list")).status_code == 403
    for url in (order.get_absolute_url(), reverse("order_list")):
        body = client.get(url).content.decode()
        assert "nterwegs" not in body
