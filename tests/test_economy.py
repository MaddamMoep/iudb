"""Planet status from the sidebar, production overview, transport reports and transfers."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from core.models import SiteSettings
from economy.models import PlanetStatus, TreasuryTransaction
from fleet.models import FleetSnapshot
from ingest.models import Paste
from ingest.parsers.base import detect, get_parser
from ingest.parsers.planet_status import parse_status
from ingest.parsers.ship_transfer_report import ShipTransferReportParser
from ingest.parsers.transport_report import TransportReportParser
from ingest.services import process, submit
from logistics.models import (
    Delivery,
    Offer,
    OfferClaim,
    OfferLine,
    Order,
    OrderLine,
    ShipValue,
    Transfer,
    TransferShip,
)
from scans.models import Planet
from techtree.models import Cost, Resource, TechItem
from universe.models import Occupation, Player

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

OVERVIEW = "research_overview_2026-12-09.txt"
OWN_SYSTEM = "galaxy_system_own_2026-12-10.txt"
TRANSPORT = "transport_report_2026-12-09.txt"
SHIP_TRANSFER = "ship_transfer_report_2026-12-20.txt"
SHIP_TRANSFER_FAILED = "ship_transfer_failed_2026-12-22.txt"
COMPACT = "planet_status_compact_2026-12-16.txt"
START_PHONE = "start_page_phone_2026-12-20.txt"
START_COLONY = "start_page_colony_2026-12-21.txt"


# --- planet status parser -----------------------------------------------------------------------


def test_planet_status_parser():
    data = parse_status(fixture_text(OVERVIEW))
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 42, 3, "Homeworld")
    assert data["resources"]["Eisen"] == {"amount": 7163, "per_hour": 330.0}
    assert data["resources"]["Eis"] == {"amount": 176, "per_hour": -0.8, "percent": 0.7}
    assert data["resources"]["Credits"]["amount"] == 26359
    assert data["population"] == {"free": 100, "total": 2250, "max": 2250}
    assert (data["satisfaction"], data["satisfaction_per_hour"], data["fp_per_hour"]) == (100.0, 0.1, 487.31)
    assert data["storage"]["Eisen"] is None and data["storage"]["Chemie"] == 25000
    assert data["storage"]["Eis/Wasser"] == 5000 and data["bunker"]["Stahl"] == 250


def test_planet_status_parser_decimal_rates():
    data = parse_status(fixture_text(OWN_SYSTEM))
    assert data["position"] == 8
    assert data["resources"]["Energie"]["per_hour"] == 181.7
    assert data["resources"]["Eis"]["per_hour"] == 5.9
    assert data["fp_per_hour"] == 508.5


def test_planet_status_parser_compact_layout():
    data = parse_status(fixture_text(COMPACT))
    assert "galaxy" not in data and data["page_planet_name"] == "Homeworld"
    assert len(data["resources"]) == 9
    assert data["resources"]["Eisen"] == {"amount": 3880, "per_hour": 246.0}
    assert data["resources"]["Eis"] == {"amount": 13236, "per_hour": 93.1, "percent": 98.37}
    assert data["resources"]["Credits"] == {"amount": 20350, "per_hour": 4.9}
    assert data["resources"]["Bevölkerung"]["amount"] == 2550
    assert data["population"] == {"free": 64, "total": 2550, "max": 2550}
    assert (data["satisfaction"], data["satisfaction_per_hour"], data["fp_per_hour"]) == (100.0, 0.2, 432.0)
    assert data["storage"]["Eis/Wasser"] == 25000 and data["bunker"]["Stahl"] == 250


def test_planet_status_parser_phone_start_page():
    """The phone layout has no "AKTIVER PLANET"; the start page names it under "PLANETENÜBERSICHT"."""
    data = parse_status(fixture_text(START_PHONE))
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 43, 1, "Kolonie")
    assert data["own_planets"] == [
        {"galaxy": 3, "system": 42, "position": 3, "name": "Homeworld"},
        {"galaxy": 3, "system": 43, "position": 1, "name": "Kolonie"},
    ]
    assert data["resources"]["Eisen"] == {"amount": 3550, "per_hour": 0.0}
    assert data["population"] == {"free": 200, "total": 200, "max": 150}


def test_planet_status_parser_desktop_start_page_without_coordinates_line():
    data = parse_status(fixture_text(START_COLONY))
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 43, 1, "Kolonie")
    assert len(data["own_planets"]) == 2


def desktop_sidebar_without_coordinates():
    """The desktop sidebar names the active planet without coordinates ("Kolonie" / "Kolonie")."""
    text = fixture_text(START_COLONY)
    return text[: text.index("AUSBAUSTATUS")]


def test_planet_status_parser_active_planet_name():
    data = parse_status(desktop_sidebar_without_coordinates())
    assert "galaxy" not in data and "own_planets" not in data
    assert data["active_planet_name"] == "Kolonie"
    assert detect(desktop_sidebar_without_coordinates()).key == "planet_status"


def compact_without_page_name():
    """The compact sidebar on a page that does not name the planet (e.g. a transport report)."""
    text = fixture_text(COMPACT)
    return text[: text.index("PLANETENVERWALTUNG")]


def test_text_without_sidebar_has_no_status():
    assert parse_status(fixture_text("synthetic_geo_report_new.txt")) is None


# --- storing ------------------------------------------------------------------------------------


def test_every_paste_updates_the_planet_status(member):
    result = submit(fixture_text(OVERVIEW), member)
    assert result.paste.parser_key == "research_overview"
    labels = [entry["label"] for entry in result.paste.result]
    assert labels[-1] == "Planetenstatus 3:42:3"
    status = PlanetStatus.objects.get()
    assert (status.user, status.coords, status.is_latest) == (member, "3:42:3", True)
    assert status.resources["eisen"]["per_hour"] == 330.0
    assert status.resources["eis"]["storage"] == 5000 and status.resources["wasser"]["storage"] == 5000
    assert status.resources["eisen"]["unlimited"] is True and status.resources["eisen"]["bunker"] == 500
    process(result.paste)  # reparse is idempotent
    assert PlanetStatus.objects.count() == 1


def test_page_without_parser_is_kept_as_planet_status(member):
    text = fixture_text(OVERVIEW)
    sidebar_only = text[: text.index("Notizblock") + len("Notizblock")] + "\nProduktion & Verbrauch\n"
    paste = submit(sidebar_only, member).paste
    assert (paste.parser_key, paste.status) == ("planet_status", Paste.Status.OK)
    assert PlanetStatus.objects.filter(user=member).exists()


def test_compact_sidebar_finds_planet_by_name(member):
    submit(fixture_text(OVERVIEW), member)  # old layout: 3:42:3 "Homeworld"
    backdate_all(1)
    submit(fixture_text(OWN_SYSTEM), member)  # old layout: 3:42:8, a second planet
    PlanetStatus.objects.filter(position=8).update(planet_name="Kolonie")  # both copies say "Homeworld"
    backdate_all(1)
    result = submit(fixture_text(COMPACT), member)
    entry = result.paste.result[-1]
    assert entry["status"] == "created" and "über den Planetennamen" in entry["message"]
    status = PlanetStatus.objects.get(paste=result.paste)
    assert (status.coords, status.planet_name, status.is_latest) == ("3:42:3", "Homeworld", True)
    assert status.resources["eisen"]["amount"] == 3880


def _new_colony_page():
    """The compact sidebar on the economy page of a new colony "Kolonie"."""
    return fixture_text(COMPACT).replace("Wirtschaftsübersicht von Homeworld", "Wirtschaftsübersicht von Kolonie")


def test_compact_sidebar_finds_colony_from_fleet_page(member):
    """On the phone a new colony becomes known through the fleet overview."""
    skipped = submit(_new_colony_page(), member).paste.result[-1]
    assert skipped["status"] == "skipped" and "noch nicht bekannt" in skipped["message"]
    FleetSnapshot.objects.create(
        user=member, galaxy=3, system=17, position=2, planet_name="Kolonie", observed_at=timezone.now()
    )
    result = submit(_new_colony_page() + "\nnoch einmal kopiert", member)  # a new paste, not the same text
    assert "über den Planetennamen" in result.paste.result[-1]["message"]
    assert PlanetStatus.objects.get().coords == "3:17:2"


def test_compact_sidebar_finds_colony_from_galaxy(member):
    """A planet the galaxy shows as the member's (owner name = username, any case) is known."""
    member.home_planet = "3:42:3"
    member.save()
    planet = Planet.objects.create(galaxy=3, system=17, position=2)
    Occupation.objects.create(
        planet=planet, owner=Player.by_name(member.username.upper()), planet_name="Kolonie", seen_at=timezone.now()
    )
    other = Planet.objects.create(galaxy=3, system=17, position=3)
    Occupation.objects.create(
        planet=other, owner=Player.by_name("fremder"), planet_name="Kolonie", seen_at=timezone.now()
    )
    result = submit(_new_colony_page(), member)
    assert "über den Planetennamen" in result.paste.result[-1]["message"]
    assert PlanetStatus.objects.get().coords == "3:17:2"


