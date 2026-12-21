from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Prefetch, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import economy_required, submit_required
from core.models import SiteSettings
from ingest.parsers.util import parse_coords
from techtree.models import Cost, Resource

from .forms import ClaimForm, DeliveryForm, OfferFilterForm, OfferForm, OrderFilterForm, OrderForm
from .handlers import book_on_order, line_key, open_orders_for, unassigned
from .models import Delivery, Offer, OfferClaim, OfferLine, Order, OrderLine, Transfer, TransferItem, TransferShip

TRANSFER_PERIODS = [("7", "7 Tage"), ("30", "30 Tage"), ("90", "90 Tage"), ("all", "alle")]


def _lines_prefetch():
    return Prefetch("lines", queryset=OrderLine.objects.with_delivered().select_related("resource", "ship"))


def order_list(request):
    form = OrderFilterForm(request.GET or None)
    status, mine = "open", False
    if form.is_valid():
        status = form.cleaned_data["status"] or "open"
        mine = form.cleaned_data["mine"]
    orders = Order.objects.select_related("requester").prefetch_related(_lines_prefetch())
    if status != "all":
        orders = orders.filter(status=status)
    if status != "open":
        orders = orders.order_by("-created_at")
    if mine:
        orders = orders.filter(requester=request.user)
    page = Paginator(orders, 50).get_page(request.GET.get("page"))
    context = {"form": form, "page": page, "status": status, "mine": mine}
    return render(request, "logistics/order_list.html", context)


