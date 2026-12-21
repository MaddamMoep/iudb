"""MCP write tools: only with the setting, never for guests, same rules and audit log as the pages."""

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import ApiToken, AuditEvent
from core.models import SiteSettings
from ingest.models import Paste
from logistics.models import Delivery, Offer, OfferClaim, OfferLine, Order, OrderLine
from mcp.tools import TOOLS, Context
from scans.models import GeoScan, Planet
from techtree.models import Resource
from universe.models import Occupation, Player, Reservation

from .helpers import fixture_text
from .test_mcp import call, rpc

pytestmark = pytest.mark.django_db

WRITE_TOOLS = {"submit_page", "reserve_planet", "release_reservation", "add_delivery", "claim_offer"}


@pytest.fixture(autouse=True)
def _write_allowed():
    site = SiteSettings.load()
    site.allow_mcp = True
    site.allow_mcp_write = True
    site.save()


@pytest.fixture
def token(member):
    return ApiToken.create(user=member, name="MCP")[1]


@pytest.fixture
def iron():
    return Resource.objects.get_or_create(key="eisen", defaults={"name": "Eisen"})[0]


def test_write_tools_listed_only_when_allowed(token):
    assert {name for name, t in TOOLS.items() if t.write} == WRITE_TOOLS
    tools = {t["name"]: t for t in rpc(token, "tools/list").json()["result"]["tools"]}
    assert WRITE_TOOLS <= set(tools)
    assert tools["submit_page"]["annotations"] == {
        "readOnlyHint": False,
        "openWorldHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
    }

    site = SiteSettings.load()
    site.allow_mcp_write = False
    site.save()
    assert not WRITE_TOOLS & {t["name"] for t in rpc(token, "tools/list").json()["result"]["tools"]}
    assert (
        call(token, "reserve_planet", {"coords": "3:42:3"}) == "Schreiben per KI-Assistent ist in iudb nicht erlaubt."
    )


def test_guests_never_write(guest):
    ctx = Context(user=guest, site=SiteSettings.load(), base_url=str)
    assert not ctx.may_write
    assert not any(t.available(ctx) for t in TOOLS.values() if t.write)


def test_submit_page(token, member):
    found = call(token, "submit_page", {"text": fixture_text("geo_report_2026-12-09.txt")})
    paste = Paste.objects.get()
    assert found["paste"] == paste.pk and not found["already_known"]
    assert found["recognized_as"] == "geo_report" and found["url"].endswith(f"/einfuegen/{paste.pk}/")
    assert paste.submitted_by == member and GeoScan.objects.count() == 1
    assert AuditEvent.objects.get(action="paste.submitted").message.endswith("(per MCP)")

    again = call(token, "submit_page", {"text": fixture_text("geo_report_2026-12-09.txt")})
    assert again["already_known"] and Paste.objects.count() == 1
    assert AuditEvent.objects.filter(action="paste.submitted").count() == 1
    assert "text" in call(token, "submit_page", {"text": "  "})


def test_reserve_and_release(token, member, make_user):
    planet = Planet.objects.create(galaxy=3, system=42, position=5)
    found = call(token, "reserve_planet", {"coords": "3:42:5", "note": "Kolonie"})
    reservation = Reservation.objects.active().get()
    assert (found["coords"], found["reserved_for"]) == ("3:42:5", "mitglied")
    assert (reservation.planet, reservation.user, reservation.created_by, reservation.note) == (
        planet,
        member,
        member,
        "Kolonie",
    )
    assert "schon für mitglied reserviert" in call(token, "reserve_planet", {"coords": "3:42:5"})
    assert "nicht bekannt" in call(token, "reserve_planet", {"coords": "9:9:9"})

    assert call(token, "release_reservation", {"coords": "3:42:5"})["released"]
    assert not Reservation.objects.active().exists()
    assert "nicht reserviert" in call(token, "release_reservation", {"coords": "3:42:5"})
    actions = list(AuditEvent.objects.values_list("action", flat=True).order_by("pk"))
    assert actions == ["reservation.created", "reservation.released"]

    # someone else's reservation stays, an occupied planet cannot be reserved
    Reservation.objects.create(planet=planet, user=make_user("andere"), expires_at=timezone.now() + timedelta(days=1))
    assert "nur die eigene" in call(token, "release_reservation", {"coords": "3:42:5"})
    taken = Planet.objects.create(galaxy=3, system=42, position=6)
    Occupation.objects.create(planet=taken, owner=Player.objects.create(name="SpielerA"), seen_at=timezone.now())
    assert "besiedelt" in call(token, "reserve_planet", {"coords": "3:42:6"})


def test_add_delivery(token, member, make_user, iron):
    steel = Resource.objects.get_or_create(key="stahl", defaults={"name": "Stahl"})[0]
    order = Order.objects.create(requester=make_user("besteller"), galaxy=1, system=1, position=1)
    OrderLine.objects.create(order=order, resource=iron, quantity=5000)
    OrderLine.objects.create(order=order, resource=steel, quantity=100)

    found = call(token, "add_delivery", {"order_id": order.pk, "items": {"eisen": 2000}})
    assert found["booked"] == "2000 Eisen"
    assert {line["item"]: line["missing"] for line in found["order"]["lines"]} == {"Eisen": 3000, "Stahl": 100}
    assert Delivery.objects.get().supplier == member
    assert AuditEvent.objects.get(action="order.delivery").user == member

    assert "Gold" in call(token, "add_delivery", {"order_id": order.pk, "items": {"Gold": 1}})
    assert "Stahl" in call(token, "add_delivery", {"order_id": order.pk, "items": {"Stahl": 101}})
    assert "Keine Bestellung" in call(token, "add_delivery", {"order_id": 999, "items": {"Eisen": 1}})
    done = call(token, "add_delivery", {"order_id": order.pk, "items": {"Eisen": 3000, "Stahl": 100}})
    assert done["order"]["status"] == "erledigt"
    assert "nicht mehr offen" in call(token, "add_delivery", {"order_id": order.pk, "items": {"Eisen": 1}})
    assert Delivery.objects.count() == 3


def test_claim_offer(token, member, make_user, iron):
    offer = Offer.objects.create(provider=make_user("anbieter"), galaxy=1, system=2, position=3)
    OfferLine.objects.create(offer=offer, resource=iron, quantity=1000)

    found = call(token, "claim_offer", {"offer_id": offer.pk, "target": "3:42:3", "items": {"Eisen": 400}})
    assert (found["claimed"], found["to"]) == ("400 Eisen", "3:42:3")
    assert found["offer"]["lines"][0]["available"] == 600
    claim = OfferClaim.objects.get()
    assert (claim.claimer, claim.coords) == (member, "3:42:3")
    assert AuditEvent.objects.filter(action="offer.claimed").count() == 1

    assert "Zielplanet" in call(token, "claim_offer", {"offer_id": offer.pk, "target": "x", "items": {"Eisen": 1}})
    own = Offer.objects.create(provider=member, galaxy=3, system=42, position=3)
    OfferLine.objects.create(offer=own, resource=iron, quantity=10)
    assert "dein eigenes" in call(token, "claim_offer", {"offer_id": own.pk, "target": "3:42:3", "items": {"Eisen": 1}})