def test_compact_sidebar_uses_the_only_known_planet(member):
    member.home_planet = "3:42:5"
    member.save()
    result = submit(compact_without_page_name() + "\nTransportbericht\n", member)
    assert "einziger bekannter Planet" in result.paste.result[-1]["message"]
    assert PlanetStatus.objects.get().coords == "3:42:5"


def test_start_page_stores_the_active_planet(member):
    result = submit(fixture_text(START_PHONE), member)
    assert result.paste.result[-1]["status"] == "created"
    status = PlanetStatus.objects.get()
    assert (status.coords, status.planet_name) == ("3:43:1", "Kolonie")


def test_desktop_sidebar_finds_planet_by_active_name(member):
    submit(fixture_text(OVERVIEW), member)  # 3:42:3 "Homeworld"
    planet = Planet.objects.create(galaxy=3, system=43, position=1)
    Occupation.objects.create(
        planet=planet, owner=Player.by_name(member.username), planet_name="Kolonie", seen_at=timezone.now()
    )
    backdate_all(1)
    result = submit(desktop_sidebar_without_coordinates(), member)
    entry = result.paste.result[-1]
    assert entry["status"] == "created" and "über den Planetennamen" in entry["message"]
    assert PlanetStatus.objects.get(paste=result.paste).coords == "3:43:1"


def _phone_page_without_overview():
    text = fixture_text(START_PHONE)
    return text.replace("PLANETENÜBERSICHT\nPlanet\n[3:43:1] Kolonie\n", "")


def test_build_status_planets_reveal_a_second_planet(member):
    """With only the home planet known, the page's "AUSBAUSTATUS" shows there are two."""
    member.home_planet = "3:42:3"
    member.save()
    result = submit(_phone_page_without_overview(), member)
    assert result.paste.result[-1]["status"] == "skipped"
    assert "mehrere Planeten" in result.paste.result[-1]["message"]


def test_build_status_planets_alone_are_not_the_only_planet(member):
    """ "AUSBAUSTATUS" lists only planets with work in progress; the active one may be missing."""
    one_planet = _phone_page_without_overview().replace("3-43-1 · Kolonie\n", "")
    result = submit(one_planet, member)
    assert result.paste.result[-1]["status"] == "skipped"
    assert PlanetStatus.objects.count() == 0


def test_compact_sidebar_with_several_planets_is_skipped(member):
    submit(fixture_text(OVERVIEW), member)
    submit(fixture_text(OWN_SYSTEM), member)
    backdate_all(1)
    result = submit(compact_without_page_name(), member)
    assert result.paste.result[-1]["status"] == "skipped"
    assert "mehrere Planeten" in result.paste.result[-1]["message"]
    assert PlanetStatus.objects.count() == 2


def test_compact_sidebar_without_known_planet_asks_for_home_planet(member):
    result = submit(fixture_text(COMPACT), member)
    assert result.paste.result[-1]["status"] == "skipped"
    assert PlanetStatus.objects.count() == 0


def test_paste_page_asks_for_a_planet_until_one_is_known(member, member_client):
    hint = "iudb kennt noch keinen deiner Planeten"
    assert hint in member_client.get(reverse("paste_new")).content.decode()
    response = member_client.post(reverse("paste_new"), {"text": fixture_text(COMPACT)})
    assert hint in response.content.decode()  # the sidebar could not be assigned
    member.home_planet = "3:42:3"
    member.save()
    assert hint not in member_client.get(reverse("paste_new")).content.decode()
    member.home_planet = ""
    member.save()
    submit(fixture_text(OVERVIEW), member)  # old layout: planet known from the sidebar
    assert hint not in member_client.get(reverse("paste_new")).content.decode()


def backdate_all(days):
    """Move every stored snapshot back in time, so the next paste is newer."""
    PlanetStatus.objects.update(seen_at=timezone.now() - timedelta(days=days))


def test_latest_snapshot_wins(member):
    old = submit(fixture_text(OVERVIEW), member).paste
    new = submit(fixture_text(OVERVIEW).replace("7163", "9999"), member).paste
    assert PlanetStatus.objects.get(is_latest=True).paste == new
    # reprocessing the older paste does not make it the latest again
    Paste.objects.filter(pk=old.pk).update(submitted_at=timezone.now() - timedelta(days=1))
    old.refresh_from_db()
    process(old)
    assert PlanetStatus.objects.get(is_latest=True).paste == new


# --- overview page ------------------------------------------------------------------------------


def test_economy_overview(member_client, member):
    submit(fixture_text(OVERVIEW), member)
    content = member_client.get(reverse("economy_overview")).content.decode()
    assert "3:42:3" in content and "Eisen" in content and "7.163" in content and "+330,0/h" in content


def overview_rows(client, sort=""):
    response = client.get(reverse("economy_overview"), {"sort": sort} if sort else {})
    return [row["status"] for member in response.context["members"] for row in member["rows"]]


