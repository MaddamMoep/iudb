"""JSON responses of the game API about the member's own planet, fleet and fleet reports.

Like ``api_json`` these come from the unofficial game API (``api.iceuniverse.de``), forwarded by
the userscript or copied from the browser's developer tools (as of 2026-12-21):

- ``/planet?planetId=…``: the active planet (sidebar "PLANETENSTATUS") -> ``planet_status``,
  with the planet's densities, life conditions, gravity and moon (``geology``, since the game
  update of 2026-12-22)
- ``/fleet``: every ship of the member with its location -> ``fleet_overview`` (ships per planet)
- ``/fleet/flights``: the member's active flights -> ``fleet_overview`` (flights only)
- ``/messages/fleet-reports?page=…``: a page of fleet reports -> one ``transport`` record per
  transport or ship transfer report and one ``geo_scan`` per geological survey report (the same
  values as the text report "Geologischer Sondierungsbericht"). Other reports (returns,
  colonization) are skipped. Private messages have another path and are never read.
- ``/planet/construction-status``: the build queues of all own planets -> ``construction_status``
- ``/planet-buildings?planetId=…``: every building of one planet -> ``planet_buildings``; the
  planet is only in the URL, so the userscript endpoint wraps the response with it (``unwrap``)
- ``/fleet/planet-movements?planetId=…``: fleets moving to or from one planet ->
  ``planet_movements``: fleets of other players and the warning time

The records have the same shape as those of the text parsers (``planet_status``,
``fleet_overview``, ``transport_report``, ``ship_transfer_report``), so the same handlers store
them and a report pasted as text and sent as JSON is the same transfer. Ships are named by game
id; the handlers look up the German name in the tech tree.
"""

from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from django.conf import settings

from .api_json import RESOURCE_NAMES, UNOFFICIAL, _dicts, _number, _provisional_name, geo_scan_record, load
from .base import ParsedRecord, Parser, ParseResult, register
from .util import parse_coords

MISSIONS = {
    "transport": "Transport",
    "geological_scan": "Geosondierung",
    "transfer": "Schiffsübergabe",
    "colonize": "Kolonisierung",
}
DIRECTIONS = {
    "outbound": "Hinflug",
    "returning": "Rückflug",
    "scanning": "Sondiert",
    "unloading": "Entlädt",
    "recalled": "Zurückgerufen",
}
# the end of each status (the flight is over or changes status then); returning flights fly back
STATUS_END = {
    "returning": "returnArrivesAt",
    "recalled": "returnArrivesAt",
    "scanning": "scanEndsAt",
    "unloading": "unloadingEndsAt",
}
BACK = ("returning", "recalled")
# why a flight cannot be recalled, as the game client words it (2026-12-23)
RECALL_REASONS = {
    "recall_origin_unavailable": "Der Startplanet steht nicht mehr zur Verfügung.",
    "recall_communication_required": "Auf dem Startplaneten fehlt die große Kommunikationsanlage.",
    "recall_communication_inactive": "Die große Kommunikationsanlage auf dem Startplaneten ist nicht betriebsfähig.",
}
SHIP_STATUS = {"stationed": "Auf dem Planeten"}
OWNERSHIP = {"own": "Eigener Planet"}
# report "mission" -> the text report's "Mission" line, by the member's perspective
PERSPECTIVES = {"recipient": "Eingehend", "sender": "Ausgehend", "own": "Eigener Planet"}
DELIVERY_STATUS = {
    "fully_delivered": "Fracht vollständig übergeben",
    "partially_delivered": "Fracht teilweise übergeben",
}
TRANSFER_OUTCOMES = {"transferred": "Schiffe erfolgreich übergeben"}
# resources in the order of the text pages
CARGO_ORDER = ("iron", "steel", "vv4a", "chemicals", "ice", "water", "energy", "population")
FUEL_NAMES = {"chemicals": "Chemie", "energy": "Energie"}
# GeoScan field -> prefix of "<prefix>_initial" and "<prefix>_current" in /planet
GEOLOGY_VALUES = {
    "iron_density": "iron_density",
    "chem_density": "chemical_density",
    "ice_density": "ice_density",
    "life_conditions": "habitability",
}


