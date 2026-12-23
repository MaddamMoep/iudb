from django.shortcuts import render

from accounts.permissions import economy_required

from .models import FleetSnapshot, Flight, ShipOrder, Yard


@economy_required
def member_ships(request):
    """Ships of the active members (sum over their planets), their flights, shipyards and build orders."""
    snapshots = list(
        FleetSnapshot.objects.filter(user__is_active=True).select_related("user").prefetch_related("ships__item")
    )
    members = sorted({s.user for s in snapshots}, key=lambda u: u.username.lower())
    totals: dict[str, dict[int, int]] = {}
    items, scanners = {}, set()
    for snapshot in snapshots:
        for ship in snapshot.ships.all():
            row = totals.setdefault(ship.name, {})
            row[snapshot.user_id] = row.get(snapshot.user_id, 0) + ship.count
            items[ship.name] = items.get(ship.name) or ship.item
            if ship.item and ship.item.can_scan:
                scanners.add(ship.name)
    rows = [
        {
            "name": name,
            "item": items.get(name),
            "can_scan": name in scanners,
            "counts": [totals[name].get(m.pk) for m in members],
        }
        for name in sorted(totals, key=str.lower)
    ]
    flights = Flight.objects.active().filter(user__is_active=True).select_related("user")
    orders = ShipOrder.objects.open().filter(snapshot__user__is_active=True).select_related("snapshot__user", "item")
    context = {
        "members": members,
        "rows": rows,
        "snapshots": snapshots,
        "flights": flights,
        "orders": orders,
        "yards": Yard.objects.filter(snapshot__user__is_active=True).select_related("snapshot__user", "building"),
    }
    return render(request, "fleet/member_ships.html", context)