def test_economy_overview_sorting(member_client, member, make_user):
    submit(fixture_text(OVERVIEW), member)  # 3:42:3, Eisen +330/h
    other = make_user("zweiter")
    submit(fixture_text(OWN_SYSTEM), other)  # 3:42:8, newer
    rates = {s.coords: s.resources["eisen"]["per_hour"] for s in PlanetStatus.objects.all()}
    by_rate = sorted(rates, key=rates.get, reverse=True)
    assert [s.coords for s in overview_rows(member_client, "eisen")] == by_rate
    assert [s.coords for s in overview_rows(member_client, "-eisen")] == by_rate[::-1]
    assert [s.coords for s in overview_rows(member_client, "stand")] == ["3:42:3", "3:42:8"]  # oldest first
    assert [s.user for s in overview_rows(member_client)] == [member, other]  # members A-Z
    assert [s.user for s in overview_rows(member_client, "unsinn")] == [member, other]
    content = member_client.get(reverse("economy_overview"), {"sort": "eisen"}).content.decode()
    assert 'href="?sort=-eisen" class="sort-active"' in content  # second click reverses


def test_economy_overview_colours_the_age_of_a_snapshot(member_client, member):
    submit(fixture_text(OVERVIEW), member)
    assert 'class="age-fresh"' in member_client.get(reverse("economy_overview")).content.decode()
    PlanetStatus.objects.update(seen_at=timezone.now() - timedelta(days=3))
    assert 'class="age-medium"' in member_client.get(reverse("economy_overview")).content.decode()
    PlanetStatus.objects.update(seen_at=timezone.now() - timedelta(days=5))
    assert 'class="age-old"' in member_client.get(reverse("economy_overview")).content.decode()


def test_fp_per_hour_is_global_not_summed(member_client, member):
    submit(fixture_text(OVERVIEW), member)  # 487,31 FP/h
    submit(fixture_text(OWN_SYSTEM), member)  # 508,5 FP/h, newer
    statuses = PlanetStatus.objects.filter(user=member, is_latest=True)
    assert statuses.count() == 2
    newest = statuses.order_by("-seen_at", "-pk").first().fp_per_hour
    response = member_client.get(reverse("economy_overview"))
    assert response.context["fp_total"] == newest == PlanetStatus.research_rate(member)


def test_member_with_several_planets_gets_a_collapsible_summary(member_client, member):
    submit(fixture_text(OVERVIEW), member)  # 3:42:3
    submit(fixture_text(OWN_SYSTEM), member)  # 3:42:8
    response = member_client.get(reverse("economy_overview"))
    (group,) = response.context["members"]
    assert len(group["rows"]) == 2 and not any(row["first"] for row in group["rows"])
    iron = [column for column, _ in response.context["columns"]].index("eisen")
    assert group["totals"][iron]["amount"] == sum(s.resources["eisen"]["amount"] for s in PlanetStatus.objects.all())
    assert group["oldest"] == min(s.seen_at for s in PlanetStatus.objects.all())
    content = response.content.decode()
    assert f'data-toggle-group="planets-{member.pk}"' in content and 'class="member-planet"' in content
    assert "2 Planeten" in content


def test_guests_need_the_site_setting(client, guest):
    client.force_login(guest)
    assert client.get(reverse("economy_overview")).status_code == 403
    assert client.get(reverse("transfer_list")).status_code == 403
    assert "Wirtschaft</a>" not in client.get(reverse("home")).content.decode()
    site = SiteSettings.load()
    site.guests_see_economy = True
    site.save()
    assert client.get(reverse("economy_overview")).status_code == 200
    assert client.get(reverse("transfer_list")).status_code == 200


# --- transport reports --------------------------------------------------------------------------


def test_transport_report_parser():
    text = fixture_text(TRANSPORT)
    assert detect(text).key == "transport_report"
    (record,) = TransportReportParser().parse(text).records
    data = record.data
    assert (data["sender"], data["receiver"], data["start"], data["target"]) == (
        "SpielerA",
        "SpielerB",
        [3, 94, 3],
        [3, 42, 3],
    )
    assert data["sent_at"].strftime("%d.%m.%Y %H:%M:%S") == "09.12.2026 02:06:24"
    assert data["status"] == "Fracht vollständig übergeben" and data["mission"] == "Eingehend"
    assert data["cargo"] == [{"resource": "Chemische Elemente", "delivered": 1000, "expired": 0, "returned": 0}]


def test_transport_is_stored_once(make_user):
    sender, receiver = make_user("SpielerA"), make_user("spielerb")
    first = submit(fixture_text(TRANSPORT), receiver).paste
    # the sender pastes the same transport from their own report
    submit(fixture_text(TRANSPORT).replace("Eingehend", "Ausgehend"), sender)
    transfer = Transfer.objects.get()
    assert (transfer.sender, transfer.receiver, transfer.paste) == (sender, receiver, first)
    (item,) = transfer.items.all()
    assert (item.resource.key, item.delivered) == ("chemie", 1000)


def _order(user, quantity=1500):
    order = Order.objects.create(requester=user, galaxy=3, system=42, position=3)
    OrderLine.objects.create(order=order, resource=Resource.for_name("Chemie"), quantity=quantity)
    return order


def test_transport_is_booked_on_matching_order(make_user):
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    order = _order(receiver)
    paste = submit(fixture_text(TRANSPORT), receiver).paste
    delivery = Delivery.objects.get()
    assert (delivery.supplier, delivery.quantity, delivery.line.order) == (sender, 1000, order)
    assert "Bestellung #" in paste.result[0]["message"]
    # reparse and the other side's paste book nothing more
    process(paste)
    submit(fixture_text(TRANSPORT).replace("Eingehend", "Ausgehend"), sender)
    assert Delivery.objects.count() == 1


def test_transport_booking_is_capped_and_completes_order(make_user):
    make_user("SpielerA")
    order = _order(make_user("SpielerB"), quantity=600)
    submit(fixture_text(TRANSPORT), order.requester)
    order.refresh_from_db()
    assert Delivery.objects.get().quantity == 600
    assert order.status == Order.Status.DONE


def test_transport_not_booked_from_unknown_sender(make_user):
    receiver = make_user("SpielerB")
    _order(receiver)
    submit(fixture_text(TRANSPORT), receiver)
    assert not Delivery.objects.exists()  # SpielerA is no member