def _int(value) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def _rate(value) -> int | float | None:
    """A rate per hour, rounded to two decimals like the game shows it (API: 320.00000000000364)."""
    number = _number(value)
    if number is None:
        return None
    number = round(float(number), 2)
    return int(number) if number.is_integer() else number


def _moment(value) -> datetime | None:
    """An API time ("2026-12-21T11:54:44.055Z") in local time, to the second like the game pages."""
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(ZoneInfo(settings.TIME_ZONE)).replace(microsecond=0)


def _coords(value) -> list[int] | None:
    coords = parse_coords(value) if isinstance(value, str) else None
    return list(coords) if coords else None


# hold in the fleet API -> label in the "Ladekapazität" table of the ship pages
CARGO_HOLDS = {"cargoClass1": "Klasse 1", "cargoClass2": "Klasse 2", "populationCapacity": "Bevölkerung"}


def _ship(game_id: str, **values) -> dict:
    return {"name": _provisional_name(game_id), "game_id": game_id, **values}


# --------------------------------------------------------------------------- planet status


@register
class ApiPlanetParser(Parser):
    """The active planet (``/planet?planetId=…``): resources, rates, storage, bunker, population."""

    key = "api_planet"
    label = "Planetenstatus (JSON aus der Spiel-API, inoffiziell)"
    version = 4  # 3: geology; 4: credits per hour of the planet, with tax and welfare

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("planet"), dict):
            return 0.0
        return 0.99 if "galaxy_number" in data["planet"] and "hourlyRates" in data else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        planet = data.get("planet") or {}
        coords = [_int(planet.get(k)) for k in ("galaxy_number", "system_number", "planet_position")]
        if None in coords:
            result.warnings.append("Koordinaten des Planeten fehlen.")
            return result
        rates = data.get("hourlyRates") if isinstance(data.get("hourlyRates"), dict) else {}
        resources = {}
        for key in ("iron", "steel", "chemicals", "vv4a", "population", "ice", "water", "energy", "credits"):
            if planet.get(key) is None:
                continue
            entry = {"amount": _int(planet[key]), "per_hour": _rate(rates.get(key))}
            if key == "ice" and _number(planet.get("ice_density_current")) is not None:
                entry["percent"] = round(float(_number(planet["ice_density_current"])), 2)
            if key == "credits":
                entry.update(self._credits(planet, rates.get(key)))
            resources[RESOURCE_NAMES[key]] = entry
        employment = data.get("populationEmployment") if isinstance(data.get("populationEmployment"), dict) else {}
        record = {
            "galaxy": coords[0],
            "system": coords[1],
            "position": coords[2],
            "planet_name": str(planet.get("name") or "")[:100],
            "resources": resources,
            "storage": self._capacities(data.get("storageCapacities"), shared=True),
            "bunker": self._capacities(data.get("bunkerCapacities")),
            "satisfaction": _rate(planet.get("satisfaction")),
            "satisfaction_per_hour": _rate(rates.get("satisfaction")),
            # the rate of this planet only, unlike the sidebar of the text pages (the player's rate)
            "fp_planet_per_hour": _rate(rates.get("research_points")),
            "population": {
                "free": _int(employment.get("freePopulation")),
                "total": _int(employment.get("totalPopulation")),
                "max": _int(data.get("populationCapacity")),
            },
            "geology": self._geology(planet),
        }
        label = "Planetenstatus {}:{}:{}".format(*coords)
        result.records.append(ParsedRecord(kind="planet_status", label=label, data=record))
        return result

    @staticmethod
    def _credits(planet: dict, player_rate) -> dict:
        """Credits of this planet per hour, like the sidebar of the text pages.

        The balance and ``hourlyRates.credits`` belong to the player (all planets). The planet's
        own tax income, welfare cost and net come from ``creditEconomy`` (since 2026-12-22) or
        ``taxSettings`` (before)."""
        economy = planet.get("creditEconomy")
        if not isinstance(economy, dict):
            economy = planet.get("taxSettings") if isinstance(planet.get("taxSettings"), dict) else {}
        values = {"player_per_hour": _rate(player_rate)}
        if _number(economy.get("netCreditsPerHour")) is not None:
            values["per_hour"] = _rate(economy["netCreditsPerHour"])
        for name, key in (("gross_per_hour", "grossTaxIncomePerHour"), ("welfare_per_hour", "welfareCostPerHour")):
            if _number(economy.get(key)) is not None:
                values[name] = _rate(economy[key])
        tax = economy.get("taxPercent", economy.get("percent", planet.get("tax_percent")))
        if _number(tax) is not None:
            values["tax_percent"] = _rate(tax)
        return values

    @staticmethod
    def _geology(planet: dict) -> dict:
        """The values a geo scan shows, named like the ``GeoScan`` fields.

        Densities and life conditions come as start and current value: the start value is the one
        of a geo scan, the current one falls while the planet is mined (ice first)."""
        geology: dict = {}
        for name, prefix in GEOLOGY_VALUES.items():
            values = {when: _number(planet.get(f"{prefix}_{when}")) for when in ("initial", "current")}
            if any(value is not None for value in values.values()):
                geology[name] = {when: _rate(value) for when, value in values.items()}
        if _number(planet.get("gravity")) is not None:
            geology["gravity"] = _rate(planet["gravity"])
        if isinstance(planet.get("has_moon"), bool):
            geology["has_moon"] = planet["has_moon"]
        return geology

    @staticmethod
    def _capacities(values, shared: bool = False) -> dict[str, int]:
        """Capacities by German name; ice and water share one storage ("Eis/Wasser") like on the page."""
        if not isinstance(values, dict):
            return {}
        capacities = {
            RESOURCE_NAMES[k]: _int(v) for k, v in values.items() if k in RESOURCE_NAMES and _int(v) is not None
        }
        if shared and capacities.get("Eis") is not None and capacities.get("Eis") == capacities.get("Wasser"):
            capacities["Eis/Wasser"] = capacities.pop("Eis")
            del capacities["Wasser"]
        return capacities