@submit_required
def order_create(request):
    initial = {}
    home = parse_coords(request.user.home_planet)
    if home:
        initial["target"] = "{}:{}:{}".format(*home)
    form = OrderForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        galaxy, system, position = form.cleaned_data["target"]
        with transaction.atomic():
            order = Order.objects.create(
                requester=request.user,
                galaxy=galaxy,
                system=system,
                position=position,
                priority=form.cleaned_data["priority"],
                purpose=form.cleaned_data["purpose"],
                note=form.cleaned_data["note"],
            )
            if form.cleaned_data["repeat_days"]:
                order.set_repeat(form.cleaned_data["repeat_days"])
                order.save(update_fields=["repeat_days", "next_repeat_at"])
            OrderLine.objects.bulk_create(
                OrderLine(order=order, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in form.items()
            )
        AuditEvent.log(request, "order.created", f"Bestellung #{order.pk} an {order.coords}")
        messages.success(request, f"Bestellung #{order.pk} angelegt.")
        return redirect(order)
    return render(request, "logistics/order_form.html", {"form": form})


@submit_required
def order_edit(request, pk):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin, HP oder HC.")
        return redirect(order)
    if not order.is_open:
        messages.error(request, "Nur offene Bestellungen lassen sich bearbeiten. Öffne sie vorher wieder.")
        return redirect(order)
    lines = list(OrderLine.objects.with_delivered().filter(order=order))
    initial = {
        "target": order.coords,
        "priority": order.priority,
        "purpose": order.purpose,
        "note": order.note,
        "repeat_days": order.repeat_days if order.is_repeating else None,
    }
    form = OrderForm(request.POST or None, initial=initial, lines=lines)
    if request.method == "POST" and form.is_valid():
        order.galaxy, order.system, order.position = form.cleaned_data["target"]
        order.priority = form.cleaned_data["priority"]
        order.purpose = form.cleaned_data["purpose"]
        order.note = form.cleaned_data["note"]
        order.set_repeat(form.cleaned_data["repeat_days"])
        wanted = {(r.pk if r else None, s.pk if s else None): (r, s, q) for r, s, q in form.items()}
        with transaction.atomic():
            order.save(
                update_fields=[
                    "galaxy",
                    "system",
                    "position",
                    "priority",
                    "purpose",
                    "note",
                    "repeat_days",
                    "next_repeat_at",
                ]
            )
            for line in lines:
                key = (line.resource_id, line.ship_id)
                if key not in wanted:
                    line.delete()  # the form only allows this for lines without deliveries
                    continue
                quantity = wanted.pop(key)[2]
                if line.quantity != quantity:
                    line.quantity = quantity
                    line.save(update_fields=["quantity"])
            OrderLine.objects.bulk_create(
                OrderLine(order=order, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in wanted.values()
            )
            order.refresh_status()
        AuditEvent.log(request, "order.edited", f"Bestellung #{order.pk} von {order.requester} bearbeitet")
        messages.success(request, f"Bestellung #{order.pk} gespeichert.")
        if order.status == Order.Status.DONE:
            messages.success(request, f"Bestellung #{order.pk} ist damit vollständig geliefert.")
        return redirect(order)
    return render(request, "logistics/order_form.html", {"form": form, "order": order})


def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related("requester", "closed_by", "repeated_from").prefetch_related(_lines_prefetch()),
        pk=pk,
    )
    lines = list(order.lines.all())
    deliveries = Delivery.objects.filter(line__order=order).select_related("supplier", "line__resource", "line__ship")
    context = {
        "order": order,
        "lines": lines,
        "deliveries": deliveries,
        "delivery_form": DeliveryForm(lines=lines) if order.is_open and request.user.can_submit else None,
        "can_close": order.can_close(request.user),
    }
    return render(request, "logistics/order_detail.html", context)


@require_POST
@submit_required
def delivery_create(request, pk):
    with transaction.atomic():
        # lock the order so two deliveries cannot exceed the open quantity together
        order = get_object_or_404(Order.objects.select_for_update(), pk=pk)
        if not order.is_open:
            messages.error(request, "Die Bestellung ist nicht mehr offen.")
            return redirect(order)
        lines = list(OrderLine.objects.with_delivered().filter(order=order).select_related("resource", "ship"))
        form = DeliveryForm(request.POST, lines=lines)
        if not form.is_valid():
            for error in form.non_field_errors():
                messages.error(request, error)
            for name, errors in form.errors.items():
                if name != "__all__":
                    messages.error(request, f"{form.fields[name].label}: {' '.join(errors)}")
            return redirect(order)
        items = form.items()
        Delivery.objects.bulk_create(
            Delivery(line=line, supplier=request.user, quantity=quantity) for line, quantity in items
        )
        order.refresh_status()
    summary = ", ".join(f"{quantity} {line.item}" for line, quantity in items)
    AuditEvent.log(request, "order.delivery", f"Lieferung zu Bestellung #{order.pk}: {summary}")
    messages.success(request, f"Lieferung eingetragen: {summary}.")
    if order.status == Order.Status.DONE:
        messages.success(request, f"Bestellung #{order.pk} ist vollständig geliefert.")
    return redirect(order)


@require_POST
@submit_required
def delivery_delete(request, pk):
    delivery = get_object_or_404(Delivery.objects.select_related("line__order", "line__resource", "line__ship"), pk=pk)
    order = delivery.line.order
    if not delivery.can_delete(request.user):
        messages.error(
            request, "Nur eigene Lieferungen, als Besteller die aus Transportberichten, oder als Admin, HP oder HC."
        )
        return redirect(order)
    if order.status == Order.Status.CANCELLED:
        messages.error(request, "Die Bestellung ist storniert.")
        return redirect(order)
    text = str(delivery)
    with transaction.atomic():
        delivery.delete()
        order.refresh_status()
    AuditEvent.log(request, "order.delivery_deleted", f"Lieferung zu Bestellung #{order.pk} gelöscht: {text}")
    messages.success(request, "Lieferung gelöscht.")
    return redirect(order)


def _close(request, pk, status, verb):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin, HP oder HC.")
    elif not order.is_open:
        messages.error(request, "Die Bestellung ist nicht mehr offen.")
    else:
        order.status, order.closed_at, order.closed_by = status, timezone.now(), request.user
        if status == Order.Status.CANCELLED:
            order.set_repeat(None)  # a cancelled order is not wanted any more, nor its repetitions
        order.save(update_fields=["status", "closed_at", "closed_by", "repeat_days", "next_repeat_at"])
        AuditEvent.log(request, f"order.{status}", f"Bestellung #{order.pk} von {order.requester} {verb}")
        messages.success(request, f"Bestellung #{order.pk} {verb}.")
    return redirect(order)


@require_POST
@submit_required
def order_close(request, pk):
    return _close(request, pk, Order.Status.DONE, "als erledigt markiert")


@require_POST
@submit_required
def order_cancel(request, pk):
    return _close(request, pk, Order.Status.CANCELLED, "storniert")


@require_POST
@submit_required
def order_reopen(request, pk):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin, HP oder HC.")
    elif order.is_open:
        messages.error(request, "Die Bestellung ist schon offen.")
    else:
        order.status, order.closed_at, order.closed_by = Order.Status.OPEN, None, None
        order.save(update_fields=["status", "closed_at", "closed_by"])
        order.refresh_status()
        if order.is_open:
            AuditEvent.log(request, "order.reopened", f"Bestellung #{order.pk} von {order.requester} wieder geöffnet")
            messages.success(request, f"Bestellung #{order.pk} ist wieder offen.")
        else:
            messages.info(request, f"Bestellung #{order.pk} ist schon vollständig geliefert.")
    return redirect(order)


@require_POST
@submit_required
def order_stop_repeat(request, pk):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin, HP oder HC.")
    elif order.is_repeating:
        order.set_repeat(None)
        order.save(update_fields=["repeat_days", "next_repeat_at"])
        AuditEvent.log(request, "order.repeat_stopped", f"Wiederholung von Bestellung #{order.pk} beendet")
        messages.success(request, f"Bestellung #{order.pk} wird nicht mehr wiederholt.")
    return redirect(order)


# --- offers -------------------------------------------------------------------------------------


def _offer_lines_prefetch():
    return Prefetch("lines", queryset=OfferLine.objects.with_claimed().select_related("resource", "ship"))


def _home(user) -> str:
    home = parse_coords(user.home_planet)
    return "{}:{}:{}".format(*home) if home else ""


def _form_errors(request, form):
    for error in form.non_field_errors():
        messages.error(request, error)
    for name, errors in form.errors.items():
        if name != "__all__":
            messages.error(request, f"{form.fields[name].label}: {' '.join(errors)}")


def offer_list(request):
    form = OfferFilterForm(request.GET or None)
    status, mine = "open", False
    if form.is_valid():
        status = form.cleaned_data["status"] or "open"
        mine = form.cleaned_data["mine"]
    offers = Offer.objects.select_related("provider").prefetch_related(_offer_lines_prefetch())
    if status != "all":
        offers = offers.filter(status=status)
    if mine:
        offers = offers.filter(Q(provider=request.user) | Q(lines__claims__claimer=request.user)).distinct()
    page = Paginator(offers, 50).get_page(request.GET.get("page"))
    for offer in page:
        offer.claimable = offer.can_claim(request.user)
    context = {"form": form, "page": page, "status": status, "mine": mine}
    return render(request, "logistics/offer_list.html", context)


@submit_required
def offer_create(request):
    form = OfferForm(request.POST or None, initial={"origin": _home(request.user)})
    if request.method == "POST" and form.is_valid():
        galaxy, system, position = form.cleaned_data["origin"]
        with transaction.atomic():
            offer = Offer.objects.create(
                provider=request.user, galaxy=galaxy, system=system, position=position, note=form.cleaned_data["note"]
            )
            OfferLine.objects.bulk_create(
                OfferLine(offer=offer, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in form.items()
            )
        AuditEvent.log(request, "offer.created", f"Angebot #{offer.pk} ab {offer.coords}")
        messages.success(request, f"Angebot #{offer.pk} eingestellt.")
        return redirect(offer)
    return render(request, "logistics/offer_form.html", {"form": form})


@submit_required
def offer_edit(request, pk):
    offer = get_object_or_404(Offer.objects.select_related("provider"), pk=pk)
    if not offer.can_manage(request.user):
        messages.error(request, "Nur das eigene Angebot oder als Admin, HP oder HC.")
        return redirect(offer)
    if not offer.is_open:
        messages.error(request, "Nur offene Angebote lassen sich bearbeiten. Öffne es vorher wieder.")
        return redirect(offer)
    lines = list(OfferLine.objects.with_claimed().filter(offer=offer))
    form = OfferForm(request.POST or None, initial={"origin": offer.coords, "note": offer.note}, lines=lines)
    if request.method == "POST" and form.is_valid():
        offer.galaxy, offer.system, offer.position = form.cleaned_data["origin"]
        offer.note = form.cleaned_data["note"]
        wanted = {(r.pk if r else None, s.pk if s else None): (r, s, q) for r, s, q in form.items()}
        with transaction.atomic():
            offer.save(update_fields=["galaxy", "system", "position", "note"])
            for line in lines:
                key = (line.resource_id, line.ship_id)
                if key not in wanted:
                    line.delete()  # the form only allows this for lines without claims
                    continue
                quantity = wanted.pop(key)[2]
                if line.quantity != quantity:
                    line.quantity = quantity
                    line.save(update_fields=["quantity"])
            OfferLine.objects.bulk_create(
                OfferLine(offer=offer, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in wanted.values()
            )
            offer.refresh_status()
        AuditEvent.log(request, "offer.edited", f"Angebot #{offer.pk} von {offer.provider} bearbeitet")
        messages.success(request, f"Angebot #{offer.pk} gespeichert.")
        return redirect(offer)
    return render(request, "logistics/offer_form.html", {"form": form, "offer": offer})


def offer_detail(request, pk):
    offer = get_object_or_404(
        Offer.objects.select_related("provider", "closed_by").prefetch_related(_offer_lines_prefetch()), pk=pk
    )
    lines = list(offer.lines.all())
    claims = list(
        OfferClaim.objects.filter(line__offer=offer).select_related(
            "claimer", "line__offer", "line__resource", "line__ship"
        )
    )
    for claim in claims:
        claim.deletable = claim.can_delete(request.user) and offer.status != Offer.Status.CANCELLED
        claim.sendable = claim.sent_at is None and claim.can_mark_sent(request.user)
    claim_form = None
    if offer.can_claim(request.user):
        claim_form = ClaimForm(lines=lines, initial={"target": _home(request.user)})
    context = {
        "offer": offer,
        "lines": lines,
        "claims": claims,
        "claim_form": claim_form,
        "can_manage": offer.can_manage(request.user),
    }
    return render(request, "logistics/offer_detail.html", context)


@require_POST
@submit_required
def offer_claim(request, pk):
    with transaction.atomic():
        # lock the offer so two claims cannot exceed what is left together
        offer = get_object_or_404(Offer.objects.select_for_update(), pk=pk)
        if not offer.can_claim(request.user):
            messages.error(request, "Das Angebot ist nicht mehr offen oder es ist dein eigenes.")
            return redirect(offer)
        lines = list(OfferLine.objects.with_claimed().filter(offer=offer).select_related("resource", "ship"))
        form = ClaimForm(request.POST, lines=lines)
        if not form.is_valid():
            _form_errors(request, form)
            return redirect(offer)
        galaxy, system, position = form.cleaned_data["target"]
        items = form.items()
        OfferClaim.objects.bulk_create(
            OfferClaim(line=line, claimer=request.user, galaxy=galaxy, system=system, position=position, quantity=qty)
            for line, qty in items
        )
        offer.refresh_status()
    summary = ", ".join(f"{qty} {line.item}" for line, qty in items)
    target = f"{galaxy}:{system}:{position}"
    AuditEvent.log(request, "offer.claimed", f"Angebot #{offer.pk}: {summary} an {target}")
    messages.success(request, f"Angenommen: {summary} an {target}. {offer.provider} sieht das am Angebot.")
    return redirect(offer)


@require_POST
@submit_required
def claim_delete(request, pk):
    claim = get_object_or_404(OfferClaim.objects.select_related("line__offer", "line__resource", "line__ship"), pk=pk)
    offer = claim.line.offer
    if not claim.can_delete(request.user):
        messages.error(request, "Nur eigene, noch nicht verschickte Annahmen, oder als Anbieter, Admin, HP oder HC.")
        return redirect(offer)
    if offer.status == Offer.Status.CANCELLED:
        messages.error(request, "Das Angebot ist zurückgezogen.")
        return redirect(offer)
    text = str(claim)
    with transaction.atomic():
        claim.delete()
        offer.refresh_status()
    AuditEvent.log(request, "offer.claim_deleted", f"Annahme zu Angebot #{offer.pk} gelöscht: {text}"[:250])
    messages.success(request, "Annahme gelöscht.")
    return redirect(offer)


@require_POST
@submit_required
def claim_sent(request, pk):
    claim = get_object_or_404(OfferClaim.objects.select_related("line__offer", "claimer"), pk=pk)
    offer = claim.line.offer
    if not claim.can_mark_sent(request.user):
        messages.error(request, "Nur der Anbieter oder Admin, HP oder HC.")
    elif claim.sent_at is None:
        claim.sent_at = timezone.now()
        claim.save(update_fields=["sent_at"])
        messages.success(request, f"Als verschickt markiert: {claim}.")
    return redirect(offer)


def _offer_status(request, pk, status, verb):
    offer = get_object_or_404(Offer.objects.select_related("provider"), pk=pk)
    if not offer.can_manage(request.user):
        messages.error(request, "Nur das eigene Angebot oder als Admin, HP oder HC.")
    elif status == Offer.Status.OPEN and offer.is_open:
        messages.error(request, "Das Angebot ist schon offen.")
    elif status != Offer.Status.OPEN and not offer.is_open:
        messages.error(request, "Das Angebot ist nicht mehr offen.")
    else:
        if status == Offer.Status.OPEN:
            offer.status, offer.closed_at, offer.closed_by = status, None, None
        else:
            offer.status, offer.closed_at, offer.closed_by = status, timezone.now(), request.user
        offer.save(update_fields=["status", "closed_at", "closed_by"])
        offer.refresh_status()
        if offer.status != status:
            messages.info(request, f"Angebot #{offer.pk} ist schon vollständig vergeben.")
        else:
            AuditEvent.log(request, f"offer.{status}", f"Angebot #{offer.pk} von {offer.provider} {verb}")
            messages.success(request, f"Angebot #{offer.pk} {verb}.")
    return redirect(offer)


@require_POST
@submit_required
def offer_close(request, pk):
    return _offer_status(request, pk, Offer.Status.DONE, "als vergeben markiert")


@require_POST
@submit_required
def offer_cancel(request, pk):
    return _offer_status(request, pk, Offer.Status.CANCELLED, "zurückgezogen")


@require_POST
@submit_required
def offer_reopen(request, pk):
    return _offer_status(request, pk, Offer.Status.OPEN, "wieder geöffnet")


def transfer_weights(site) -> dict[str, float]:
    """Resource key -> factor for the transfer ranking (settings); unnamed resources count 1."""
    return {Resource.key_for(name): factor for name, factor in site.transfer_weight_list()}


def _pivot(items, name_field, weights):
    """Ranking rows of (name, [sum per resource column], points) and the resource columns.

    Points are the amounts times the factor of their resource; the rows are sorted by them."""
    columns: dict[int, tuple[int, str]] = {}
    sums: dict[str, dict[int, int]] = {}
    factors: dict[int, float] = {}
    for item in items:
        columns[item["resource"]] = (item["resource__order"], item["resource__name"])
        factors[item["resource"]] = weights.get(item["resource__key"], 1.0)
        row = sums.setdefault(item[name_field], {})
        row[item["resource"]] = row.get(item["resource"], 0) + item["total"]
    ordered = sorted(columns, key=lambda pk: columns[pk])
    rows = [
        (name, [values.get(pk, 0) for pk in ordered], round(sum(v * factors[pk] for pk, v in values.items())))
        for name, values in sums.items()
        if any(values.values())  # a balance of zero is left out
    ]
    rows.sort(key=lambda row: (-row[2], row[0].lower()))
    return [columns[pk][1] for pk in ordered], rows


RESOURCE_FIELDS = ("resource", "resource__order", "resource__name", "resource__key")


def _resource_flows(items):
    """Delivered amounts per sender, receiver and resource."""
    return list(
        items.values("transfer__sender_name", "transfer__receiver_name", *RESOURCE_FIELDS)
        .annotate(total=Sum("delivered"))
        .order_by()
    )


def _ship_flows(since):
    """Build costs of handed-over ships that settled an order or an offer claim, per resource.

    Only these count in the rankings: a fleet passed from member to member settles nothing and
    would otherwise inflate them. A ship without known costs counts nothing."""
    settled = []
    for model in (Delivery, OfferClaim):
        booked = model.objects.filter(transfer__isnull=False, line__ship__isnull=False).exclude(
            transfer__sender_name=F("transfer__receiver_name")
        )
        if since is not None:
            booked = booked.filter(transfer__sent_at__gte=since)
        settled += booked.values("transfer__sender_name", "transfer__receiver_name", "line__ship", "quantity")
    costs: dict[int, list[dict]] = {}
    for cost in Cost.objects.filter(item__in={entry["line__ship"] for entry in settled}, amount__gt=0).values(
        "item", "amount", *RESOURCE_FIELDS
    ):
        costs.setdefault(cost["item"], []).append(cost)
    flows = []
    for entry in settled:
        for cost in costs.get(entry["line__ship"], []):
            flows.append(
                {
                    "transfer__sender_name": entry["transfer__sender_name"],
                    "transfer__receiver_name": entry["transfer__receiver_name"],
                    **{field: cost[field] for field in RESOURCE_FIELDS},
                    "total": cost["amount"] * entry["quantity"],
                }
            )
    return flows


def _side(flows, field):
    """Flows keyed by one side (sender or receiver) for ``_pivot``."""
    return [{**flow, "name": flow[field]} for flow in flows]


def _balance_items(flows):
    """Amounts per player and resource for the balance: plus for the sender, minus for the receiver."""
    for flow in flows:
        yield {**flow, "name": flow["transfer__sender_name"]}
        yield {**flow, "name": flow["transfer__receiver_name"], "total": -flow["total"]}


@economy_required
def transfer_list(request):
    period = request.GET.get("period", "30")
    if period not in dict(TRANSFER_PERIODS):
        period = "30"
    transfers = Transfer.objects.all()
    # Transports between one's own planets stay in the list but do not count in the rankings.
    items = TransferItem.objects.filter(delivered__gt=0).exclude(transfer__sender_name=F("transfer__receiver_name"))
    since = None
    if period != "all":
        since = timezone.now() - timedelta(days=int(period))
        transfers = transfers.filter(sent_at__gte=since)
        items = items.filter(transfer__sent_at__gte=since)

    site = SiteSettings.load()
    weights = transfer_weights(site)
    flows = _resource_flows(items) + _ship_flows(since)
    sender_columns, senders = _pivot(_side(flows, "transfer__sender_name"), "name", weights)
    receiver_columns, receivers = _pivot(_side(flows, "transfer__receiver_name"), "name", weights)
    balance_columns, balances = _pivot(_balance_items(flows), "name", weights)
    recent = list(
        transfers.select_related("sender", "receiver").prefetch_related(
            Prefetch("items", queryset=TransferItem.objects.select_related("resource")),
            Prefetch("ships", queryset=TransferShip.objects.all()),
            Prefetch("deliveries", queryset=Delivery.objects.select_related("line")),
            Prefetch("claims", queryset=OfferClaim.objects.select_related("line")),
        )[:100]
    )
    _add_assignable_orders(recent, request.user)
    context = {
        "periods": TRANSFER_PERIODS,
        "period": period,
        "sender_columns": sender_columns,
        "senders": senders,
        "receiver_columns": receiver_columns,
        "receivers": receivers,
        "balance_columns": balance_columns,
        "balances": balances,
        "recent": recent,
        "assign_period": period,
        "weights": [(name, f"{factor:g}".replace(".", ",")) for name, factor in site.transfer_weight_list()],
    }
    return render(request, "logistics/transfer_list.html", context)


def can_assign(transfer: Transfer, user) -> bool:
    """Sender, receiver, admins, HP and HC may book a transfer on an order of the receiver."""
    if transfer.sender_id is None or transfer.receiver_id is None or not user.is_authenticated:
        return False
    return user.can_submit and (user.pk in (transfer.sender_id, transfer.receiver_id) or user.can_manage_members)


def _add_assignable_orders(transfers, user) -> None:
    """Set ``assign_orders`` on each transfer: open orders of the receiver at the target planet
    that still need something the transfer carried and nothing booked yet."""
    candidates = [t for t in transfers if can_assign(t, user)]
    if not candidates:
        for transfer in transfers:
            transfer.assign_orders = []
        return
    orders: dict[tuple, list[Order]] = {}
    open_orders = Order.objects.filter(
        status=Order.Status.OPEN, requester_id__in={t.receiver_id for t in candidates}
    ).prefetch_related(_lines_prefetch())
    for order in open_orders.order_by("created_at", "pk"):
        orders.setdefault((order.requester_id, order.coords), []).append(order)
    for transfer in transfers:
        transfer.assign_orders = []
        matching = orders.get((transfer.receiver_id, transfer.target)) if transfer in candidates else None
        if not matching:
            continue
        free = unassigned(transfer)
        transfer.assign_orders = [
            order
            for order in matching
            if any(line.remaining and free.get(line_key(line)) for line in order.lines.all())
        ]


@require_POST
@submit_required
def transfer_assign(request, pk):
    """Book what a transfer carried and nothing booked yet on an open order the user picks."""
    period = request.POST.get("period", "30")
    back = reverse("transfer_list") + f"?period={period if period in dict(TRANSFER_PERIODS) else '30'}"
    with transaction.atomic():
        # no select_related on the nullable sender/receiver: PostgreSQL refuses FOR UPDATE on outer joins
        transfer = get_object_or_404(Transfer.objects.select_for_update(), pk=pk)
        if not can_assign(transfer, request.user):
            messages.error(
                request, "Zuordnen dürfen Absender, Empfänger, Admins, HP und HC, wenn beide Mitglieder sind."
            )
            return redirect(back)
        order_pk = request.POST.get("order", "")
        order = (
            open_orders_for(transfer).select_for_update().filter(pk=order_pk).first() if order_pk.isdigit() else None
        )
        if order is None:
            messages.error(request, "Keine offene Bestellung des Empfängers an diesem Zielplaneten gewählt.")
            return redirect(back)
        booked = book_on_order(order, transfer, unassigned(transfer))
    if not booked:
        messages.error(request, f"Bestellung #{order.pk} braucht nichts mehr von dem, was der Transport übrig hat.")
        return redirect(back)
    summary = ", ".join(booked)
    AuditEvent.log(
        request, "order.delivery", f"Transport {transfer} als Lieferung zu Bestellung #{order.pk} gebucht: {summary}"
    )
    messages.success(request, f"Als Lieferung zu Bestellung #{order.pk} gebucht: {summary}.")
    if order.status == Order.Status.DONE:
        messages.success(request, f"Bestellung #{order.pk} ist vollständig geliefert.")
    return redirect(back)