def test_transport_fills_open_orders_oldest_first(make_user):
    """1000 Chemie: the older order needs 600, the newer one gets the remaining 400."""
    make_user("SpielerA")
    receiver = make_user("SpielerB")
    older, newer = _order(receiver, quantity=600), _order(receiver, quantity=1500)
    elsewhere = Order.objects.create(requester=receiver, galaxy=3, system=42, position=4)
    OrderLine.objects.create(order=elsewhere, resource=Resource.for_name("Chemie"), quantity=500)
    paste = submit(fixture_text(TRANSPORT), receiver).paste
    assert Delivery.objects.get(line__order=older).quantity == 600
    assert Delivery.objects.get(line__order=newer).quantity == 400
    assert not Delivery.objects.filter(line__order=elsewhere).exists()
    older.refresh_from_db(), newer.refresh_from_db()
    assert older.status == Order.Status.DONE and newer.status == Order.Status.OPEN
    message = paste.result[0]["message"]
    assert f"Bestellung #{older.pk}: 600 Chemie; #{newer.pk}: 400 Chemie" in message


def test_own_transport_is_not_booked_on_own_order(client, make_user):
    """SpielerB sends from one of their planets to another with an open order: no delivery."""
    receiver = make_user("SpielerB")
    order = _order(receiver)
    own = fixture_text(TRANSPORT).replace("SpielerA", "SpielerB")
    paste = submit(own, receiver).paste
    assert not Delivery.objects.exists()
    assert "Bestellung" not in paste.result[0]["message"]
    client.force_login(receiver)
    (shown,) = client.get(reverse("transfer_list"), {"period": "all"}).context["recent"]
    assert shown.assign_orders == []
    _assign(client, Transfer.objects.get(), order)
    assert not Delivery.objects.exists()


# --- assigning transfers to orders by hand ------------------------------------------------------


def _unbooked_transfer(make_user, quantity=1500):
    """SpielerA's 1000 Chemie to SpielerB arrived before SpielerB ordered: nothing is booked."""
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    submit(fixture_text(TRANSPORT), receiver)
    return Transfer.objects.get(), _order(receiver, quantity=quantity), sender, receiver


def _assign(client, transfer, order):
    return client.post(reverse("transfer_assign", args=[transfer.pk]), {"order": order.pk, "period": "all"})


def test_transfer_list_offers_open_orders_to_assign(client, make_user):
    transfer, order, sender, receiver = _unbooked_transfer(make_user)
    client.force_login(receiver)
    (shown,) = [t for t in client.get(reverse("transfer_list"), {"period": "all"}).context["recent"]]
    assert shown.assign_orders == [order]
    assert reverse("transfer_assign", args=[transfer.pk]) in client.get(reverse("transfer_list")).content.decode()
    client.force_login(make_user("dritter"))  # neither side nor manager
    (shown,) = client.get(reverse("transfer_list"), {"period": "all"}).context["recent"]
    assert shown.assign_orders == []


def test_sender_assigns_transfer_to_order(client, make_user):
    transfer, order, sender, receiver = _unbooked_transfer(make_user, quantity=600)
    client.force_login(sender)
    response = _assign(client, transfer, order)
    assert response.status_code == 302 and response.url.endswith("?period=all")
    delivery = Delivery.objects.get()
    assert (delivery.supplier, delivery.quantity, delivery.transfer) == (sender, 600, transfer)
    order.refresh_from_db()
    assert order.status == Order.Status.DONE
    assert AuditEvent.objects.filter(action="order.delivery").exists()
    # the 400 left fit a second order; the done one is no longer offered
    second = _order(receiver, quantity=1000)
    (shown,) = client.get(reverse("transfer_list"), {"period": "all"}).context["recent"]
    assert shown.assign_orders == [second]
    _assign(client, transfer, second)
    assert Delivery.objects.get(line__order=second).quantity == 400
    (shown,) = client.get(reverse("transfer_list"), {"period": "all"}).context["recent"]
    assert shown.assign_orders == []  # nothing left


def test_assign_refuses_others_and_foreign_orders(client, make_user):
    transfer, order, sender, receiver = _unbooked_transfer(make_user)
    client.force_login(make_user("dritter"))
    _assign(client, transfer, order)
    foreign = _order(sender)  # an order of the sender, not the receiver
    client.force_login(receiver)
    _assign(client, transfer, foreign)
    order.status = Order.Status.DONE
    order.save()
    _assign(client, transfer, order)  # no longer open
    client.post(reverse("transfer_assign", args=[transfer.pk]), {"order": "x"})
    assert not Delivery.objects.exists()


def test_requester_deletes_wrong_booking_and_assigns_again(client, make_user):
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    wrong = _order(receiver)
    submit(fixture_text(TRANSPORT), receiver)
    right = _order(receiver)
    booked = Delivery.objects.get(line__order=wrong)
    client.force_login(receiver)  # not the supplier, but the report booked it on their order
    client.post(reverse("delivery_delete", args=[booked.pk]))
    assert not Delivery.objects.exists()
    _assign(client, Transfer.objects.get(), right)
    assert Delivery.objects.get().line.order == right
    manual = Delivery.objects.create(line=right.lines.get(), supplier=sender, quantity=1)
    client.post(reverse("delivery_delete", args=[manual.pk]))  # booked by hand: only the supplier
    assert Delivery.objects.filter(pk=manual.pk).exists()


def _claim(provider, claimer, quantity, galaxy=3, system=42, position=3):
    offer = Offer.objects.create(provider=provider, galaxy=3, system=94, position=3)
    line = OfferLine.objects.create(offer=offer, resource=Resource.for_name("Chemie"), quantity=2000)
    return OfferClaim.objects.create(
        line=line, claimer=claimer, galaxy=galaxy, system=system, position=position, quantity=quantity
    )


def test_transport_marks_claim_sent_before_booking_orders(make_user):
    """SpielerA sends 1000 Chemie to SpielerB at 3:42:3: a claim of 400 uses that first."""
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    fits = _claim(sender, receiver, 400)
    too_big = _claim(sender, receiver, 900)  # the 600 left do not cover it
    elsewhere = _claim(sender, receiver, 100, position=4)  # another planet
    order = _order(receiver)
    paste = submit(fixture_text(TRANSPORT), receiver).paste
    for claim in (fits, too_big, elsewhere):
        claim.refresh_from_db()
    transfer = Transfer.objects.get()
    assert fits.sent_at == transfer.sent_at and fits.transfer == transfer
    assert too_big.sent_at is None and elsewhere.sent_at is None
    assert Delivery.objects.get(line__order=order).quantity == 600  # only what the claim left
    assert "als verschickt markiert: 400 Chemie" in paste.result[0]["message"]
    process(paste)  # reparse marks and books nothing more
    assert OfferClaim.objects.filter(sent_at__isnull=False).count() == 1 and Delivery.objects.count() == 1


def test_transport_from_someone_else_does_not_mark_claim(make_user):
    make_user("SpielerA")
    claim = _claim(make_user("anbieter"), make_user("SpielerB"), 400)
    submit(fixture_text(TRANSPORT), claim.claimer)
    claim.refresh_from_db()
    assert claim.sent_at is None