# --------------------------------------------------------------------------- fleet


@register
class ApiFleetParser(Parser):
    """All ships of the member (``/fleet``). Ships in flight have no location and are skipped:
    they are in ``/fleet/flights``. The list is complete, so a planet missing from it has no
    ships left (``complete``)."""

    key = "api_fleet"
    label = "Flotte (JSON aus der Spiel-API, inoffiziell)"
    version = 4

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("ships"), list):
            return 0.0
        ships = _dicts(data["ships"])
        if not ships:
            return 0.6 if "playerId" in data and "roundId" in data else 0.0
        return 0.99 if "ship_data" in ships[0] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        planets: dict[tuple, dict] = {}
        totals = {"ships": 0, "on_planet": 0, "crew": 0}
        scan_capable: dict[str, bool] = {}  # per ship type, also from ships in flight
        cargo: dict[str, dict[str, int]] = {}  # likewise; only types that can load something
        for entry in _dicts(data.get("ships")):
            ship = entry.get("ship_data") if isinstance(entry.get("ship_data"), dict) else {}
            game_id = ship.get("ship_id")
            if not isinstance(game_id, str) or not game_id:
                continue
            carrier = entry.get("carrierCapabilities")
            if isinstance(carrier, dict) and isinstance(carrier.get("geologicalScan"), bool):
                scan_capable[game_id] = scan_capable.get(game_id, False) or carrier["geologicalScan"]
            capacity = entry.get("capacity") if isinstance(entry.get("capacity"), dict) else {}
            holds = {name: _int(capacity.get(key)) or 0 for key, name in CARGO_HOLDS.items()}
            if any(size > 0 for size in holds.values()):
                cargo[game_id] = {name: size for name, size in holds.items() if size > 0}
            crew = _int(ship.get("crew")) or 0
            totals["ships"] += 1
            totals["crew"] += crew
            location = entry.get("location") if isinstance(entry.get("location"), dict) else None
            coords = _coords(location.get("coordinate")) if location else None
            if coords is None:
                continue  # in flight
            planet = planets.setdefault(
                tuple(coords),
                {
                    "name": str(location.get("planetName") or "")[:100],
                    "coords": coords,
                    "kind": OWNERSHIP.get(location.get("ownership"), str(location.get("ownership") or "")),
                    "ships": {},
                },
            )
            status = SHIP_STATUS.get(ship.get("status"), str(ship.get("status") or ""))
            stock = planet["ships"].setdefault((game_id, status), _ship(game_id, status=status, crew=0, count=0))
            stock["crew"] += crew
            stock["count"] += 1
            if status == SHIP_STATUS["stationed"]:
                totals["on_planet"] += 1
        blocks = [{**planet, "ships": list(planet["ships"].values())} for planet in planets.values()]
        record = {
            "planet_name": "",
            "coords": None,
            "totals": totals,
            "planets": blocks,
            "stand": "",
            "complete": True,  # no "missions": the flights come from /fleet/flights
        }
        if scan_capable:  # since the game update of 2026-12-22
            record["scan_capable"] = [_ship(game_id, can_scan=value) for game_id, value in sorted(scan_capable.items())]
        if cargo:
            record["cargo_capacity"] = [_ship(game_id, capacity=holds) for game_id, holds in sorted(cargo.items())]
        label = f"Flotte ({totals['ships']} Schiffe, {len(blocks)} Planeten)"
        result.records.append(ParsedRecord(kind="fleet_overview", label=label, data=record))
        return result


