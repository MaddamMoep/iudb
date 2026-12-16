"""Orders of resources and ships with partial deliveries."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from logistics.models import Delivery, Order, OrderLine
from techtree.models import Resource, TechItem

pytestmark = pytest.mark.django_db


@pytest.fixture
def items():
    return {
        "eisen": Resource.for_name("Eisen"),
        "stahl": Resource.for_name("Stahl"),
        "energie": Resource.for_name("Energie"),
        "volk": Resource.for_name("Bevölkerung"),
        "ship": TechItem.objects.create(name="Systrans", slug="systrans", kind=TechItem.Kind.SHIP),
    }


@pytest.fixture
def order(member, items):
    order = Order.objects.create(requester=member, galaxy=3, system=42, position=3, purpose="Ausbau Werft")
    OrderLine.objects.create(order=order, resource=items["eisen"], quantity=1000)
    OrderLine.objects.create(order=order, ship=items["ship"], quantity=2)
    return order


def lines(order):
    return {str(line.item): line for line in order.lines.all()}


def deliver(client, order, **quantities):
    data = {f"line_{lines(order)[name].pk}": qty for name, qty in quantities.items()}
    return client.post(reverse("delivery_create", args=[order.pk]), data)


# --- creating orders ----------------------------------------------------------------------------


def test_create_form_lists_transportable_resources_and_ships(member_client, member, items):
    member.home_planet = "3:42:3"
    member.save()
    response = member_client.get(reverse("order_create"))
    content = response.content.decode()
    assert response.status_code == 200
    assert "Eisen" in content and "Systrans" in content
    assert f'name="res_{items["energie"].pk}"' in content  # energy can be transported
    assert f'name="res_{items["volk"].pk}"' not in content
    assert 'value="3:42:3"' in content


def test_create_order(member_client, member, items):
    response = member_client.post(
        reverse("order_create"),
        {
            "target": "3:42:3",
            "priority": "2",
            "purpose": "Ausbau Werft",
            "note": "",
            f"res_{items['eisen'].pk}": "5000",
            f"res_{items['stahl'].pk}": "",
            "ship_row_0": str(items["ship"].pk),
            "ship_qty_0": "3",
        },
    )
    order = Order.objects.get()
    assert response.status_code == 302 and response.url == order.get_absolute_url()
    assert (order.requester, order.coords, order.priority) == (member, "3:42:3", Order.Priority.URGENT)
    assert {str(line.item): line.quantity for line in order.lines.all()} == {"Eisen": 5000, "Systrans": 3}
    assert AuditEvent.objects.filter(action="order.created").exists()


def test_create_order_needs_quantity_and_coords(member_client, items):
    response = member_client.post(reverse("order_create"), {"target": "irgendwo", "priority": "1"})
    content = response.content.decode()
    assert response.status_code == 200
    assert "Koordinaten wie 3:42:3" in content and "mindestens eine Menge" in content
    assert not Order.objects.exists()


def test_create_form_offers_ships_as_rows(member_client, items):
    Resource.objects.create(key="mengenabhaengig-eisen", name="Mengenabhängig Eisen")  # orphan of an old parser
    TechItem.objects.create(name="atombomber", slug="atombomber", kind=TechItem.Kind.SHIP)
    content = member_client.get(reverse("order_create")).content.decode()
    assert f'name="ship_{items["ship"].pk}"' not in content  # no input per ship
    assert 'name="ship_row_0"' in content and 'name="ship_row_2"' in content and "Schiff wählen" in content
    assert "Atombomber" in content and "ship-row-template" in content and "__N__" in content
    assert "Mengenabhängig Eisen" not in content


def test_create_order_adds_up_rows_of_the_same_ship(member_client, items):
    data = {"target": "3:42:3", "priority": "1", "purpose": "Flotte"}
    data.update({"ship_row_0": str(items["ship"].pk), "ship_qty_0": "2"})
    data.update({"ship_row_4": str(items["ship"].pk), "ship_qty_4": "3"})  # rows added by the page script
    assert member_client.post(reverse("order_create"), data).status_code == 302
    assert {str(line.item): line.quantity for line in Order.objects.get().lines.all()} == {"Systrans": 5}


def test_ship_row_needs_a_ship(member_client, items):
    data = {"target": "3:42:3", "priority": "1", "ship_row_0": "", "ship_qty_0": "4"}
    content = member_client.post(reverse("order_create"), data).content.decode()
    assert "Bitte ein Schiff wählen." in content and "mindestens eine Menge" not in content
    assert not Order.objects.exists()


def test_edit_form_shows_open_ship_lines_as_rows(member_client, order, items):
    content = member_client.get(reverse("order_edit", args=[order.pk])).content.decode()
    assert f'<option value="{items["ship"].pk}" selected>' in content
    assert 'name="ship_row_3"' in content and 'name="ship_row_4"' not in content  # one line + three blank rows


def test_guest_can_read_but_not_order(client, guest, order):
    client.force_login(guest)
    assert client.get(reverse("order_list")).status_code == 200
    detail = client.get(order.get_absolute_url())
    assert detail.status_code == 200 and "Lieferung eintragen" not in detail.content.decode()
    assert client.get(reverse("order_create")).status_code == 403
    assert deliver(client, order, Eisen=10).status_code == 403


def test_list_filters(member_client, make_user, order, items):
    other = make_user("anderer")
    done = Order.objects.create(requester=other, galaxy=1, system=1, position=1, status=Order.Status.DONE)
    OrderLine.objects.create(order=done, resource=items["stahl"], quantity=5)
    open_page = member_client.get(reverse("order_list")).content.decode()
    assert f"#{order.pk}<" in open_page and f"#{done.pk}<" not in open_page
    done_page = member_client.get(reverse("order_list"), {"status": "done"}).content.decode()
    assert f"#{done.pk}<" in done_page and f"#{order.pk}<" not in done_page
    mine = member_client.get(reverse("order_list"), {"status": "all", "mine": "on"}).content.decode()
    assert f"#{order.pk}<" in mine and f"#{done.pk}<" not in mine


# --- deliveries ---------------------------------------------------------------------------------


def test_partial_and_full_delivery(client, make_user, order):
    supplier = make_user("lieferant")
    client.force_login(supplier)
    deliver(client, order, Eisen=400)
    order.refresh_from_db()
    assert order.status == Order.Status.OPEN
    assert lines(order)["Eisen"].remaining == 600
    deliver(client, order, Eisen=600, Systrans=2)
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by is None and order.closed_at
    assert Delivery.objects.filter(supplier=supplier).count() == 3


def test_delivery_cannot_exceed_open_quantity(member_client, order):
    response = deliver(member_client, order, Eisen=1001)
    assert response.status_code == 302
    assert not Delivery.objects.exists()


def test_delivery_on_closed_order_is_refused(member_client, order):
    Order.objects.filter(pk=order.pk).update(status=Order.Status.CANCELLED)
    deliver(member_client, order, Eisen=10)
    assert not Delivery.objects.exists()


def test_deleting_delivery_reopens_auto_completed_order(client, make_user, member, order):
    supplier = make_user("lieferant")
    client.force_login(supplier)
    deliver(client, order, Eisen=1000, Systrans=2)
    order.refresh_from_db()
    assert order.status == Order.Status.DONE
    delivery = Delivery.objects.filter(line__ship__isnull=False).get()
    client.force_login(member)  # requester, not supplier: may not delete
    client.post(reverse("delivery_delete", args=[delivery.pk]))
    assert Delivery.objects.filter(pk=delivery.pk).exists()
    client.force_login(supplier)
    client.post(reverse("delivery_delete", args=[delivery.pk]))
    order.refresh_from_db()
    assert not Delivery.objects.filter(pk=delivery.pk).exists()
    assert order.status == Order.Status.OPEN and order.closed_at is None


# --- closing ------------------------------------------------------------------------------------


def test_requester_closes_and_reopens(member_client, member, order):
    member_client.post(reverse("order_close", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by == member
    member_client.post(reverse("order_reopen", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.OPEN and order.closed_by is None


def test_manual_close_survives_delivery_delete(client, make_user, member, order):
    supplier = make_user("lieferant")
    client.force_login(supplier)
    deliver(client, order, Eisen=100)
    client.force_login(member)
    client.post(reverse("order_close", args=[order.pk]))
    client.force_login(supplier)
    client.post(reverse("delivery_delete", args=[Delivery.objects.get().pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by == member


def test_only_requester_or_manager_may_cancel(client, make_user, admin_user, order):
    client.force_login(make_user("anderer"))
    client.post(reverse("order_cancel", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.OPEN
    client.force_login(admin_user)
    client.post(reverse("order_cancel", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.CANCELLED and order.closed_by == admin_user
    assert AuditEvent.objects.filter(action="order.cancelled").exists()


# --- editing ------------------------------------------------------------------------------------


def edit_data(items, **overrides):
    data = {"target": "3:42:3", "priority": "1", "purpose": "Ausbau Werft", "note": ""}
    data.update({f"res_{items['eisen'].pk}": "1000", "ship_row_0": str(items["ship"].pk), "ship_qty_0": "2"})
    data.update(overrides)
    return data


def delivered_edit_data(items, ships=2, **overrides):
    """Edit data once the ship line has deliveries: it is then a fixed field, not a row."""
    data = edit_data(items, ship_row_0="", ship_qty_0="", **{f"ship_{items['ship'].pk}": str(ships)})
    data.update(overrides)
    return data


def test_requester_edits_order(member_client, order, items):
    response = member_client.get(reverse("order_edit", args=[order.pk]))
    assert response.status_code == 200
    assert 'value="1000"' in response.content.decode()
    data = edit_data(
        items,
        target="3:42:4",
        priority="2",
        **{f"res_{items['eisen'].pk}": "1500", "ship_qty_0": "", f"res_{items['stahl'].pk}": "50"},
    )
    response = member_client.post(reverse("order_edit", args=[order.pk]), data)
    assert response.status_code == 302
    order.refresh_from_db()
    assert order.coords == "3:42:4" and order.priority == 2
    assert {name: line.quantity for name, line in lines(order).items()} == {"Eisen": 1500, "Stahl": 50}
    assert AuditEvent.objects.filter(action="order.edited").exists()


def test_edit_cannot_go_below_delivered(client, make_user, member, order, items):
    client.force_login(make_user("lieferant"))
    deliver(client, order, Eisen=400, Systrans=1)
    client.force_login(member)
    url = reverse("order_edit", args=[order.pk])
    response = client.post(url, delivered_edit_data(items, **{f"res_{items['eisen'].pk}": "300"}))
    assert response.status_code == 200 and "Nicht weniger als schon geliefert" in response.content.decode()
    response = client.post(url, delivered_edit_data(items, **{f"ship_{items['ship'].pk}": ""}))
    assert response.status_code == 200 and "kann nicht entfernt werden" in response.content.decode()
    assert lines(order)["Eisen"].quantity == 1000 and "Systrans" in lines(order)


def test_lowering_to_delivered_completes_order(client, make_user, member, order, items):
    client.force_login(make_user("lieferant"))
    deliver(client, order, Eisen=400, Systrans=2)
    client.force_login(member)
    client.post(
        reverse("order_edit", args=[order.pk]), delivered_edit_data(items, **{f"res_{items['eisen'].pk}": "400"})
    )
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by is None


def test_only_requester_or_manager_may_edit_open_orders(client, make_user, order, items):
    client.force_login(make_user("anderer"))
    url = reverse("order_edit", args=[order.pk])
    client.post(url, edit_data(items, priority="2"))
    order.refresh_from_db()
    assert order.priority == 1
    Order.objects.filter(pk=order.pk).update(status=Order.Status.DONE)
    client.force_login(order.requester)
    assert client.get(url).status_code == 302


def test_detail_shows_actions_for_partially_delivered_order(member_client, order):
    content = member_client.get(reverse("order_detail", args=[order.pk])).content.decode()
    assert reverse("order_edit", args=[order.pk]) in content
    assert reverse("order_close", args=[order.pk]) in content


def test_order_line_needs_resource_or_ship(order, items):
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        OrderLine.objects.create(order=order, quantity=5)
    with pytest.raises(IntegrityError), transaction.atomic():
        OrderLine.objects.create(order=order, resource=items["eisen"], ship=items["ship"], quantity=5)


# --- recurring orders ---------------------------------------------------------------------------


def run_repeat(now=None):
    out = StringIO()
    if now is None:
        call_command("repeat_orders", stdout=out)
    else:
        with patch("logistics.models.timezone.now", return_value=now):
            call_command("repeat_orders", stdout=out)
    return out.getvalue()


def test_create_recurring_order(member_client, member, items):
    data = edit_data(items, repeat_days="7")
    member_client.post(reverse("order_create"), data)
    order = Order.objects.get()
    assert order.repeat_days == 7 and order.is_repeating
    assert timedelta(days=6, hours=23) < order.next_repeat_at - timezone.now() <= timedelta(days=7)
    body = member_client.get(reverse("order_list")).content.decode()
    assert "↻ alle 7 Tage" in body


def test_repeat_creates_next_order_and_hands_over_the_schedule(order, items):
    order.set_repeat(7)
    order.save()
    assert "0 Bestellung(en) neu angelegt" in run_repeat()  # not due yet
    later = order.next_repeat_at + timedelta(days=15)  # two dates missed: they are skipped
    output = run_repeat(later)
    assert "1 Bestellung(en) neu angelegt" in output
    order.refresh_from_db()
    copy = Order.objects.exclude(pk=order.pk).get()
    assert not order.is_repeating and order.repeat_days is None
    assert copy.repeated_from == order and copy.repeat_days == 7 and copy.is_open
    assert copy.next_repeat_at > later and copy.next_repeat_at - later <= timedelta(days=7)
    assert {name: line.quantity for name, line in lines(copy).items()} == {"Eisen": 1000, "Systrans": 2}
    assert (copy.requester, copy.coords, copy.purpose) == (order.requester, order.coords, order.purpose)
    assert AuditEvent.objects.filter(action="order.repeated", user=order.requester).exists()
    assert "0 Bestellung(en)" in run_repeat(later)  # the old order does not repeat twice


def test_done_order_repeats_cancelled_does_not(member_client, order, items):
    order.set_repeat(1)
    order.status = Order.Status.DONE
    order.save()
    assert "1 Bestellung(en)" in run_repeat(order.next_repeat_at)
    copy = Order.objects.get(repeated_from=order)
    member_client.post(reverse("order_cancel", args=[copy.pk]))
    copy.refresh_from_db()
    assert copy.status == Order.Status.CANCELLED and not copy.is_repeating


def test_stop_and_change_repeat(member_client, make_user, order, items):
    order.set_repeat(7)
    order.save()
    stranger = Client()
    stranger.force_login(make_user("fremder"))
    stranger.post(reverse("order_stop_repeat", args=[order.pk]))
    order.refresh_from_db()
    assert order.is_repeating  # only the requester or a manager
    member_client.post(reverse("order_edit", args=[order.pk]), edit_data(items, repeat_days="3"))
    order.refresh_from_db()
    assert order.repeat_days == 3 and order.next_repeat_at - timezone.now() <= timedelta(days=3)
    body = member_client.get(order.get_absolute_url()).content.decode()
    assert "nicht mehr wiederholen" in body
    member_client.post(reverse("order_stop_repeat", args=[order.pk]))
    order.refresh_from_db()
    assert not order.is_repeating and order.repeat_days is None