def test_transport_links_delivery_booked_by_hand(make_user):
    """A delivery the sender booked by hand gets the report; only the rest is booked anew."""
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    order = _order(receiver, quantity=1500)
    manual = Delivery.objects.create(line=order.lines.get(), supplier=sender, quantity=700)
    other = Delivery.objects.create(line=order.lines.get(), supplier=make_user("dritter"), quantity=100)
    paste = submit(fixture_text(TRANSPORT), receiver).paste
    manual.refresh_from_db(), other.refresh_from_db()
    transfer = Transfer.objects.get()
    assert manual.transfer == transfer and other.transfer is None
    assert "Von Hand gemeldete Lieferungen zu Bestellung" in paste.result[0]["message"]
    (new,) = Delivery.objects.filter(transfer=transfer).exclude(pk=manual.pk)
    assert new.quantity == 300  # 1000 transported, 700 already booked
    assert order.lines.get().delivered == 1100


def test_ship_transfer_links_delivery_that_completed_the_order(member_client, make_user):
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    order = _ship_order(receiver, _kis(Stahl=1200), quantity=1)
    manual = Delivery.objects.create(line=order.lines.get(), supplier=sender, quantity=1)
    order.refresh_status()
    assert order.status == Order.Status.DONE
    submit(fixture_text(SHIP_TRANSFER), sender)
    manual.refresh_from_db()
    assert manual.transfer == Transfer.objects.get() and Delivery.objects.count() == 1
    site = SiteSettings.load()
    site.transfer_weights = "Stahl = 1\nBevölkerung = 0"
    site.save()
    senders = member_client.get(reverse("transfer_list"), {"period": "all"}).context["senders"]
    assert [(name, points) for name, _, points, *_ in senders] == [("SpielerB", 1200)]


def test_deleted_booking_is_not_recreated_by_reparse(client, make_user):
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    _order(receiver)
    paste = submit(fixture_text(TRANSPORT), receiver).paste
    client.force_login(sender)
    client.post(reverse("delivery_delete", args=[Delivery.objects.get().pk]))
    process(paste)
    assert not Delivery.objects.exists()


def test_transfer_list(member_client, make_user):
    make_user("SpielerA"), make_user("SpielerB")
    submit(fixture_text(TRANSPORT), make_user("dritter"))
    content = member_client.get(reverse("transfer_list"), {"period": "all"}).content.decode()
    assert "SpielerA" in content and "1.000" in content and "Chemie" in content
    recent = member_client.get(reverse("transfer_list"), {"period": "7"})
    assert recent.status_code == 200


def test_transfer_ranking_weights_resources(member_client, make_user):
    """Points are amount × factor of the resource; the ranking is sorted by them."""
    make_user("SpielerA"), make_user("SpielerB")
    submit(fixture_text(TRANSPORT), make_user("dritter"))  # SpielerA → SpielerB: 1000 Chemie
    other = fixture_text(TRANSPORT).replace("SpielerA", "SpielerC").replace("Chemische Elemente\t1.000", "Eisen\t2.500")
    submit(other, make_user("vierter"))  # SpielerC → SpielerB: 2500 Eisen
    site = SiteSettings.load()
    site.transfer_weights = "Eisen = 1\nChemie = 3"
    site.save()
    response = member_client.get(reverse("transfer_list"), {"period": "all"})
    senders = response.context["senders"]
    assert [(name, points) for name, _, points, *_ in senders] == [("SpielerA", 3000), ("SpielerC", 2500)]
    receivers = response.context["receivers"]
    assert receivers[0][0] == "SpielerB" and receivers[0][2] == 5500
    body = response.content.decode()
    assert "Chemie 3" in body and "Punkte" in body
    site.transfer_weights = "Chemie = 0,5"
    site.save()
    senders = member_client.get(reverse("transfer_list"), {"period": "all"}).context["senders"]
    assert [name for name, *_ in senders] == ["SpielerC", "SpielerA"]  # Eisen counts 1 when unnamed


def test_transfer_balance(member_client, make_user):
    """Balance = sent minus received, in points and per resource; own transports do not count."""
    make_user("SpielerA"), make_user("SpielerB")
    text = fixture_text(TRANSPORT)
    submit(text, make_user("dritter"))  # SpielerA → SpielerB: 1000 Chemie
    back = text.replace("SpielerA", "SpielerX").replace("SpielerB", "SpielerA").replace("SpielerX", "SpielerB")
    submit(back.replace("Chemische Elemente\t1.000", "Eisen\t400"), make_user("vierter"))  # B → A: 400 Eisen
    own = text.replace("SpielerB", "SpielerA").replace("Chemische Elemente\t1.000", "Eisen\t9.000")
    submit(own, make_user("fuenfter"))  # SpielerA → SpielerA: between own planets
    site = SiteSettings.load()
    site.transfer_weights = "Eisen = 1\nChemie = 3"
    site.save()
    response = member_client.get(reverse("transfer_list"), {"period": "all"})
    columns, balances = response.context["balance_columns"], response.context["balances"]
    rows = {name: (dict(zip(columns, values, strict=True)), points) for name, values, points, *_ in balances}
    assert [name for name, *_ in balances] == ["SpielerA", "SpielerB"]
    assert rows["SpielerA"] == ({"Eisen": -400, "Chemie": 1000}, 2600)
    assert rows["SpielerB"] == ({"Eisen": 400, "Chemie": -1000}, -2600)
    assert "+2.600" in response.content.decode() and "Bilanz" in response.content.decode()


def test_own_transports_do_not_count_in_rankings(member_client, make_user):
    """Transports between one's own planets are listed but left out of all three rankings."""
    make_user("SpielerA"), make_user("SpielerB")
    text = fixture_text(TRANSPORT)
    submit(text, make_user("dritter"))  # SpielerA → SpielerB: 1000 Chemie
    own = text.replace("SpielerB", "SpielerA").replace("Chemische Elemente\t1.000", "Eisen\t9.000")
    submit(own, make_user("vierter"))  # SpielerA → SpielerA: 9000 Eisen
    response = member_client.get(reverse("transfer_list"), {"period": "all"})
    assert response.context["sender_columns"] == ["Chemie"]
    assert [(name, values) for name, values, *_ in response.context["senders"]] == [("SpielerA", [1000])]
    assert [(name, values) for name, values, *_ in response.context["receivers"]] == [("SpielerB", [1000])]
    assert "Eisen" not in response.context["balance_columns"]
    assert len(response.context["recent"]) == 2


# --- ship transfer reports ----------------------------------------------------------------------

KIS = "KIS-01 (Systemkolonieschiff)"


def _kis(**costs):
    ship = TechItem.objects.create(name=KIS, slug="kis-01-systemkolonieschiff", kind=TechItem.Kind.SHIP)
    for name, amount in costs.items():
        Cost.objects.create(item=ship, resource=Resource.for_name(name), amount=amount)
    return ship