@register
class ApiFlightsParser(Parser):
    """The member's active flights (``/fleet/flights``). The list is complete, so flights stored
    before and missing from it have ended (``flights_complete``)."""

    key = "api_flights"
    label = "Flugaufträge (JSON aus der Spiel-API, inoffiziell)"
    version = 3  # 2: recall, scan duration, end of each status; 3: cargo

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("flights"), list):
            return 0.0
        flights = _dicts(data["flights"])
        if not flights:
            return 0.6 if "playerId" in data else 0.0
        return 0.99 if "flightId" in flights[0] and "mission" in flights[0] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        missions = []
        for flight in _dicts(data.get("flights")):
            origin, target = _coords(flight.get("origin")), _coords(flight.get("destination"))
            if origin is None or target is None:
                result.warnings.append(f"Flugauftrag {flight.get('flightId')} ohne lesbare Koordinaten.")
                continue
            status = flight.get("status")
            arrival = _moment(flight.get(STATUS_END.get(status, "arrivesAt")))
            if status in BACK:  # the ships fly back to the origin
                origin, target = target, origin
            ships: dict[str, dict] = {}
            crew = 0
            for ship in _dicts(flight.get("ships")):
                game_id = ship.get("shipId")
                if not isinstance(game_id, str) or not game_id:
                    continue
                ships.setdefault(game_id, _ship(game_id, count=0))["count"] += 1
                crew += _int(ship.get("crew")) or 0
            fuel = flight.get("storedFuel") if isinstance(flight.get("storedFuel"), dict) else {}
            fuel_text = ", ".join(
                f"{round(amount)} {FUEL_NAMES[key]}"
                for key in FUEL_NAMES
                if (amount := _number(fuel.get(key))) is not None and amount > 0
            )
            missions.append(
                {
                    "mission": MISSIONS.get(flight.get("mission"), str(flight.get("mission") or "")),
                    "direction": DIRECTIONS.get(status, str(status or "")),
                    "origin": origin,
                    "target": target,
                    "remaining_seconds": None,
                    "arrival_at": arrival.isoformat() if arrival else None,
                    "ships": list(ships.values()),
                    "crew": crew or None,
                    "fuel": fuel_text,
                    "cargo": _load(flight.get("cargo")),
                    "scan_seconds": _int(flight.get("scanDurationSeconds")),
                    "recall": _recall(flight.get("recallCommunication")),
                }
            )
            if arrival is None:
                result.warnings.append(f"Flugauftrag {flight.get('flightId')} ohne Ankunftszeit.")
        record = {
            "planet_name": "",
            "coords": None,
            "totals": {},
            "planets": [],
            "missions": missions,
            "stand": "",
            "flights_complete": True,
        }
        result.records.append(ParsedRecord(kind="fleet_overview", label=f"Flugaufträge ({len(missions)})", data=record))
        return result


