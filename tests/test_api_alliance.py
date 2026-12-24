"""Game API responses about the alliance and the ruler (2026-12-22)."""

import json
from decimal import Decimal

import pytest

from economy.models import TreasurySnapshot, TreasuryTransaction
from ingest.parsers.alliance_treasury import AllianceTreasuryParser
from ingest.parsers.api_alliance import (
    ApiAllianceMembersParser,
    ApiDiplomacyParser,
    ApiGeneticsParser,
    ApiGovernmentParser,
    ApiTreasuryParser,
)
from ingest.parsers.base import all_parsers, detect
from ingest.services import submit
from techtree.models import Government, MemberGovernment
from universe.models import Alliance

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

MEMBERS = "api_alliance_members_2026-12-22.json"
DIPLOMACY = "api_diplomacy_2026-12-22.json"
BALANCE = "api_treasury_2026-12-22.json"
HISTORY = "api_treasury_history_2026-12-22.json"
TAX = "api_tax_2026-12-22.json"
OWN_TAX = "api_tax_personal_2026-12-22.json"
GOVERNMENT = "api_government_2026-12-22.json"
GENETICS = "api_genetics_2026-12-22.json"
ALL = [MEMBERS, DIPLOMACY, BALANCE, HISTORY, TAX, OWN_TAX, GOVERNMENT, GENETICS]


def _record(name):
    text = fixture_text(name)
    (record,) = detect(text).parse(text).records
    return record


@pytest.mark.parametrize(
    ("name", "key"),
    [
        (MEMBERS, "api_alliance_members"),
        (DIPLOMACY, "api_diplomacy"),
        (BALANCE, "api_treasury"),
        (HISTORY, "api_treasury"),
        (TAX, "api_treasury"),
        (OWN_TAX, "api_treasury"),
        (GOVERNMENT, "api_government"),
        (GENETICS, "api_genetics"),
    ],
)
def test_detects_alliance_api_json(name, key):
    assert detect(fixture_text(name)).key == key


@pytest.mark.parametrize(
    "parser", [ApiAllianceMembersParser, ApiDiplomacyParser, ApiTreasuryParser, ApiGovernmentParser, ApiGeneticsParser]
)
@pytest.mark.parametrize(
    "name", ["api_research_2026-12-10.json", "api_planet_2026-12-21.json", "api_fleet_2026-12-21.json", "{}"]
)
def test_alliance_parsers_ignore_other_json(parser, name):
    text = name if name == "{}" else fixture_text(name)
    assert parser().recognize(text) == 0


def test_each_response_has_one_parser():
    for name in ALL:
        text = fixture_text(name)
        assert [p.key for p in all_parsers() if p.recognize(text) > 0] == [detect(text).key], name


def test_alliance_members():
    record = _record(MEMBERS)
    data = record.data
    assert (data["tag"], data["name"]) == ("ALX", "Allianz X")
    assert len(data["members"]) == 14 and data["complete"]
    assert data["members"][0] == {"name": "SpielerA", "rank": "hp", "rank_label": "HP"}
    assert {m["name"] for m in data["members"] if m["rank"] == "hc"} == {
        "SpielerB", "SpielerC", "SpielerD", "SpielerG", "SpielerH", "SpielerK", "SpielerM",
    }  # fmt: skip
    assert "internal_note" not in str(data)
    assert record.warnings == []


def test_alliance_members_unknown_role_makes_the_list_incomplete():
    text = fixture_text(MEMBERS).replace('"role":"hp"', '"role":"general"')
    (record,) = ApiAllianceMembersParser().parse(text).records
    assert not record.data["complete"]
    assert record.data["members"][0]["rank"] == ""
    assert record.warnings == ["Unbekannter Rang „general“ bei SpielerA."]


def test_alliance_members_update_ranks(make_user):
    hc = make_user("SpielerB", "member")
    hc.game_rank = "hc"
    hc.save()
    lead = make_user("SpielerA", "admin")
    submit(fixture_text(MEMBERS), lead)
    lead.refresh_from_db()
    assert lead.game_rank == "hp"


def test_diplomacy_matches_the_text_page():
    data = _record(DIPLOMACY).data
    assert data["complete"]
    assert [(r["tag"], r["status"]) for r in data["relations"]] == [("ALB", "nap"), ("IU", "nap"), ("ALC", "nap")]
    # "Seit 18.11.2026, 05:49" on the text page
    assert data["relations"][1]["since"] == "2026-11-18T05:49:00+01:00"
    assert data["relations"][1]["label"] == "Nichtangriffspakt"


def test_diplomacy_is_stored(make_user):
    submit(fixture_text(DIPLOMACY), make_user("SpielerA", "admin"))
    alliance = Alliance.objects.get(tag="ALB")
    assert alliance.status == "nap" and alliance.name == "Allianz B"


def test_treasury_parts():
    balance = _record(BALANCE).data
    assert balance["balance"] == "20644.0112" and balance["partial"]

    history = _record(HISTORY)
    assert history.warnings == []  # the balances form a chain
    first = history.data["transactions"][0]
    assert first == {
        "kind": "Allianzsteuer",
        "member": "SpielerB",
        "at": "2026-12-21T20:35:00+01:00",
        "amount": "123.958849",
        "balance": "20383.346443",
    }
    assert history.data["transactions"][2]["kind"] == "Einzahlung"
    assert history.data["balance"] == "20383.346443"

    tax = _record(TAX).data["tax"]
    assert tax == {"model": "Einkommenssteuer", "rate": 1.0, "interval": "Wöchentlich"}

    own = _record(OWN_TAX).data
    assert own["own_tax"]["period_start"] == "2026-12-21T20:35:00+01:00"
    assert own["own_tax"]["next_settlement"] == "2026-12-28T20:35:00+01:00"
    assert own["own_tax"]["income"] == "31.158056"
    assert own["tax_history"][1] == {
        "at": "2026-12-14T20:35:00+01:00",
        "model": "Einkommenssteuer",
        "status": "Bezahlt",
        "amount": "147.804306",
        "due": "147.804306",
        "extra": [],
    }
    assert own["tax_history"][0]["status"] == "Nichts fällig"