def test_ship_transfer_report_parser():
    text = fixture_text(SHIP_TRANSFER)
    assert detect(text).key == "ship_transfer_report"
    (record,) = ShipTransferReportParser().parse(text).records
    data = record.data
    assert record.kind == "transport" and not record.warnings
    assert (data["sender"], data["receiver"], data["start"], data["target"]) == (
        "SpielerB",
        "SpielerA",
        [3, 42, 3],
        [3, 94, 3],
    )
    assert data["sent_at"].strftime("%d.%m.%Y %H:%M:%S") == "20.12.2026 17:07:21"
    assert data["status"] == "Schiffe erfolgreich übergeben" and data["mission"] == "Ausgehend"
    assert data["cargo"] == [{"resource": "Bevölkerung", "delivered": 85, "expired": 0, "returned": 0}]
    assert data["ships"] == [{"name": KIS, "count": 1, "crew": 50}]


def test_ship_transfer_without_cargo_and_with_wrong_count():
    text = fixture_text(SHIP_TRANSFER)
    start, end = text.index("Entladung am Zielplaneten"), text.index("Schiffe und Besatzung")
    text = (text[:start] + text[end:]).replace("Schiffe: 1 ·", "Schiffe: 2 ·")
    (record,) = ShipTransferReportParser().parse(text).records
    assert record.data["cargo"] == [] and record.data["ships"] == [{"name": KIS, "count": 1, "crew": 50}]
    assert record.warnings == ["Laut Bericht 2 Schiffe, gefunden 1."]


def test_failed_ship_transfer_is_recognized_and_books_nothing(make_user):
    """ "Schiffsübergabe nicht möglich – Rückflug": no receiver, a reason, and nothing to book."""
    text = fixture_text(SHIP_TRANSFER_FAILED)
    assert detect(text).key == "ship_transfer_report"
    (record,) = ShipTransferReportParser().parse(text).records
    data = record.data
    assert data["failed"] is True and not record.warnings
    assert data["failure_reason"] == "Die Übergabe an einen fremden Planeten ist nicht erlaubt."
    assert (data["sender"], data["receiver"], data["start"], data["target"]) == ("SpielerB", "", [3, 42, 3], [3, 94, 3])
    assert sum(ship["count"] for ship in data["ships"]) == 4 and sum(s["crew"] for s in data["ships"]) == 40

    sender = make_user("SpielerB")
    paste = submit(text, sender).paste
    assert paste.status == Paste.Status.OK
    assert paste.result[0]["status"] == "skipped" and "gescheitert" in paste.result[0]["message"]
    assert "Nichts gebucht" in paste.result[0]["message"] and not Transfer.objects.exists()


def test_ship_transfer_with_return_flight_is_not_failed():
    text = fixture_text(SHIP_TRANSFER)
    status = "Schiffe erfolgreich übergeben"
    assert status in text
    (record,) = ShipTransferReportParser().parse(text.replace(status, f"{status} – Rückflug der Transporter")).records
    assert "failed" not in record.data and record.data["receiver"]


def test_ship_transfer_is_stored_once_with_ships(make_user):
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    ship = _kis()
    paste = submit(fixture_text(SHIP_TRANSFER), sender).paste
    submit(fixture_text(SHIP_TRANSFER).replace("Ausgehend", "Eingehend"), receiver)
    transfer = Transfer.objects.get()
    assert (transfer.sender, transfer.receiver, transfer.target) == (sender, receiver, "3:94:3")
    (row,) = transfer.ships.all()
    assert (row.ship, row.ship_name, row.count, row.crew) == (ship, KIS, 1, 50)
    (item,) = transfer.items.all()
    assert (item.resource.key, item.delivered) == ("bevoelkerung", 85)
    assert paste.result[0]["message"].startswith("Schiffsübergabe ")


def test_ship_transfer_links_ship_pasted_later(make_user):
    paste = submit(fixture_text(SHIP_TRANSFER), make_user("SpielerB")).paste
    assert TransferShip.objects.get().ship is None
    ship = _kis()
    process(paste)
    assert TransferShip.objects.get().ship == ship


def _ship_order(user, ship, quantity=2):
    order = Order.objects.create(requester=user, galaxy=3, system=94, position=3)
    OrderLine.objects.create(order=order, ship=ship, quantity=quantity)
    return order


def test_ship_transfer_is_booked_on_ship_order(make_user):
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    order = _ship_order(receiver, _kis())
    paste = submit(fixture_text(SHIP_TRANSFER), sender).paste
    delivery = Delivery.objects.get()
    assert (delivery.supplier, delivery.quantity, delivery.line.order) == (sender, 1, order)
    assert f"1 {KIS}" in paste.result[0]["message"]
    process(paste)
    assert Delivery.objects.count() == 1


def test_ship_transfer_marks_ship_claim_sent(make_user):
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    ship = _kis()
    offer = Offer.objects.create(provider=sender, galaxy=3, system=42, position=3)
    line = OfferLine.objects.create(offer=offer, ship=ship, quantity=3)
    claim = OfferClaim.objects.create(line=line, claimer=receiver, galaxy=3, system=94, position=3, quantity=1)
    submit(fixture_text(SHIP_TRANSFER), sender)
    claim.refresh_from_db()
    assert claim.transfer == Transfer.objects.get() and claim.sent_at is not None


def test_ship_transfer_links_claim_marked_sent_by_hand(member_client, make_user):
    """A claim marked as sent before the report was pasted gets the report; the ship then counts."""
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    ship = _kis(Stahl=1200)
    offer = Offer.objects.create(provider=sender, galaxy=3, system=42, position=3)
    line = OfferLine.objects.create(offer=offer, ship=ship, quantity=1)
    claim = OfferClaim.objects.create(
        line=line, claimer=receiver, galaxy=3, system=94, position=3, quantity=1, sent_at=timezone.now()
    )
    paste = submit(fixture_text(SHIP_TRANSFER), sender).paste
    claim.refresh_from_db()
    transfer = Transfer.objects.get()
    assert claim.transfer == transfer and claim.sent_at == transfer.sent_at
    assert "mit dem Bericht verknüpft (schon als verschickt markiert)" in paste.result[0]["message"]
    site = SiteSettings.load()
    site.transfer_weights = "Stahl = 1\nBevölkerung = 1"
    site.save()
    senders = member_client.get(reverse("transfer_list"), {"period": "all"}).context["senders"]
    assert senders[0][0] == "SpielerB" and senders[0][2] == 1200 + 85


def _closed_ship_offer(sender, ship, created="2026-12-19T12:00:00+00:00"):
    offer = Offer.objects.create(
        provider=sender, galaxy=3, system=42, position=3, status=Offer.Status.DONE, closed_by=sender
    )
    Offer.objects.filter(pk=offer.pk).update(created_at=created)
    return offer, OfferLine.objects.create(offer=offer, ship=ship, quantity=1)


def _assign_recipient(client, offer, line, recipient, target="3:94:3", quantity=1):
    data = {"recipient": recipient.pk, "target": target, f"line_{line.pk}": quantity}
    return client.post(reverse("offer_assign", args=[offer.pk]), data, follow=True).content.decode()