def _load(cargo) -> list[dict] | None:
    """What a flight carries now, in the order of the text pages; None if the response does not say."""
    if not isinstance(cargo, dict):
        return None
    amounts = ((key, _int(cargo.get(key)) or 0) for key in CARGO_ORDER)
    return [{"resource": RESOURCE_NAMES[key], "amount": amount} for key, amount in amounts if amount > 0]


def _recall(value) -> str:
    """Whether the flight can be recalled: "möglich", the game's reason why not, or "" if unknown."""
    if not isinstance(value, dict) or not isinstance(value.get("allowed"), bool):
        return ""
    if value["allowed"]:
        return "möglich"
    reason = str(value.get("reason") or "")
    return "nicht möglich: " + RECALL_REASONS.get(reason, reason or "ohne Grund")


# --------------------------------------------------------------------------- fleet reports


def _cargo(receipt: dict) -> list[dict]:
    """Cargo rows like the text report: only resources with an amount, in the order of the page."""
    parts = {
        key: receipt.get(key) if isinstance(receipt.get(key), dict) else {}
        for key in ("delivered", "discarded", "remaining")
    }
    rows = []
    for key in CARGO_ORDER:
        delivered, expired, returned = (
            _int(parts[part].get(key)) or 0 for part in ("delivered", "discarded", "remaining")
        )
        if delivered or expired or returned:
            rows.append(
                {"resource": RESOURCE_NAMES[key], "delivered": delivered, "expired": expired, "returned": returned}
            )
    return rows


def _report_record(entry: dict) -> tuple[ParsedRecord | None, str]:
    """A transport record for a transport or ship transfer report; (None, warning) if incomplete."""
    report = entry.get("report") if isinstance(entry.get("report"), dict) else {}
    transfer = entry.get("mission") == "transfer"
    data = {
        "sent_at": _moment(entry.get("created_at")),
        "status": (
            TRANSFER_OUTCOMES.get(report.get("outcome"), str(report.get("outcome") or ""))
            if transfer
            else DELIVERY_STATUS.get(report.get("deliveryStatus"), str(report.get("deliveryStatus") or ""))
        )[:100],
        "mission": PERSPECTIVES.get(entry.get("perspective"), str(entry.get("perspective") or "")),
        "sender": str(entry.get("sender_username") or "")[:100],
        "receiver": str(entry.get("recipient_username") or "")[:100],
        "start": _coords(report.get("originCoordinate")),
        "target": _coords(report.get("destinationCoordinate") or entry.get("target_coordinate")),
    }
    missing = [
        label
        for label, key in (
            ("Zeit", "sent_at"),
            ("Absender", "sender"),
            ("Empfänger", "receiver"),
            ("Start", "start"),
            ("Ziel", "target"),
        )
        if not data[key]
    ]
    if missing:
        return None, f"Bericht {entry.get('id')} unvollständig: " + ", ".join(missing)
    if transfer:
        receipt = report.get("outboundCargoReceipt") if isinstance(report.get("outboundCargoReceipt"), dict) else {}
        data["cargo"] = _cargo(receipt)
        data["ships"] = [
            _ship(ship["shipType"], count=_int(ship.get("count")) or 0, crew=_int(ship.get("crew")) or 0)
            for ship in _dicts(report.get("ships"))
            if isinstance(ship.get("shipType"), str) and ship["shipType"]
        ]
        noun = "Schiffsübergabe"
    else:
        data["cargo"] = _cargo(report)
        noun = "Transport"
    label = f"{noun} {data['sender']} → {data['receiver']} ({data['sent_at']:%d.%m. %H:%M})"
    return ParsedRecord(kind="transport", label=label, data=data), ""


