"""JSON responses of the game API about the member's alliance and ruler.

Like ``api_json`` these come from the unofficial game API (``api.iceuniverse.de``), forwarded by
the userscript or copied from the browser's developer tools (as of 2026-12-22):

- ``/alliances/me``: the own alliance with its members and their roles -> ``alliance_members``
- ``/alliances/diplomacy``: the alliance's relations (NAP, war, alliance) -> ``diplomacy``
- ``/alliances/treasury``, ``/alliances/treasury/history``, ``/alliances/tax`` and
  ``/alliances/tax/personal``: the parts of the page "Allianzkasse" -> ``alliance_treasury``
  each, marked ``partial``; the handler takes the missing parts from the previous snapshot
- ``/government``: the member's government -> ``government`` (only the choice, no catalogue)
- ``/genetics``: the member's gravity range and genetic traits -> ``genetics``

The records have the same shape as those of the text parsers. Times are local and cut to the
minute like on the text pages, so a treasury entry or a relation pasted as text and sent as
JSON is the same entry. Internal remarks on members (``internal_note``) are not taken over.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from .alliance_treasury import _check_chain, _plain
from .api_json import UNOFFICIAL, _dicts, _ids, _number, load
from .api_player import _moment
from .base import ParsedRecord, Parser, ParseResult, register
from .genetics import _de

ROLES = {"hp": ("hp", "HP"), "hc": ("hc", "HC"), "member": ("member", "Mitglied")}
RELATIONS = {"nap": "Nichtangriffspakt", "war": "Krieg", "ally": "Bündnis"}
TRANSACTION_KINDS = {"tax": "Allianzsteuer", "deposit": "Einzahlung"}
PAYOUT = "Auszahlung"
TAX_MODELS = {"income": "Einkommenssteuer"}
TAX_INTERVALS = {"weekly": "Wöchentlich"}
TAX_STATUS = {"paid": "Bezahlt", "zero_due": "Nichts fällig"}


def _minute(value) -> str | None:
    """An API time as local time cut to the minute, like the text pages show it."""
    moment = _moment(value)
    return moment.replace(second=0).isoformat() if moment else None


def _money(value) -> str | None:
    """ "20644.011200" -> "20644.0112", the plain form of the text parser."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return _plain(Decimal(str(value)))
    except InvalidOperation:
        return None


def _label(value, names: dict[str, str], what: str, warnings: list[str]) -> str:
    """The German label of a game code; unknown codes stay as they are, with a warning."""
    if not isinstance(value, str) or not value:
        return ""
    if value not in names:
        warnings.append(f"Unbekannte {what} „{value}“; der Wert wird so übernommen.")
    return names.get(value, value)


# --------------------------------------------------------------------------- alliance members


@register
class ApiAllianceMembersParser(Parser):
    """The own alliance with its members (``/alliances/me``)."""

    key = "api_alliance_members"
    label = "Allianz-Mitgliederliste (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("alliance"), dict) or not isinstance(data.get("members"), list):
            return 0.0
        return 0.99 if any("username" in m and "role" in m for m in _dicts(data["members"])) else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        alliance = data.get("alliance") or {}
        tag, name = str(alliance.get("tag") or ""), str(alliance.get("name") or "")
        members, warnings, unknown = [], [], False
        for entry in _dicts(data.get("members")):
            player = entry.get("username")
            if not isinstance(player, str) or not player:
                unknown = True
                continue
            role = str(entry.get("role") or "")
            rank, rank_label = ROLES.get(role, ("", role))
            if role not in ROLES:
                unknown = True
                warnings.append(f"Unbekannter Rang „{role}“ bei {player}.")
            members.append({"name": player, "rank": rank, "rank_label": rank_label})
        if members:
            result.records.append(
                ParsedRecord(
                    kind="alliance_members",
                    label=f"Mitgliederliste {('[' + tag + '] ') if tag else ''}{name}".strip(),
                    data={"tag": tag, "name": name, "members": members, "complete": not unknown},
                    warnings=warnings,
                )
            )
        return result


# --------------------------------------------------------------------------- diplomacy


