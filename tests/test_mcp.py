"""MCP endpoint: protocol, access, and the read-only tools on real (anonymized) game data."""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.db.models import F
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import Absence, ApiToken
from core.models import SiteSettings
from economy.models import TreasuryTransaction
from fleet.models import Flight
from ingest.services import submit
from logistics.models import Offer, OfferClaim, OfferLine, Order, OrderLine
from mcp.tools import TOOLS, Context, ToolError
from scans.models import Planet, ScanClaim
from scans.properties import property_names
from techtree.models import Resource, TechItem

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

URL = reverse("mcp")


@pytest.fixture(autouse=True)
def _setup():
    cache.clear()
    site = SiteSettings.load()
    site.allow_mcp = True
    site.save()
    yield
    cache.clear()


@pytest.fixture
def token(member):
    return ApiToken.create(user=member, name="MCP")[1]


@pytest.fixture
def game_data(member):
    for name in ("api_system_2026-12-10.json", "api_ranking_2026-12-10.json", "api_research_2026-12-10.json"):
        submit(fixture_text(name), member)


def rpc(token, method, params=None, request_id=1, client=None, **headers):
    message = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        message["id"] = request_id
    if params is not None:
        message["params"] = params
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return (client or Client()).post(URL, json.dumps(message), content_type="application/json", headers=headers)