def _survey_record(entry: dict) -> tuple[ParsedRecord | None, str]:
    """A geo scan for a geological survey report; (None, warning) without findings.

    The report's time is when the survey ended, the same moment the text report shows to the
    second. A report without findings may be a failed survey: its keys go into the warning, so
    the format becomes known (see "Record failed scans" in PLAN.md)."""
    report = entry.get("report") if isinstance(entry.get("report"), dict) else {}
    findings = report.get("findings")
    coords = _coords(
        (findings.get("coordinate") if isinstance(findings, dict) else None) or entry.get("target_coordinate") or ""
    )
    if coords is None:
        return None, f"Sondierungsbericht {entry.get('id')} ohne Koordinaten."
    record = geo_scan_record(*coords, findings, entry.get("created_at"))
    if record is None:
        keys = ", ".join(sorted(report)) or "keine"
        return None, (
            f"Sondierungsbericht {entry.get('id')} für {':'.join(map(str, coords))} ohne Messwerte "
            f"(fehlgeschlagen?), Felder: {keys}."
        )
    return record, ""


def _failure(entry: dict) -> str:
    """A warning for a report whose ``failureReason`` is set (since 2026-12-22), else "".

    So far it was null in every report; the warning shows the value, so the format of a failed
    mission becomes known (see "Record failed scans" in PLAN.md)."""
    report = entry.get("report") if isinstance(entry.get("report"), dict) else {}
    reason = report.get("failureReason")
    if reason in (None, "", {}, []):
        return ""
    if not isinstance(reason, str):
        reason = json.dumps(reason, ensure_ascii=False, sort_keys=True)
    mission = MISSIONS.get(entry.get("mission"), str(entry.get("mission") or "?"))
    return f"Bericht {entry.get('id')} ({mission}) meldet einen Fehler: {reason}"[:500]


@register
class ApiFleetReportsParser(Parser):
    """A page of fleet reports (``/messages/fleet-reports?page=…``): transports, ship transfers
    and geological surveys."""

    key = "api_fleet_reports"
    label = "Flottenberichte (JSON aus der Spiel-API, inoffiziell)"
    version = 3  # 3: warning for a report with a "failureReason"

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("reports"), list):
            return 0.0
        reports = _dicts(data["reports"])
        if not reports:
            return 0.6 if "totalCount" in data else 0.0
        return 0.99 if "mission" in reports[0] and "report" in reports[0] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        for entry in _dicts(data.get("reports")):
            failure = _failure(entry)
            if failure:
                result.warnings.append(failure)
            if entry.get("mission") == "geological_scan":
                record, warning = _survey_record(entry)
            elif entry.get("mission") in ("transport", "transfer"):
                record, warning = _report_record(entry)
            else:
                continue
            if record is not None:
                result.records.append(record)
            else:
                result.warnings.append(warning)
        return result


# --------------------------------------------------------------------------- buildings per planet

# Some responses do not name their planet; only the URL has it (``/planet-buildings?planetId=27``).
# The userscript endpoint stores them wrapped with the path and query, the response kept as text:
# {"iudb_capture": {"url": "/planet-buildings?planetId=27"}, "response": "<the response>"}.
CAPTURE_KEY = "iudb_capture"


def unwrap(text: str) -> tuple[dict | None, str]:
    """(response as JSON object, captured URL) of a wrapped response; a plain one has no URL."""
    data = load(text)
    if data is None or not isinstance(data.get(CAPTURE_KEY), dict) or not isinstance(data.get("response"), str):
        return data, ""
    return load(data["response"]), str(data[CAPTURE_KEY].get("url") or "")


def _query_int(url: str, name: str) -> int | None:
    values = parse_qs(urlsplit(url).query).get(name) or [""]
    return int(values[0]) if values[0].isdigit() else None


def _resources(values) -> dict[str, int]:
    """Resource amounts by German name, zeros left out."""
    if not isinstance(values, dict):
        return {}
    return {RESOURCE_NAMES[k]: _int(v) for k, v in values.items() if k in RESOURCE_NAMES and _int(v)}