@register
class ApiDiplomacyParser(Parser):
    """The alliance's relations (``/alliances/diplomacy``). Open offers are not taken over."""

    key = "api_diplomacy"
    label = "Diplomatie (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("relations"), list) or "alliance" not in data:
            return 0.0
        return 0.99

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        relations, warnings, complete = [], [], True
        for entry in _dicts(data.get("relations")):
            tag = entry.get("alliance_tag")
            if not isinstance(tag, str) or not tag:
                complete = False
                continue
            status = str(entry.get("status") or "")
            if status not in RELATIONS:
                complete = False
                warnings.append(f"Unbekannte Beziehung „{status}“ zu [{tag}].")
            relations.append(
                {
                    "tag": tag,
                    "name": str(entry.get("alliance_name") or ""),
                    "since": _minute(entry.get("started_at")),
                    "label": RELATIONS.get(status, status),
                    "status": status if status in RELATIONS else "",
                }
            )
        result.records.append(
            ParsedRecord(
                kind="diplomacy",
                label=f"Diplomatie ({len(relations)} Beziehungen)",
                data={"relations": relations, "complete": complete},
                warnings=warnings,
            )
        )
        return result


# --------------------------------------------------------------------------- treasury


def _tax_settings(entry: dict, warnings: list[str]) -> dict:
    rate = _number(entry.get("tax_value"))
    return {
        "model": _label(entry.get("tax_model"), TAX_MODELS, "Steuerart", warnings),
        "rate": None if rate is None else float(rate),
        "interval": _label(entry.get("interval_type"), TAX_INTERVALS, "Steuerperiode", warnings),
    }


@register
class ApiTreasuryParser(Parser):
    """One part of the alliance treasury: balance, transactions, the alliance tax or the member's
    own tax statement. The game loads them as four responses."""

    key = "api_treasury"
    label = "Allianzkasse (JSON aus der Spiel-API, inoffiziell)"
    version = 2  # 2: payouts as "actor → recipient", like the page

    @staticmethod
    def _part(data: dict | None) -> str | None:
        if data is None:
            return None
        if "balance" in data and set(data) <= {"balance", "role"}:
            return "balance"
        if any("transaction_type" in entry for entry in _dicts(data.get("transactions"))):
            return "transactions"
        if isinstance(data.get("current"), dict) and "tax_model" in data["current"]:
            return "tax"
        if isinstance(data.get("period"), dict) and "earned_credits" in data["period"]:
            return "own_tax"
        return None

    def recognize(self, text: str) -> float:
        return 0.99 if self._part(load(text)) else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        part = self._part(data)
        warnings: list[str] = []
        values = {"balance": None, "tax": {}, "own_tax": None, "tax_history": [], "transactions": [], "extra": {}}
        if part == "balance":
            values["balance"] = _money(data.get("balance"))
            label = "Allianzkasse: Kassenstand"
        elif part == "transactions":
            values["transactions"] = self._transactions(data["transactions"], warnings)
            if values["transactions"]:
                values["balance"] = values["transactions"][0]["balance"]  # the newest entry
            warnings.extend(_check_chain(values["balance"], values["transactions"]))
            label = f"Allianzkasse ({len(values['transactions'])} Buchungen)"
        elif part == "tax":
            values["tax"] = _tax_settings(data["current"], warnings)
            label = "Allianzkasse: Allianzsteuer"
        elif part == "own_tax":
            period = data["period"]
            values["own_tax"] = {
                **_tax_settings(period, warnings),
                "period_start": _minute(period.get("period_start")),
                "next_settlement": _minute(period.get("period_end")),
                "income": _money(period.get("earned_credits")),
            }
            values["tax_history"] = [self._settlement(entry, warnings) for entry in _dicts(data.get("history"))]
            label = "Allianzkasse: eigene Steuerabrechnung"
        else:
            return result
        result.records.append(
            ParsedRecord(kind="alliance_treasury", label=label, data={**values, "partial": True}, warnings=warnings)
        )
        return result

    @staticmethod
    def _transactions(entries, warnings: list[str]) -> list[dict]:
        """Newest first, like the page and the response."""
        transactions = []
        for entry in _dicts(entries):
            actor, recipient = str(entry.get("actor") or ""), str(entry.get("recipient") or "")
            code, amount = entry.get("transaction_type"), _money(entry.get("amount"))
            if recipient and amount and amount.startswith("-") and code not in TRANSACTION_KINDS:
                # The code of a payout is not known yet. The kind is part of the booking's key, so it
                # must be the page's word, or a payout pasted and sent would count twice.
                kind = PAYOUT
                warnings.append(f"Unbekannte Buchungsart „{code}“ mit Empfänger; als „{PAYOUT}“ übernommen.")
            else:
                kind = _label(code, TRANSACTION_KINDS, "Buchungsart", warnings)
            transactions.append(
                {
                    "kind": kind,
                    # like the page: a payout shows "who paid out → who got it" ("SpielerB → SpielerA")
                    "member": f"{actor} → {recipient}" if recipient else actor,
                    "at": _minute(entry.get("created_at")),
                    "amount": amount,
                    "balance": _money(entry.get("balance_after")),
                }
            )
        return transactions

    @staticmethod
    def _settlement(entry: dict, warnings: list[str]) -> dict:
        return {
            "at": _minute(entry.get("period_end")),
            "model": _label(entry.get("tax_model"), TAX_MODELS, "Steuerart", warnings),
            "status": _label(entry.get("status"), TAX_STATUS, "Abrechnung", warnings),
            "amount": _money(entry.get("amount_paid")),
            "due": _money(entry.get("amount_due")),
            "extra": [],
        }


