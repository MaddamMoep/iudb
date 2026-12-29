"""Deliveries on their way: transports and ship transfers from the members' active flights.

Only shown. A flight never counts as a delivery of an order: the transport report books it after
the arrival (``logistics/handlers.py``), or the supplier enters it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fleet.models import Flight
from techtree.models import MemberPlanet
from universe.models import Occupation


@dataclass
class Shipment:
    flight: Flight
    receiver: str = ""  # name of the target planet's owner, "" if unknown
    receiver_url: str = ""
    orders: list = field(default_factory=list)  # open orders at the target that ask for something on board

    @property
    def coords(self) -> tuple[int, int, int]:
        return self.flight.galaxy, self.flight.system, self.flight.position

    @property
    def is_internal(self) -> bool:
        """Between planets of the same member."""
        return bool(self.receiver) and self.receiver.casefold() == self.flight.user.username.casefold()

    @property
    def content(self) -> dict[str, int]:
        """What stays at the target: name (casefolded) -> amount. The transporters fly back."""
        amounts: dict[str, int] = {}
        for entry in self.flight.cargo or []:
            name = entry["resource"].casefold()
            amounts[name] = amounts.get(name, 0) + entry["amount"]
        if self.flight.hands_over_ships:
            for ship in self.flight.ships:
                name = str(ship.get("name")).casefold()
                amounts[name] = amounts.get(name, 0) + (ship.get("count") or 0)
        return amounts

    def amount_for(self, line) -> int:
        """How much of an order line is on board."""
        return self.content.get(str(line.item).casefold(), 0)


def _receivers(coords: set[tuple]) -> dict[tuple, tuple[str, str]]:
    """Target -> (name, url) of its owner: from the system view, else from a member's own planets."""
    where = {
        "galaxy__in": {c[0] for c in coords},
        "system__in": {c[1] for c in coords},
        "position__in": {c[2] for c in coords},
    }
    found = {}
    for planet in MemberPlanet.objects.filter(**where).select_related("user"):
        found[planet.galaxy, planet.system, planet.position] = (planet.user.username, "")
    seen = Occupation.objects.filter(**{f"planet__{key}": value for key, value in where.items()})
    for occupation in seen.filter(owner__isnull=False).select_related("planet", "owner"):
        planet, owner = occupation.planet, occupation.owner
        found[planet.galaxy, planet.system, planet.position] = (owner.name, owner.get_absolute_url())
    return found


def shipments(orders=()) -> list[Shipment]:
    """Deliveries of active members on their way, soonest first.

    ``orders`` are open orders with their lines; each shipment gets those it brings something for."""
    flights = Flight.objects.active().deliveries().filter(user__is_active=True).select_related("user")
    found = [Shipment(flight) for flight in flights]
    if not found:
        return []
    receivers = _receivers({s.coords for s in found})
    by_target: dict[tuple, list] = {}
    for order in orders:
        by_target.setdefault((order.galaxy, order.system, order.position), []).append(order)
    for shipment in found:
        shipment.receiver, shipment.receiver_url = receivers.get(shipment.coords, ("", ""))
        shipment.orders = [
            order
            for order in by_target.get(shipment.coords, [])
            if any(shipment.amount_for(line) for line in order.lines.all())
        ]
    return found


def shipments_by_order(orders) -> dict[int, list[Shipment]]:
    """Order id -> the shipments that bring something for it."""
    result: dict[int, list[Shipment]] = {}
    for shipment in shipments(orders):
        for order in shipment.orders:
            result.setdefault(order.pk, []).append(shipment)
    return result
