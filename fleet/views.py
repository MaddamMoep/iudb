from datetime import timedelta

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import economy_required, submit_required

from . import defense
from .forms import AttackForm, PledgeForm, ReachForm
from .incoming import incoming
from .models import Attack, FleetSnapshot, Flight, PlanetWatch, Pledge, ShipOrder, Yard
from .reach import reach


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


@economy_required
def incoming_fleets(request):
    """Foreign fleets on their way to the members' planets, and how early each planet sees them."""
    context = {
        "fleets": incoming(timezone.now()),
        "watches": PlanetWatch.objects.filter(user__is_active=True).select_related("user"),
    }
    return render(request, "fleet/incoming_fleets.html", context)


@economy_required
def who_can_reach(request):
    """Which ships of the members can be at a planet by when."""
    form = ReachForm(request.GET or None)
    context = {"form": form}
    if form.is_valid():
        target, arrive_by = form.cleaned_data["target"], form.cleaned_data["arrive_by"]
        context |= {
            "target": ":".join(map(str, target)),
            "arrive_by": arrive_by,
            "rows": reach(target, timezone.now(), arrive_by),
        }
    return render(request, "fleet/reach.html", context)


# --- joint defense -----------------------------------------------------------------------------

SAME_ATTACK = timedelta(minutes=5)  # two entries this close for one planet are the same attack


def _may_change(user, attack) -> bool:
    return user.can_submit and (attack.created_by_id == user.pk or user.can_manage_members)


@economy_required
def attack_list(request):
    """ "Abwehr": attacks and drills the members prepare for."""
    attacks = Attack.objects.select_related("created_by").annotate(pledge_count=Count("pledges"))
    current = attacks.open()
    past = attacks.exclude(pk__in=current.values("pk")).order_by("-arrival_at")[:20]
    return render(request, "fleet/attack_list.html", {"current": current, "past": past})


@submit_required
@economy_required
def attack_create(request):
    initial = {name: request.GET[name] for name in ("target", "arrival_at", "attacker") if name in request.GET}
    form = AttackForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        attack = form.save(commit=False)
        known = (
            Attack.objects.open()
            .filter(
                galaxy=attack.galaxy,
                system=attack.system,
                position=attack.position,
                is_drill=attack.is_drill,
                arrival_at__range=(attack.arrival_at - SAME_ATTACK, attack.arrival_at + SAME_ATTACK),
            )
            .first()
        )
        if known is not None:
            messages.info(request, "Dieser Angriff ist schon eingetragen.")
            return redirect(known)
        attack.created_by = request.user
        attack.save()
        AuditEvent.log(request, "attack.created", f"{attack.kind} auf {attack.coords} eingetragen")
        messages.success(request, f"{attack.kind} eingetragen. Alle Mitglieder sehen es auf der Startseite.")
        return redirect(attack)
    return render(request, "fleet/attack_form.html", {"form": form})


@submit_required
@economy_required
def attack_edit(request, pk):
    attack = get_object_or_404(Attack, pk=pk)
    if not _may_change(request.user, attack):
        messages.error(request, "Nur den eigenen Eintrag oder als Admin, HP oder HC.")
        return redirect(attack)
    if attack.closed_at:
        messages.error(request, "Der Eintrag ist schon beendet.")
        return redirect(attack)
    form = AttackForm(request.POST or None, instance=attack)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(request, "attack.edited", f"{attack.kind} auf {attack.coords} geändert")
        messages.success(request, "Gespeichert. Die Startzeiten der Zusagen sind neu berechnet.")
        return redirect(attack)
    return render(request, "fleet/attack_form.html", {"form": form, "attack": attack})


@economy_required
def attack_detail(request, pk):
    attack = get_object_or_404(Attack.objects.select_related("created_by"), pk=pk)
    now = timezone.now()
    flights = defense.flights_to(attack)
    states = defense.pledge_states(attack, flights)
    context = {
        "attack": attack,
        "now": now,
        "states": states,
        "totals": defense.totals(states),
        "flights": flights,
        "rows": defense.helpers(attack, now) if attack.is_open else [],
        "may_change": _may_change(request.user, attack),
    }
    return render(request, "fleet/attack_detail.html", context)


@require_POST
@submit_required
@economy_required
def attack_close(request, pk):
    attack = get_object_or_404(Attack, pk=pk)
    if not _may_change(request.user, attack):
        messages.error(request, "Nur den eigenen Eintrag oder als Admin, HP oder HC.")
    elif attack.closed_at is None:
        attack.closed_at = timezone.now()
        attack.save(update_fields=["closed_at"])
        AuditEvent.log(request, "attack.closed", f"{attack.kind} auf {attack.coords} beendet")
        messages.success(request, f"{attack.kind} beendet.")
    return redirect(attack)


@require_POST
@submit_required
@economy_required
def pledge_save(request, pk):
    """Promise own ships from one planet; 0 takes the promise back."""
    attack = get_object_or_404(Attack, pk=pk)
    form = PledgeForm(request.POST)
    if not attack.is_open:
        messages.error(request, "Der Eintrag ist nicht mehr offen.")
    elif not form.is_valid():
        messages.error(request, "Bitte eine Anzahl ab 0 angeben.")
    else:
        data = form.cleaned_data
        error = defense.pledge(attack, request.user, data["origin"], data["ship"], data["count"], timezone.now())
        if error:
            messages.error(request, error)
        elif data["count"]:
            messages.success(request, f"Zugesagt: {data['count']} × {data['ship']} von {data['origin']}.")
        else:
            messages.success(request, "Zusage zurückgenommen.")
    return redirect(attack)


@require_POST
@submit_required
@economy_required
def pledge_delete(request, pk):
    pledge = get_object_or_404(Pledge.objects.select_related("attack"), pk=pk)
    attack = pledge.attack
    if pledge.user_id != request.user.pk and not request.user.can_manage_members:
        messages.error(request, "Nur die eigene Zusage oder als Admin, HP oder HC.")
    elif not attack.is_open:
        messages.error(request, "Der Eintrag ist nicht mehr offen.")
    else:
        pledge.delete()
        messages.success(request, "Zusage zurückgenommen.")
    return redirect(attack)
