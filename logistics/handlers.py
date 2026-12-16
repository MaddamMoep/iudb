from django.contrib.auth import get_user_model
from django.utils import timezone

from ingest.handlers import Outcome, handles
from techtree.models import Resource

from .models import Delivery, Offer, OfferClaim, Order, Transfer, TransferItem


def _user(name: str):
    return get_user_model().objects.filter(username__iexact=name.strip(), is_active=True).first()


def _coords(value) -> str:
    return "{}:{}:{}".format(*value)


def match_transfer(transfer: Transfer) -> str:
    """Book a transport on offer claims and orders it fulfils; returns a message suffix.

    Runs once per transfer (``matched_at``), so a booking a member deleted on purpose is not
    made again by ``reparse``. Claims come first: they name the sender as provider, so they are
    the more specific match. What they do not use goes to an order of the receiver.
    """
    if transfer.matched_at is not None:
        return ""
    transfer.matched_at = timezone.now()
    transfer.save(update_fields=["matched_at"])
    if transfer.sender is None or transfer.receiver is None:
        return ""
    available = {item.resource_id: item.delivered for item in transfer.items.all()}
    return match_claims(transfer, available) + match_orders(transfer, available)


def match_claims(transfer: Transfer, available: dict[int, int]) -> str:
    """Mark the receiver's unsent claims on the sender's offers for the target planet as sent,
    oldest first, if the transport carried their full quantity. Uses up ``available``."""
    galaxy, system, position = (int(part) for part in transfer.target.split(":"))
    claims = (
        OfferClaim.objects.select_for_update()
        .filter(
            sent_at__isnull=True,
            claimer=transfer.receiver,
            line__offer__provider=transfer.sender,
            line__resource__isnull=False,
            galaxy=galaxy,
            system=system,
            position=position,
        )
        .exclude(line__offer__status=Offer.Status.CANCELLED)
        .select_related("line__resource", "line__offer")
        .order_by("created_at", "pk")
    )
    marked, offers = [], set()
    for claim in claims:
        resource_id = claim.line.resource_id
        if available.get(resource_id, 0) >= claim.quantity:
            available[resource_id] -= claim.quantity
            claim.sent_at, claim.transfer = transfer.sent_at, transfer
            claim.save(update_fields=["sent_at", "transfer"])
            marked.append(f"{claim.quantity} {claim.line.resource}")
            offers.add(claim.line.offer_id)
    if not marked:
        return ""
    numbers = ", ".join(f"#{pk}" for pk in sorted(offers))
    return f" Annahmen zu Angebot {numbers} als verschickt markiert: {', '.join(marked)}."


def match_orders(transfer: Transfer, available: dict[int, int]) -> str:
    """Book what is left of a transport as delivery to the receiver's open order at the target
    planet. Only an unambiguous match (exactly one open order) is booked."""
    galaxy, system, position = (int(part) for part in transfer.target.split(":"))
    orders = list(
        Order.objects.select_for_update().filter(
            status=Order.Status.OPEN, requester=transfer.receiver, galaxy=galaxy, system=system, position=position
        )
    )
    if len(orders) != 1:
        return f" {len(orders)} offene Bestellungen passen, keine Lieferung gebucht." if orders else ""
    order = orders[0]
    lines = {line.resource_id: line for line in order.lines.with_delivered().filter(resource__isnull=False)}
    booked = []
    for item in transfer.items.select_related("resource"):
        line = lines.get(item.resource_id)
        quantity = min(available.get(item.resource_id, 0), line.remaining) if line else 0
        if quantity > 0:
            available[item.resource_id] -= quantity
            Delivery.objects.create(line=line, supplier=transfer.sender, quantity=quantity, transfer=transfer)
            booked.append(f"{quantity} {item.resource}")
    if not booked:
        return ""
    order.refresh_status()
    return f" Als Lieferung zu Bestellung #{order.pk} gebucht: {', '.join(booked)}."


@handles("transport")
def save_transport(record, paste):
    data = record.data
    key = {
        "sent_at": data["sent_at"],
        "sender_name": data["sender"][:100],
        "receiver_name": data["receiver"][:100],
        "start": _coords(data["start"]),
        "target": _coords(data["target"]),
    }
    transfer = Transfer.objects.filter(**key).first()
    created = transfer is None
    if created:
        transfer = Transfer.objects.create(**key, paste=paste)
    transfer.sender = _user(key["sender_name"])
    transfer.receiver = _user(key["receiver_name"])
    transfer.status_text = data.get("status", "")[:100]
    transfer.save(update_fields=["sender", "receiver", "status_text"])

    amounts: dict[int, dict] = {}
    for cargo in data["cargo"]:
        resource = Resource.for_name(cargo["resource"])
        entry = amounts.setdefault(resource.pk, {"delivered": 0, "expired": 0, "returned": 0})
        for field in entry:
            entry[field] += cargo[field]
    changed = created
    for resource_id, values in amounts.items():
        _, item_created = TransferItem.objects.update_or_create(
            transfer=transfer, resource_id=resource_id, defaults=values
        )
        changed = changed or item_created
    TransferItem.objects.filter(transfer=transfer).exclude(resource_id__in=amounts).delete()

    message = f"Transport {transfer}" + match_transfer(transfer)
    if created:
        return Outcome("created", message)
    return Outcome("duplicate" if not changed else "updated", message)