# --------------------------------------------------------------------------- ruler


@register
class ApiGovernmentParser(Parser):
    """The member's government (``/government``). The effects are only on the text page."""

    key = "api_government"
    label = "Herrscherinfo: Staatsform (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or "governmentType" not in data or "availableGovernments" not in data:
            return 0.0
        return 0.99

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        chosen = data.get("governmentType")
        if not isinstance(chosen, str) or not chosen:
            result.warnings.append("Noch keine Staatsform gewählt.")
            return result
        name = chosen.replace("_", " ").capitalize()  # "demokratie" -> "Demokratie", as on the page
        result.records.append(
            ParsedRecord(
                kind="government",
                label=f"Staatsform {name}",
                data={"chosen": chosen, "chosen_name": name, "governments": []},
            )
        )
        return result


@register
class ApiGeneticsParser(Parser):
    """The member's gravity range and genetic traits (``/genetics``)."""

    key = "api_genetics"
    label = "Herrscherinfo: Genetik (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data = load(text)
        state = data.get("state") if data else None
        if not isinstance(state, dict) or not isinstance(state.get("gravityRange"), dict):
            return 0.0
        return 0.99

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        state = data["state"]
        low, high = _number(state["gravityRange"].get("min")), _number(state["gravityRange"].get("max"))
        warnings = []
        if low is None or high is None or low > high:
            warnings.append("Gravitationsbereich nicht lesbar.")
            low = high = None
        traits = _dicts(data.get("traits"))
        names = {t.get("id"): t.get("name") for t in traits if isinstance(t.get("id"), str)}
        bought = set(_ids(state.get("purchasedTraits")))
        record = {
            "gravity_min": None if low is None else float(low),
            "gravity_max": None if high is None else float(high),
            "points_received": _number(state.get("earned")),
            "points_spent": _number(state.get("spent")),
            "points_available": _number(state.get("available")),
            "traits": [
                {
                    "name": str(trait.get("name") or trait.get("id") or ""),
                    "effect": "",
                    "cost": _number(trait.get("cost")),
                    "requires": ", ".join(str(names.get(r, r)) for r in _ids(trait.get("requires"))),
                    "research": str(trait.get("research") or ""),
                    "extra": {
                        key: trait[key]
                        for key in ("minGravity", "maxGravity")
                        if isinstance(trait.get(key), (int, float))
                    }
                    | ({"gekauft": True} if trait.get("id") in bought else {}),
                }
                for trait in traits
            ],
        }
        label = f"Genetik: Gravitation {_de(low)} g bis {_de(high)} g" if low is not None else "Genetik"
        result.records.append(ParsedRecord(kind="genetics", label=label, data=record, warnings=warnings))
        return result