def test_assigned_recipient_after_the_report_counts_in_ranking(client, make_user):
    """The member never claimed the ship: the provider names them, even on a closed offer."""
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    offer, line = _closed_ship_offer(sender, _kis(Stahl=1200))
    submit(fixture_text(SHIP_TRANSFER), sender)
    client.force_login(sender)
    assert "Empfänger zuweisen" in client.get(offer.get_absolute_url()).content.decode()
    body = _assign_recipient(client, offer, line, receiver)
    claim, transfer = OfferClaim.objects.get(), Transfer.objects.get()
    assert (claim.claimer, claim.transfer, claim.sent_at) == (receiver, transfer, transfer.sent_at)
    assert "liegt schon vor" in body and "Empfänger zuweisen" not in body  # nothing left
    senders = client.get(reverse("transfer_list"), {"period": "all"}).context["senders"]
    assert senders[0][0] == "SpielerB" and senders[0][4] == [(1, KIS)]


def test_assigned_recipient_before_the_report(client, make_user):
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    offer, line = _closed_ship_offer(sender, _kis())
    client.force_login(sender)
    assert "Noch kein passender Bericht" in _assign_recipient(client, offer, line, receiver)
    assert OfferClaim.objects.get().sent_at is None
    submit(fixture_text(SHIP_TRANSFER), sender)
    assert OfferClaim.objects.get().transfer == Transfer.objects.get()


@pytest.mark.parametrize(("target", "created"), [("3:94:4", "2026-12-19"), ("3:94:3", "2026-12-24")])
def test_claim_ignores_report_to_other_planet_or_before_the_offer(client, make_user, target, created):
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    offer, line = _closed_ship_offer(sender, _kis(), created=f"{created}T12:00:00+00:00")
    submit(fixture_text(SHIP_TRANSFER), sender)
    client.force_login(sender)
    _assign_recipient(client, offer, line, receiver, target=target)
    assert OfferClaim.objects.get().transfer is None


def test_report_covers_only_one_later_claim(client, make_user):
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    offer, line = _closed_ship_offer(sender, _kis())
    OfferLine.objects.filter(pk=line.pk).update(quantity=2)
    submit(fixture_text(SHIP_TRANSFER), sender)
    client.force_login(sender)
    _assign_recipient(client, offer, line, receiver)
    _assign_recipient(client, offer, line, receiver)
    assert [claim.transfer_id is not None for claim in OfferClaim.objects.order_by("pk")] == [True, False]


def test_claim_with_a_report_is_not_linked_again(make_user):
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    claim = _claim(sender, receiver, 400)
    submit(fixture_text(TRANSPORT), receiver)
    first = Transfer.objects.get()
    later = fixture_text(TRANSPORT).replace("02:06:24", "03:06:24")
    submit(later, receiver)
    claim.refresh_from_db()
    assert claim.transfer == first


def test_ships_count_in_rankings_only_when_they_settle_something(member_client, make_user):
    """A booked ship counts with its build costs; an unbooked hand-over is only listed."""
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    ship = _kis(Stahl=1200, Chemie=500)
    submit(fixture_text(SHIP_TRANSFER), sender)  # no order: listed, not ranked (population counts)
    response = member_client.get(reverse("transfer_list"), {"period": "all"})
    assert response.context["sender_columns"] == ["Bevölkerung"]
    assert KIS in response.content.decode()

    Transfer.objects.all().delete()
    _ship_order(receiver, ship)
    submit(fixture_text(SHIP_TRANSFER), sender)
    site = SiteSettings.load()
    site.transfer_weights = "Stahl = 2\nChemie = 3\nBevölkerung = 0"
    site.save()
    response = member_client.get(reverse("transfer_list"), {"period": "all"})
    columns = response.context["sender_columns"]
    ((name, values, points, ship_points, ships, treasury_points),) = response.context["senders"]
    assert name == "SpielerB" and points == 1200 * 2 + 500 * 3
    assert (ship_points, ships, treasury_points) == (1200 * 2 + 500 * 3, [(1, KIS)], 0)
    assert dict(zip(columns, values, strict=True)) == {"Stahl": 1200, "Chemie": 500, "Bevölkerung": 85}
    balances = {row[0]: row[2] for row in response.context["balances"]}
    assert balances == {"SpielerB": 3900, "SpielerA": -3900}


# --- ship values in the transfer ranking ------------------------------------------------------------


def _ranked_ship_transfer(make_user, **costs):
    """A ship transfer of one KIS-01 that settles an order; weights Stahl 2, Chemie 3, population 0."""
    sender, receiver = make_user("SpielerB"), make_user("SpielerA")
    ship = _kis(**costs)
    _ship_order(receiver, ship)
    submit(fixture_text(SHIP_TRANSFER), sender)
    site = SiteSettings.load()
    site.transfer_weights = "Stahl = 2\nChemie = 3\nBevölkerung = 0"
    site.save()
    return ship


def _sender_points(client):
    senders = client.get(reverse("transfer_list"), {"period": "all"}).context["senders"]
    return {row[0]: row[2] for row in senders}


def _post_values(client, ship, mode, **amounts):
    data = {f"mode-{ship.pk}": mode}
    for name, amount in amounts.items():
        data[f"cost-{ship.pk}-{Resource.for_name(name).pk}"] = amount
    return client.post(reverse("ship_values"), data)


def test_ship_values_page_is_for_admins_only(member_client):
    assert member_client.get(reverse("ship_values")).status_code == 403


def test_ship_values_page_shows_build_costs(admin_client, make_user):
    _ranked_ship_transfer(make_user, Stahl=1200, Chemie=500)
    response = admin_client.get(reverse("ship_values"))
    assert response.status_code == 200
    (row,) = response.context["rows"]
    assert row["mode"] == ShipValue.Mode.STANDARD and row["points"] == 1200 * 2 + 500 * 3
    assert 'placeholder="1.200"' in response.content.decode()


def test_own_values_replace_build_costs_in_the_ranking(admin_client, make_user):
    ship = _ranked_ship_transfer(make_user, Stahl=1200, Chemie=500)
    response = _post_values(admin_client, ship, "custom", Stahl="1.000", Chemie="")
    assert response.status_code == 302
    value = ShipValue.objects.get(ship=ship)
    assert value.mode == ShipValue.Mode.CUSTOM
    assert {(c.resource.name, c.amount) for c in value.costs.all()} == {("Stahl", 1000)}
    # an empty field keeps the tech tree cost
    assert _sender_points(admin_client) == {"SpielerB": 1000 * 2 + 500 * 3}
    event = AuditEvent.objects.get(action="transfer.ship_values")
    assert KIS in event.message and "eigene Werte (Stahl 1.000)" in event.data[KIS]
    # 0 drops a resource; the tech tree stays as it is
    _post_values(admin_client, ship, "custom", Stahl="1000", Chemie="0")
    assert _sender_points(admin_client) == {"SpielerB": 1000 * 2}
    assert Cost.objects.get(item=ship, resource__key="chemie").amount == 500