def call(token, name, arguments=None):
    response = rpc(token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    if result["isError"]:
        return result["content"][0]["text"]
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    return result["structuredContent"]


# --- protocol and access -----------------------------------------------------------------------


def test_initialize_and_list_tools(token):
    answer = rpc(token, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}).json()
    assert answer["id"] == 1 and answer["result"]["protocolVersion"] == "2025-06-18"
    assert answer["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert answer["result"]["serverInfo"]["name"] == "iudb" and "Koordinaten" in answer["result"]["instructions"]
    unknown_version = rpc(token, "initialize", {"protocolVersion": "1999-01-01"}).json()
    assert unknown_version["result"]["protocolVersion"] == "2025-11-25"

    notification = rpc(token, "notifications/initialized", request_id=None)
    assert notification.status_code == 202 and notification.content == b""
    assert rpc(token, "ping").json()["result"] == {}

    tools = rpc(token, "tools/list").json()["result"]["tools"]
    # write tools are hidden while the setting is off (default)
    assert {t["name"] for t in tools} == {name for name, t in TOOLS.items() if not t.write}
    for described in tools:
        assert described["inputSchema"]["type"] == "object" and described["annotations"]["readOnlyHint"]


def test_protocol_errors(token):
    assert rpc(token, "resources/list").json()["error"]["code"] == -32601
    assert rpc(token, "tools/call", {"name": "gibts_nicht"}).json()["error"]["code"] == -32602
    bad = Client().post(
        URL, "{kein json", content_type="application/json", headers={"Authorization": f"Bearer {token}"}
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == -32700
    batch = Client().post(
        URL,
        json.dumps([{"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/x"}]),
        content_type="application/json",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert batch.json() == [{"jsonrpc": "2.0", "id": 1, "result": {}}]
    assert Client().get(URL, headers={"Authorization": f"Bearer {token}"}).status_code == 405


def test_access(member, guest, token):
    missing = rpc("", "ping")
    assert missing.status_code == 401 and missing["WWW-Authenticate"].startswith("Bearer")
    assert rpc("iudb_falsch", "ping").status_code == 401
    assert rpc(token, "ping", Origin="https://boese.example").status_code == 403
    assert rpc(token, "ping", Origin="http://testserver").status_code == 200

    site = SiteSettings.load()
    site.allow_mcp = False
    site.save()
    assert rpc(token, "ping").status_code == 403


def test_session_alone_is_not_enough(member_client):
    assert rpc("", "ping", client=member_client).status_code == 401


def test_rate_limit(token, settings):
    settings.IUDB_MCP_PER_MINUTE = 2
    assert [rpc(token, "ping").status_code for _ in range(3)] == [200, 200, 429]


def test_unknown_arguments_are_a_tool_error(token):
    assert "Unbekannte Argumente: farbe" in call(token, "search_scans", {"farbe": "blau"})


# --- tools -------------------------------------------------------------------------------------


def test_search_scans(token, game_data):
    found = call(token, "search_scans", {"galaxy": 3, "system_from": 42, "system_to": 42, "limit": 3})
    assert found["shown"] == 3 and found["total"] >= found["shown"]
    planet = found["planets"][0]
    assert planet["coords"].startswith("3:42:") and planet["url"].startswith("http://testserver/")
    assert {"life_conditions", "score", "rating", "gravity", "owner", "reserved"} <= set(planet)
    assert call(token, "search_scans", {"galaxy": 9})["total"] == 0
    assert call(token, "search_scans", {"moon": True, "fits_me": True, "sort": "score"})["shown"] >= 0
    assert "Ungültige Filter" in call(token, "search_scans", {"rating": "toll"})
    assert "limit" in call(token, "search_scans", {"limit": 0})


def test_search_scans_by_properties(token, game_data):
    everything = call(token, "search_scans", {})["total"]
    names = {n for p in call(token, "search_scans", {"limit": 100})["planets"] for n in property_names(p["specials"])}
    name = sorted(names)[0]
    having = call(token, "search_scans", {"must": [name]})["total"]
    assert 0 < having and call(token, "search_scans", {"without": [name]})["total"] == everything - having
    assert "Unbekannte Besonderheit: Glod" in call(token, "search_scans", {"must": ["Glod"]})


def test_get_planet(token, game_data):
    planet = call(token, "get_planet", {"coords": "3:42:1"})
    assert planet["coords"] == "3:42:1" and planet["geoscans"] and planet["owner"] is None
    owned = call(token, "get_planet", {"coords": "3:42:3"})
    assert owned["owner"]["player"] == "SpielerM"
    assert "nicht bekannt" in call(token, "get_planet", {"coords": "9:9:9"})
    assert "Koordinaten" in call(token, "get_planet", {"coords": "irgendwo"})


def test_unscanned_planets(token, game_data, member):
    near = call(token, "unscanned_planets", {"near": "3:40:1"})
    assert near["shown"] >= 1 and all(p["coords"].startswith("3:42:") for p in near["planets"])
    assert "Abstand" in near["note"]
    assert call(token, "unscanned_planets", {"galaxy": 1})["total"] == 0
    planet = Planet.objects.get(galaxy=3, system=42, position=near["planets"][0]["coords"].split(":")[2])
    ScanClaim.objects.create(planet=planet, user=member, expires_at=timezone.now() + timedelta(days=1))
    mine = call(token, "unscanned_planets", {"claim": "mine"})
    assert [p["coords"] for p in mine["planets"]] == [planet.coords]
    assert mine["planets"][0]["claimed_by"]["member"] == member.username
    assert planet.coords not in [p["coords"] for p in call(token, "unscanned_planets", {"claim": "free"})["planets"]]


def test_players_and_alliances(token, game_data):
    player = call(token, "find_player", {"name": "spieler001"})["players"]
    assert len(player) == 1 and player[0]["name"] == "Spieler001" and player[0]["alliance"] == "ALD"
    assert player[0]["diplomacy"] == "neutral"
    several = call(token, "find_player", {"name": "Spieler00"})["players"]
    assert 1 < len(several) <= 10
    assert "Kein Spieler" in call(token, "find_player", {"name": "Niemand"})

    alliance = call(token, "get_alliance", {"tag": "[ala]"})
    assert alliance["tag"] == "ALA" and {"Spieler003", "Spieler004"} <= {m["name"] for m in alliance["members"]}
    assert "Keine Allianz" in call(token, "get_alliance", {"tag": "XYZ"})
    history = alliance["score_history"]
    assert len(history) == 1 and history[0]["points"] and history[0]["rank"]


def test_solar_system(token, game_data, member):
    planet = Planet.objects.get(galaxy=3, system=42, position=8)
    ScanClaim.objects.create(planet=planet, user=member, expires_at=timezone.now() + timedelta(days=1))
    found = call(token, "solar_system", {"galaxy": 3, "system": 42})
    assert found["system"] == "3:42" and found["url"].startswith("http")
    by_coords = {p["coords"]: p for p in found["positions"]}
    assert by_coords["3:42:3"]["owner"]["player"] == "SpielerM"
    assert by_coords["3:42:1"]["geoscan"]["life_conditions"] is not None
    assert by_coords["3:42:8"]["claimed_by"]["member"] == member.username
    assert "keine Daten" in call(token, "solar_system", {"galaxy": 9, "system": 999})
    assert "positive" in call(token, "solar_system", {"galaxy": 3, "system": 0})


def test_orders(token, member, make_user):
    iron = Resource.objects.get_or_create(key="eisen", defaults={"name": "Eisen"})[0]
    order = Order.objects.create(requester=member, galaxy=3, system=42, position=3, purpose="Ausbau Werft")
    OrderLine.objects.create(order=order, resource=iron, quantity=5000)
    other = Order.objects.create(requester=make_user("andere"), galaxy=1, system=1, position=1)
    OrderLine.objects.create(order=other, resource=iron, quantity=10)

    found = call(token, "orders")
    assert found["total"] == 2
    mine = call(token, "orders", {"mine": True})["orders"]
    assert len(mine) == 1 and mine[0]["purpose"] == "Ausbau Werft" and mine[0]["status"] == "offen"
    assert mine[0]["lines"] == [{"item": "Eisen", "quantity": 5000, "delivered": 0, "missing": 5000}]
    assert call(token, "orders", {"id": other.pk})["orders"][0]["target"] == "1:1:1"
    assert mine[0]["under_way"] == []
    arrival = timezone.now() + timedelta(hours=1)
    values = {"mission": "Transport", "direction": "Hinflug", "arrival_at": arrival, "observed_at": timezone.now()}
    cargo = [{"resource": "Eisen", "amount": 700}, {"resource": "Eis", "amount": 5}]
    Flight.objects.create(user=member, origin="1:1:1", galaxy=3, system=42, position=3, cargo=cargo, **values)
    (shipment,) = call(token, "orders", {"mine": True})["orders"][0]["under_way"]
    assert shipment["member"] == member.username and shipment["items"] == {"Eisen": 700}
    assert call(token, "member_ships")["flights"][0]["cargo"] == {"Eisen": 700, "Eis": 5}
    assert call(token, "orders", {"status": "done"})["total"] == 0


def test_tech_plan(token, game_data):
    target = TechItem.objects.filter(is_placeholder=False, requirements__origin=F("pk")).distinct().first()
    plan = call(token, "tech_plan", {"name": target.name})
    assert plan["target"] == target.name and not plan["owned"]
    assert plan["requires"] and plan["steps"][-1]["name"] == target.name
    assert plan["total_fp"] == sum(step["fp"] or 0 for step in plan["steps"])
    # one real item matches "Pizza"; the placeholders the game only refers to do not count
    assert call(token, "tech_plan", {"name": "Pizza"})["target"] == "24-Stunden-Pizzadienst"
    assert call(token, "tech_plan", {"name": "der"})["ambiguous"]
    assert "Nichts" in call(token, "tech_plan", {"name": "Zeitmaschine"})


def test_absences(token, member):
    today = timezone.localdate()
    Absence.objects.create(user=member, start=today, end=today + timedelta(days=3), note="Urlaub")
    Absence.objects.create(user=member, start=today - timedelta(days=9), end=today - timedelta(days=5))
    rows = call(token, "absences")["absences"]
    assert rows == [
        {
            "member": "mitglied",
            "from": today.isoformat(),
            "to": (today + timedelta(days=3)).isoformat(),
            "now": True,
            "note": "Urlaub",
        }
    ]


def test_profile_shows_mcp_only_when_allowed(member_client):
    assert 'http://testserver/mcp"' in member_client.get(reverse("profile")).content.decode()
    site = SiteSettings.load()
    site.allow_mcp = False
    site.save()
    assert 'id="mcp"' not in member_client.get(reverse("profile")).content.decode()


def test_offers(token, member, make_user):
    iron = Resource.objects.get_or_create(key="eisen", defaults={"name": "Eisen"})[0]
    other = make_user("anbieter")
    offer = Offer.objects.create(provider=other, galaxy=1, system=2, position=3, note="Überschuss")
    line = OfferLine.objects.create(offer=offer, resource=iron, quantity=1000)
    OfferClaim.objects.create(line=line, claimer=member, galaxy=3, system=42, position=3, quantity=300)

    found = call(token, "offers")
    assert found["total"] == 1
    entry = found["offers"][0]
    assert (entry["provider"], entry["from"], entry["status"]) == ("anbieter", "1:2:3", "offen")
    assert entry["lines"] == [
        {
            "item": "Eisen",
            "quantity": 1000,
            "claimed": 300,
            "available": 700,
            "claims": [{"member": "mitglied", "quantity": 300, "to": "3:42:3", "sent": False}],
        }
    ]
    assert call(token, "offers", {"mine": True})["total"] == 1  # through the claim
    assert call(token, "offers", {"item": "eis"})["total"] == 1
    assert call(token, "offers", {"item": "Stahl"})["total"] == 0


@pytest.fixture
def member_data(member):
    for name in (
        "research_overview_2026-12-09.txt",  # sidebar: planet status of the active planet
        "fleet_overview_2026-12-14.txt",
        "shipyard_ship_2026-12-18.txt",
        "api_shipyard_2026-12-18.json",
    ):
        submit(fixture_text(name), member)


def test_economy(token, member_data):
    found = call(token, "economy")
    planet = found["planets"][0]
    assert (planet["member"], planet["coords"], planet["planet_name"]) == ("mitglied", "3:42:3", "Homeworld")
    assert planet["fp_per_hour"] and {"amount", "per_hour", "storage", "nearly_full"} == set(
        planet["resources"]["Chemie"]
    )
    assert found["totals"]["Chemie"]["amount"] == planet["resources"]["Chemie"]["amount"]
    only_iron = call(token, "economy", {"resource": "eisen"})
    assert set(only_iron["planets"][0]["resources"]) == {"Eisen"} and set(only_iron["totals"]) == {"Eisen"}
    assert call(token, "economy", {"member": "niemand"})["planets"] == []


def test_economy_counts_the_credit_balance_once(token, member):
    submit(fixture_text("api_planet_2026-12-21.json"), member)  # balance 11.691, +3,42/h
    submit(fixture_text("api_planet_2026-12-22.json"), member)  # newer: balance 10.809, -2,50/h
    found = call(token, "economy", {"resource": "credits"})
    assert len(found["planets"]) == 2
    assert found["totals"]["Credits"]["amount"] == 10809
    assert round(found["totals"]["Credits"]["per_hour"], 2) == 0.92
    colony = next(p for p in found["planets"] if p["coords"] == "3:41:8")["resources"]["Credits"]
    assert (colony["welfare_per_hour"], colony["player_per_hour"]) == (2.5, 17.22)


def test_member_ships(token, member_data):
    found = call(token, "member_ships")
    assert found["totals"] == {"Lurch (Systemtransporter Klasse 2)": 2, "Systrans (Systemtransporter Klasse 1)": 1}
    assert found["fleets"][0]["coords"] == "3:42:3"
    assert found["build_orders"][0]["ship"] == "KIS-01 (Systemkolonieschiff)"
    assert found["shipyards"][0] == {
        "member": "mitglied",
        "planet_name": "Homeworld",
        "shipyard": "Kleine planetare werft",
        "slots": 1,
        "occupied": 1,
        "available": 0,
    }
    lurch = call(token, "member_ships", {"ship": "lurch"})
    assert lurch["totals"] == {"Lurch (Systemtransporter Klasse 2)": 2} and lurch["build_orders"] == []


def test_transfer_ranking_and_treasury(token, make_user):
    make_user("SpielerA")
    receiver = make_user("SpielerB")
    submit(fixture_text("transport_report_2026-12-09.txt"), receiver)  # 1000 Chemie from SpielerA
    for key, member, amount in (("a", "SpielerA", 300), ("b", "SpielerB", -100)):
        TreasuryTransaction.objects.create(
            key=key, kind="Einzahlung", member_name=member, booked_at=timezone.now(), amount=Decimal(amount)
        )
    ranking = call(token, "transfer_ranking", {"period": "all"})
    top = ranking["senders"][0]
    assert (top["player"], top["amounts"]["Chemie"], top["treasury_points"]) == ("SpielerA", 1000, 300)
    assert ranking["receivers"][0]["player"] == "SpielerB"
    assert {b["player"] for b in ranking["balances"]} == {"SpielerA", "SpielerB"}
    only_b = call(token, "transfer_ranking", {"period": "all", "member": "spielerb"})
    assert only_b["senders"] == [] and only_b["receivers"][0]["player"] == "SpielerB"
    assert "period" in call(token, "transfer_ranking", {"period": "14"})

    treasury = call(token, "alliance_treasury")
    assert {m["member"]: m["total"] for m in treasury["members"]} == {"SpielerA": 300.0, "SpielerB": -100.0}
    assert len(treasury["recent_bookings"]) == 2 and treasury["balance"] is None
    assert call(token, "alliance_treasury", {"member": "spielera"})["members"][0]["deposits"] == 300.0


def test_treasury_payout_belongs_to_the_receiver(token, member):
    submit(fixture_text("alliance_treasury_payouts_2026-12-18.txt"), member)
    members = call(token, "alliance_treasury")["members"]
    assert not any("→" in row["member"] for row in members)
    only_a = call(token, "alliance_treasury", {"member": "spielera", "limit": 50})
    (row,) = only_a["members"]
    assert (row["member"], row["withdrawals"]) == ("SpielerA", 2.0)
    assert "SpielerB → SpielerA" in {b["member"] for b in only_a["recent_bookings"]}
    only_b = call(token, "alliance_treasury", {"member": "SpielerB", "limit": 50})
    assert "SpielerB → SpielerA" not in {b["member"] for b in only_b["recent_bookings"]}


def test_member_buildings(token, member):
    submit(fixture_text("api_buildings_2026-12-10.json"), member)
    found = call(token, "member_buildings", {"building": "kleine Eisenmine"})
    (mine,) = [b for b in found["buildings"] if b["building"] == "kleine Eisenmine"]
    assert mine["members"][0]["member"] == member.username and mine["members"][0]["count"] == 25
    assert call(token, "member_buildings", {"member": "niemand"})["buildings"] == []


def test_economy_follows_the_guest_setting(guest):
    ctx = Context(user=guest, site=SiteSettings.load(), base_url=str)
    for name in ("economy", "member_ships", "transfer_ranking", "alliance_treasury"):
        with pytest.raises(ToolError):
            TOOLS[name].run(ctx, {})
    site = SiteSettings.load()
    site.guests_see_economy = True
    site.save()
    found = TOOLS["economy"].run(ctx, {})
    assert (found["planets"], found["totals"]) == ([], {})
