"""Booking deliveries on orders and claims on offers, shared by the pages and the MCP tools."""

from __future__ import annotations

from django.db import transaction

from .forms import ClaimForm, DeliveryForm
from .models import Delivery, Offer, OfferClaim, OfferLine, Order, OrderLine


class BookingError(Exception):
    """Nothing was booked. ``messages`` are German, one per problem."""

    def __init__(self, messages: list[str]):
        super().__init__(" ".join(messages))
        self.messages = messages


def form_messages(form) -> list[str]:
    found = list(form.non_field_errors())
    for name, errors in form.errors.items():
        if name != "__all__":
            found.append(f"{form.fields[name].label}: {' '.join(errors)}")
    return found


def book_delivery(order_pk: int, user, data) -> tuple[Order, list[tuple[OrderLine, int]]]:
    """Book what ``user`` sent for an order; ``data`` holds the fields of ``DeliveryForm``
    (``line_<pk>`` = quantity). Raises ``Order.DoesNotExist`` or ``BookingError``."""
    with transaction.atomic():
        # lock the order so two deliveries cannot exceed the open quantity together
        order = Order.objects.select_for_update().get(pk=order_pk)
        if not order.is_open:
            raise BookingError(["Die Bestellung ist nicht mehr offen."])
        lines = list(OrderLine.objects.with_delivered().filter(order=order).select_related("resource", "ship"))
        form = DeliveryForm(data, lines=lines)
        if not form.is_valid():
            raise BookingError(form_messages(form))
        items = form.items()
        Delivery.objects.bulk_create(Delivery(line=line, supplier=user, quantity=quantity) for line, quantity in items)
        order.refresh_status()
    return order, items


def book_claim(offer_pk: int, user, data) -> tuple[Offer, list[tuple[OfferLine, int]], str]:
    """Book what ``user`` takes from an offer; ``data`` holds the fields of ``ClaimForm``
    (``target`` and ``line_<pk>`` = quantity). Returns the offer, the items and the target
    coordinates. Raises ``Offer.DoesNotExist`` or ``BookingError``."""
    with transaction.atomic():
        # lock the offer so two claims cannot exceed what is left together
        offer = Offer.objects.select_for_update().get(pk=offer_pk)
        if not offer.can_claim(user):
            raise BookingError(["Das Angebot ist nicht mehr offen oder es ist dein eigenes."])
        lines = list(OfferLine.objects.with_claimed().filter(offer=offer).select_related("resource", "ship"))
        form = ClaimForm(data, lines=lines)
        if not form.is_valid():
            raise BookingError(form_messages(form))
        galaxy, system, position = form.cleaned_data["target"]
        items = form.items()
        OfferClaim.objects.bulk_create(
            OfferClaim(line=line, claimer=user, galaxy=galaxy, system=system, position=position, quantity=qty)
            for line, qty in items
        )
        offer.refresh_status()
    return offer, items, f"{galaxy}:{system}:{position}"