def test_treasury_unknown_kind_is_kept_with_a_warning():
    text = fixture_text(HISTORY).replace('"deposit"', '"withdrawal"', 1)
    (record,) = ApiTreasuryParser().parse(text).records
    assert record.data["transactions"][2]["kind"] == "withdrawal"
    assert record.warnings == ["Unbekannte Buchungsart „withdrawal“; der Wert wird so übernommen."]


def test_treasury_payout_names_actor_and_recipient_like_the_page():
    data = json.loads(fixture_text(HISTORY))
    data["transactions"][0].update(
        transaction_type="withdrawal", amount="-2.000000", actor="SpielerB", recipient="SpielerA"
    )
    (record,) = ApiTreasuryParser().parse(json.dumps(data)).records
    assert record.data["transactions"][0]["member"] == "SpielerB → SpielerA"
    original = json.loads(fixture_text(HISTORY))["transactions"][1]
    assert original["recipient"] is None  # deposits name only the member
    assert record.data["transactions"][1]["member"] == original["actor"]


def test_treasury_payout_from_text_and_json_is_stored_once(member):
    """The payout's code in the API is not known yet; any code must give the page's booking."""
    submit(fixture_text("alliance_treasury_payouts_2026-12-18.txt"), member)
    count = TreasuryTransaction.objects.count()
    data = json.loads(fixture_text(HISTORY))
    payout = {
        **data["transactions"][0],
        "transaction_type": "some_code",
        "amount": "-2.000000",
        "balance_after": "1.000000",
        "actor": "SpielerB",
        "recipient": "SpielerA",
        "created_at": "2026-11-27T12:32:10Z",
    }
    text = json.dumps({**data, "transactions": [payout]})
    (record,) = ApiTreasuryParser().parse(text).records
    assert record.warnings == ["Unbekannte Buchungsart „some_code“ mit Empfänger; als „Auszahlung“ übernommen."]
    submit(text, member)
    assert TreasuryTransaction.objects.count() == count


def test_treasury_entry_from_text_and_json_is_stored_once(member):
    """The same entry pasted from the page and sent by the userscript."""
    text = (
        "Aktueller Kassenstand\n20.383,346443 Credits\nTransaktionshistorie\n"
        "Allianzsteuer\nSpielerB\n21.12.26, 20:35\n+123,958849\nStand: 20.383,346443\n"
    )
    (record,) = AllianceTreasuryParser().parse(text).records
    assert record.data["transactions"][0] == _record(HISTORY).data["transactions"][0]
    submit(text, member)
    submit(fixture_text(HISTORY), member)
    assert TreasuryTransaction.objects.count() == 4
    assert TreasuryTransaction.objects.filter(member_name="SpielerB").count() == 1


def test_treasury_parts_complete_each_other(member, make_user):
    """Four responses for one page: the newest snapshot still has balance and tax."""
    other = make_user("andere", "member")
    for name, user in [(OWN_TAX, member), (TAX, other), (HISTORY, other), (BALANCE, other)]:
        submit(fixture_text(name), user)

    latest = TreasurySnapshot.objects.first()
    assert latest.balance == Decimal("20644.0112")
    assert (latest.tax_model, latest.tax_rate, latest.tax_interval) == ("Einkommenssteuer", 1.0, "Wöchentlich")
    # the own tax statement is someone else's: not copied into this member's snapshot
    assert latest.user == other and latest.income is None
    own = TreasurySnapshot.objects.get(user=member)
    assert own.income == Decimal("31.158056")
    assert own.last_settlement["status"] == "Nichts fällig"


def test_government(member):
    record = _record(GOVERNMENT)
    assert record.data == {"chosen": "demokratie", "chosen_name": "Demokratie", "governments": []}
    Government.objects.create(key="demokratie", name="Demokratie")
    submit(fixture_text(GOVERNMENT), member)
    assert MemberGovernment.objects.get(user=member).government.key == "demokratie"


def test_government_without_choice():
    text = fixture_text(GOVERNMENT).replace('"governmentType":"demokratie"', '"governmentType":null')
    result = ApiGovernmentParser().parse(text)
    assert result.records == [] and "Noch keine Staatsform gewählt." in result.warnings


def test_genetics(member):
    record = _record(GENETICS)
    assert record.label == "Genetik: Gravitation 0,5 g bis 2 g"
    data = record.data
    assert (data["gravity_min"], data["gravity_max"]) == (0.5, 2.0)
    assert (data["points_received"], data["points_spent"], data["points_available"]) == (0, 0, 0)
    assert data["traits"][2]["name"] == "Ich bin Platt V2.0"
    assert data["traits"][2]["requires"] == "Da bin ich platt"
    assert data["traits"][2]["extra"] == {"maxGravity": 12}
    submit(fixture_text(GENETICS), member)
    member.refresh_from_db()
    assert (member.gravity_min, member.gravity_max) == (0.5, 2.0)