def _ship_orders(units: list[dict]) -> list[dict]:
    """The ship orders of one planet from its queue, which has one entry per ship.

    Finished ships are no longer listed, so the order's quantity minus the listed ships is done.
    ``running`` are the ends of the ships in production; a waiting ship has no times yet.
    ``unit_seconds`` is the build time of one ship, None while nothing of the order runs."""
    orders: dict[tuple, dict] = {}
    for unit in units:
        game_id = unit.get("shipId")
        if not isinstance(game_id, str) or not game_id:
            continue
        key = (str(unit.get("orderId")), game_id)
        order = orders.setdefault(
            key,
            {
                "order_id": _int(unit.get("orderId")),
                "game_id": game_id,
                "name": str(unit.get("name") or _provisional_name(game_id))[:150],
                "yard": str(unit.get("yardType") or "")[:100],
                "ordered": _int(unit.get("orderQuantity")),
                "running": [],
                "waiting": 0,
                "unit_seconds": None,
            },
        )
        started, completes = _moment(unit.get("startedAt")), _moment(unit.get("completesAt"))
        if completes is None:
            order["waiting"] += 1
            continue
        order["running"].append(completes.isoformat())
        if started is not None:
            order["unit_seconds"] = int((completes - started).total_seconds())
    for order in orders.values():
        listed = len(order["running"]) + order["waiting"]
        order["ordered"] = max(order["ordered"] or 0, listed)
        order["done"] = order["ordered"] - listed
    return list(orders.values())


@register
class ApiConstructionStatusParser(Parser):
    """The build queues of all own planets (``/planet/construction-status``, loaded with the
    home world overview): per planet its id, name, coordinates, build slots, the buildings in
    construction with start, end and the refund on cancelling, and the ship orders."""

    key = "api_construction_status"
    label = "Bauschleifen (JSON aus der Spiel-API, inoffiziell)"
    version = 3  # 2: id of each order (2026-12-27); 3: ship orders (2026-12-29)

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("planets"), list) or not isinstance(data.get("totals"), dict):
            return 0.0
        return 0.99 if "shipsBuilding" in data["totals"] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        planets = []
        for planet in _dicts(data.get("planets")):
            game_id = _int(planet.get("planetId"))
            if game_id is None:
                continue
            buildings = []
            for entry in _dicts(planet.get("buildings")):
                if not isinstance(entry.get("buildingId"), str) or not entry["buildingId"]:
                    continue
                buildings.append(
                    {
                        "order_id": _int(entry.get("id")),
                        "game_id": entry["buildingId"],
                        "name": str(entry.get("name") or _provisional_name(entry["buildingId"]))[:150],
                        "level": _int(entry.get("level")),
                        "started_at": _moment(entry.get("startedAt")),
                        "completes_at": _moment(entry.get("completesAt")),
                        "cancellable": entry.get("cancellable") is True,
                        "refund": _resources(entry.get("refund")),
                    }
                )
            planets.append(
                {
                    "game_id": game_id,
                    "name": str(planet.get("name") or "")[:100],
                    "coords": _coords(planet.get("coordinates")),
                    "slots": _int(planet.get("maxConstructionSlots")),
                    "buildings": buildings,
                    "ships": _ship_orders(_dicts(planet.get("ships"))),
                }
            )
        if planets:
            count = sum(len(p["buildings"]) for p in planets)
            ships = sum(len(s["running"]) + s["waiting"] for p in planets for s in p["ships"])
            label = f"Bauschleifen ({len(planets)} Planeten, {count} Gebäude und {ships} Schiffe im Bau)"
            result.records.append(ParsedRecord(kind="construction_status", label=label, data={"planets": planets}))
        return result