def test_excluded_ship_counts_nothing_and_keeps_its_values(admin_client, make_user):
    ship = _ranked_ship_transfer(make_user, Stahl=1200, Chemie=500)
    _post_values(admin_client, ship, "custom", Stahl="1000")
    _post_values(admin_client, ship, "excluded")
    assert _sender_points(admin_client) == {"SpielerB": 0}  # population counts 0, the ship nothing
    assert ShipValue.objects.get(ship=ship).costs.count() == 1
    _post_values(admin_client, ship, "standard")
    assert not ShipValue.objects.exists()
    assert _sender_points(admin_client) == {"SpielerB": 1200 * 2 + 500 * 3}


def test_ship_value_for_unknown_costs(admin_client, make_user):
    ship = _ranked_ship_transfer(make_user)
    assert _sender_points(admin_client) == {"SpielerB": 0}
    Resource.for_name("Stahl")  # a weighted resource is a column even when no ship costs it
    _post_values(admin_client, ship, "custom", Stahl="500")
    assert _sender_points(admin_client) == {"SpielerB": 1000}


def test_invalid_ship_value_saves_nothing(admin_client, make_user):
    ship = _ranked_ship_transfer(make_user, Stahl=1200)
    response = _post_values(admin_client, ship, "custom", Stahl="viel")
    assert response.status_code == 200
    assert "keine ganze Zahl" in response.content.decode()
    assert not ShipValue.objects.exists()


def test_unchanged_ship_values_are_not_logged(admin_client, make_user):
    ship = _ranked_ship_transfer(make_user, Stahl=1200)
    _post_values(admin_client, ship, "standard")
    assert not AuditEvent.objects.filter(action="transfer.ship_values").exists()


# --- alliance treasury in the transfer ranking ------------------------------------------------------


def _booking(kind, member, amount, days_ago=1):
    TreasuryTransaction.objects.create(
        key=f"{kind}-{member}-{amount}-{days_ago}",
        kind=kind,
        member_name=member,
        booked_at=timezone.now() - timedelta(days=days_ago),
        amount=Decimal(str(amount)),
    )


def test_payout_belongs_to_its_receiver_in_the_rankings(member_client):
    """A payout "SpielerB → SpielerA": SpielerB only confirmed it, SpielerA got the credits."""
    site = SiteSettings.load()
    site.transfer_weights = "Credits = 0.5"
    site.save()
    _booking("Auszahlung", "SpielerB → SpielerA", -2)
    _booking("Auszahlung", "SpielerB → SpielerB", -600)
    context = member_client.get(reverse("transfer_list")).context
    receivers = {row[0]: row[2] for row in context["receivers"]}
    assert receivers == {"SpielerA": 1, "SpielerB": 300}
    names = {row[0] for key in ("senders", "receivers", "balances") for row in context[key]}
    assert not any("→" in name for name in names)


def test_payouts_from_the_treasury_page_link_the_receiver(make_user):
    """Real copy (anonymized): four payouts, three to the one who paid them out, one to SpielerA."""
    payer, receiver = make_user("SpielerB"), make_user("SpielerA")
    submit(fixture_text("alliance_treasury_payouts_2026-12-18.txt"), payer)
    payouts = TreasuryTransaction.objects.filter(kind="Auszahlung")
    assert (
        sorted(payouts.values_list("member_name", flat=True)) == ["SpielerB → SpielerA"] + ["SpielerB → SpielerB"] * 3
    )
    assert payouts.get(member_name="SpielerB → SpielerA").member == receiver
    assert set(payouts.exclude(member_name="SpielerB → SpielerA").values_list("member", flat=True)) == {payer.pk}


def test_treasury_bookings_count_as_credits_in_the_rankings(member_client):
    site = SiteSettings.load()
    site.transfer_weights = "Credits = 0.5"
    site.save()
    _booking("Einzahlung", "SpielerA", 1000)
    _booking("Allianzsteuer", "SpielerA", "147.8")
    _booking("Allianzsteuer", "SpielerB", 200)
    _booking("Auszahlung", "SpielerB", -600)
    _booking("Einzahlung", "", 5000)  # no member: left out
    _booking("Einzahlung", "SpielerC", 4000, days_ago=40)  # outside 30 days
    context = member_client.get(reverse("transfer_list")).context
    assert context["sender_columns"] == ["Credits"]
    senders = {row[0]: (row[1], row[2], row[5]) for row in context["senders"]}
    assert senders == {"SpielerA": ([1147.8], 574, 574), "SpielerB": ([200.0], 100, 100)}
    receivers = {row[0]: row[2] for row in context["receivers"]}
    assert receivers == {"SpielerB": 300}
    balances = {row[0]: row[2] for row in context["balances"]}
    assert balances == {"SpielerA": 574, "SpielerB": -200}
    content = member_client.get(reverse("transfer_list")).content.decode()
    assert "davon Allianzkasse: 574 Punkte" in content
    everything = member_client.get(reverse("transfer_list"), {"period": "all"}).context
    assert "SpielerC" in {row[0] for row in everything["senders"]}


ECONOMY_PAGE = "economy_page_2026-12-29.txt"


def test_economy_page_without_the_sidebar(member):
    """Several planets, none named as the active one: recognised, but the stock cannot be assigned."""
    member.home_planet = "3:42:3"
    member.save()
    text = fixture_text(ECONOMY_PAGE)
    assert detect(text).key == "economy_page"
    (record,) = get_parser("economy_page").parse(text).records
    assert record.data["resources"]["Eisen"] == {"amount": 12862, "per_hour": 514}
    assert record.data["resources"]["Eis"] == {"amount": 6760, "per_hour": 59.1}
    assert len(record.data["resources"]) == 9  # eight and the credits
    assert record.data["resources"]["Credits"]["amount"] == 28852
    assert record.data["resources"]["Credits"]["player_per_hour"] == 41.07
    home, colony, outpost = record.data["planet_credits"]
    assert (home["tax_percent"], home["gross_per_hour"], home["welfare_per_hour"]) == (20, 54.52, 6.56)
    assert colony["per_hour"] == -6.89
    assert (outpost["gross_per_hour"], outpost["per_hour"]) == (None, 0)
    result = submit(text, member).paste.result[-1]
    assert result["status"] == "skipped" and "mehrere Planeten" in result["message"]
    assert not PlanetStatus.objects.exists()


def test_economy_page_with_its_heading(member):
    submit(fixture_text(OVERVIEW), member)  # 3:42:3 "Homeworld"
    submit("Wirtschaftsübersicht von Homeworld\n" + fixture_text(ECONOMY_PAGE), member)
    status = PlanetStatus.objects.get(paste__parser_key="economy_page")
    assert status.coords == "3:42:3" and status.resources["eisen"]["amount"] == 12862
    credits = status.resources["credits"]
    assert (credits["amount"], credits["per_hour"], credits["tax_percent"]) == (28852, 47.96, 20)


def test_economy_page_with_the_sidebar_is_left_to_the_planet_status():
    assert detect(fixture_text(COMPACT) + "\n" + fixture_text(ECONOMY_PAGE)).key == "planet_status"