@register
class ApiPlanetBuildingsParser(Parser):
    """Every building of one planet (``/planet-buildings?planetId=…``, loaded with the buildings
    page), one entry per built unit. Counted per building: finished, active, in construction and
    the highest level. The response does not name the planet, so it is only stored when the
    userscript sent it with its URL (``unwrap``)."""

    key = "api_planet_buildings"
    label = "Gebäude eines Planeten (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data, _ = unwrap(text)
        if data is None:
            return 0.0
        buildings = _dicts(data.get("buildings"))
        return 0.99 if buildings and "building_id" in buildings[0] and "completes_at" in buildings[0] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data, url = unwrap(text)
        data = data or {}
        planet_id = _query_int(url, "planetId")
        if planet_id is None:
            result.warnings.append(
                "Diese Antwort nennt ihren Planeten nicht; nur das Userscript schickt ihn mit "
                "(planetId in der Adresse)."
            )
            return result
        counted: dict[str, dict] = {}
        for entry in _dicts(data.get("buildings")):
            game_id = entry.get("building_id")
            if not isinstance(game_id, str) or not game_id:
                continue
            row = counted.setdefault(
                game_id,
                {
                    "game_id": game_id,
                    "name": str(entry.get("building_name") or _provisional_name(game_id))[:150],
                    "count": 0,
                    "active": 0,
                    "in_progress": 0,
                    "level": None,
                },
            )
            if entry.get("completed") is True:
                row["count"] += 1
                if entry.get("is_active") is True:
                    row["active"] += 1
            else:
                row["in_progress"] += 1
            level = _int(entry.get("level"))
            if level is not None and (row["level"] is None or level > row["level"]):
                row["level"] = level
        buildings = sorted(counted.values(), key=lambda row: row["name"].lower())
        record = {"planet_game_id": planet_id, "slots": _int(data.get("maxConstructionSlots")), "buildings": buildings}
        total = sum(row["count"] for row in buildings)
        label = f"Gebäude auf Planet {planet_id} ({total} Gebäude, {len(buildings)} Arten)"
        result.records.append(ParsedRecord(kind="planet_buildings", label=label, data=record))
        return result


# The fields of a foreign fleet seen so far.
MOVEMENT_FIELDS = frozenset(
    "own status eventAt mission flightId recalled departure diplomacy direction returnLeg destination "
    "launchOrigin departureName destinationName launchOriginName phaseStartedAt".split()
)


def _foreign_movement(movement: dict) -> dict:
    mission = str(movement.get("mission") or "")
    return {
        "origin": _coords(movement.get("launchOrigin") or movement.get("departure")),
        "origin_name": str(movement.get("launchOriginName") or movement.get("departureName") or "")[:100],
        "target": _coords(movement.get("destination")),
        "target_name": str(movement.get("destinationName") or "")[:100],
        "mission": MISSIONS.get(mission, mission)[:100],
        "diplomacy": str(movement.get("diplomacy") or "")[:30],
        "incoming": movement.get("direction") != "outgoing" and movement.get("returnLeg") is not True,
        "unloading": movement.get("status") == "unloading",
        "recalled": movement.get("recalled") is True,
        "arrival_at": _moment(movement.get("eventAt")),
    }


@register
class ApiPlanetMovementsParser(Parser):
    """Fleets moving to or from one own planet (``/fleet/planet-movements?planetId=…``, loaded
    with the fleet page), with the planet's warning time. Own flights are only counted, they are
    in ``/fleet/flights`` already. ``foreign`` lists the fleets of other players: origin, mission,
    arrival and diplomacy; the game names neither player nor ships. Only fleets of the own
    alliance (``diplomacy`` "own") have been seen so far (2026-12-29); other codes are kept as
    they are, and fields never seen before add a warning."""

    key = "api_planet_movements"
    label = "Flottenbewegungen eines Planeten (JSON aus der Spiel-API, inoffiziell)"
    version = 2  # 2: foreign fleets with origin, arrival and mission (2026-12-29)

    def recognize(self, text: str) -> float:
        data, _ = unwrap(text)
        if data is None or not isinstance(data.get("movements"), list):
            return 0.0
        return 0.99 if "warningMinutes" in data else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data, _ = unwrap(text)
        movements = _dicts((data or {}).get("movements"))
        foreign = [m for m in movements if m.get("own") is not True]
        unknown = sorted({key for m in foreign for key in m} - MOVEMENT_FIELDS)
        if unknown:
            result.warnings.append(f"Fremde Flotte mit neuen Feldern, noch nicht ausgewertet: {', '.join(unknown)}.")
        record = {
            "coords": _coords((data or {}).get("coordinate")),
            "own": len(movements) - len(foreign),
            "foreign": [_foreign_movement(m) for m in foreign],
            "warning_minutes": _int((data or {}).get("warningMinutes")),
            "scanners": _int((data or {}).get("scannerCount")),
        }
        label = f"Flottenbewegungen ({len(movements)}, davon {len(foreign)} fremde)"
        result.records.append(ParsedRecord(kind="planet_movements", label=label, data=record))
        return result
