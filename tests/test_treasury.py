"""Alliance treasury: parser, storing transactions once and the treasury page."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from core.templatetags.iudb import de_amount
from economy.models import TreasurySnapshot, TreasuryTransaction
from ingest.models import Paste
from ingest.parsers.alliance_treasury import AllianceTreasuryParser
from ingest.parsers.base import detect
from ingest.parsers.util import parse_money
from ingest.services import process, submit

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

TREASURY = "alliance_treasury_2026-12-14.txt"
WITH_TAX = "alliance_treasury_2026-12-15.txt"


def _parse(text):
    (record,) = AllianceTreasuryParser().parse(text).records
    return record


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("18.000,00001 Credits", "18000.00001"),
        ("+0,001", "0.001"),
        ("+1.000", "1000"),
        ("Stand: 12.345,6789", "12345.6789"),
        ("−250,5", "-250.5"),
        ("-1.000", "-1000"),
    ],
)
def test_parse_money(text, expected):
    assert parse_money(text) == Decimal(expected)


def test_de_amount():
    assert de_amount(Decimal("18000.00001")) == "18.000,00001"
    assert de_amount(Decimal("1000")) == "1.000"
    assert de_amount(Decimal("-0.000001")) == "-0,000001"
    assert de_amount(Decimal("14816.925385"), 2) == "14.816,93"
    assert de_amount(None) == "–"


def test_treasury_parser():
    text = fixture_text(TREASURY)
    assert detect(text).key == "alliance_treasury"
    record = _parse(text)
    data = record.data
    assert record.warnings == []
    assert data["balance"] == "18000.00001"
    assert data["tax"] == {"model": "Einkommenssteuer", "rate": 1.0, "interval": "Wöchentlich"}
    assert data["own_tax"]["income"] == "14816.925385"
    assert data["own_tax"]["period_start"].startswith("2026-12-07T20:35")
    assert data["own_tax"]["next_settlement"].startswith("2026-12-14T20:35")
    assert data["tax_history"] == [] and data["extra"] == {}
    transactions = data["transactions"]
    assert len(transactions) == 30
    assert transactions[0] == {
        "kind": "Einzahlung",
        "member": "SpielerA",
        "at": transactions[0]["at"],
        "amount": "0.000001",
        "balance": "18000.00001",
    }
    assert transactions[0]["at"].startswith("2026-12-11T02:01")
    assert (transactions[-1]["member"], transactions[-1]["amount"], transactions[-1]["balance"]) == (
        "SpielerD",
        "1000",
        "1000",
    )
    assert sum(Decimal(t["amount"]) for t in transactions) == Decimal(data["balance"])


def test_other_alliance_pages_are_not_the_treasury():
    for name in ("alliance_members_2026-12-09.txt", "diplomacy_2026-12-09.txt"):
        assert AllianceTreasuryParser().recognize(fixture_text(name)) == 0.0


def test_gap_in_the_history_is_reported():
    text = fixture_text(TREASURY).replace("+5.000\nStand: 18.000\n", "+4.000\nStand: 18.000\n")
    assert any("fehlt etwas" in warning for warning in _parse(text).warnings)


def test_withdrawal_and_entry_without_member():
    text = fixture_text(TREASURY).replace(
        "Transaktionshistorie\n",
        "Transaktionshistorie\nSteuereinnahme\n14.12.26, 20:35\n+148,169254\nStand: 17.648,169264\n"
        "Auszahlung\nSpielerB\n12.12.26, 10:00\n−500\nStand: 17.500,00001\n",
    )
    record = _parse(text)
    first, second = record.data["transactions"][:2]
    assert (first["kind"], first["member"], first["amount"]) == ("Steuereinnahme", "", "148.169254")
    assert (second["kind"], second["member"], second["amount"]) == ("Auszahlung", "SpielerB", "-500")
    assert any("Kassenstand passt nicht" in warning for warning in record.warnings)


def test_tax_history_and_tax_transactions():
    record = _parse(fixture_text(WITH_TAX))
    data = record.data
    assert record.warnings == []
    assert data["balance"] == "20051.495753"
    assert data["own_tax"]["income"] is None  # "– Credits" at the start of a period
    assert data["own_tax"]["period_start"].startswith("2026-12-14T20:35")
    (settlement,) = data["tax_history"]
    assert settlement["at"].startswith("2026-12-14T20:35")
    assert (settlement["model"], settlement["status"]) == ("Einkommenssteuer", "Bezahlt")
    assert (settlement["amount"], settlement["due"], settlement["extra"]) == ("147.804306", "147.804306", [])
    transactions = data["transactions"]
    assert len(transactions) == 44
    taxes = [t for t in transactions if t["kind"] == "Allianzsteuer"]
    assert len(taxes) == 14 and all(t["member"] for t in taxes)
    assert {"member": "SpielerM", "amount": "147.804306"}.items() <= next(
        t for t in taxes if t["member"] == "SpielerM"
    ).items()
    # the older 30 entries are the same as in the copy from the day before
    assert transactions[14:] == _parse(fixture_text(TREASURY)).data["transactions"]


def test_unknown_tax_history_is_kept():
    text = fixture_text(TREASURY).replace(
        "Noch keine Steuerabrechnungen vorhanden.", "Abrechnung folgt\n14.12.26, 20:35\nEinkommenssteuer\nBezahlt"
    )
    record = _parse(text)
    assert record.data["extra"]["Steuerhistorie"] == ["Abrechnung folgt"]
    assert record.data["tax_history"][0]["amount"] is None
    assert any("Steuerhistorie" in warning for warning in record.warnings)
    assert any("nicht vollständig lesbar" in warning for warning in record.warnings)


# --- storing ------------------------------------------------------------------------------------


def test_treasury_is_stored_once(member, make_user):
    spieler_a = make_user("SpielerA", "member")
    result = submit(fixture_text(TREASURY), member)
    paste = result.paste
    assert (paste.parser_key, paste.status) == ("alliance_treasury", Paste.Status.OK)
    snapshot = TreasurySnapshot.objects.get()
    assert (snapshot.user, snapshot.balance, snapshot.tax_rate) == (member, Decimal("18000.00001"), 1.0)
    assert snapshot.income == Decimal("14816.925385")
    assert snapshot.expected_tax == Decimal("148.16925385")
    assert TreasuryTransaction.objects.count() == 30
    assert TreasuryTransaction.objects.filter(member=spieler_a).count() == 14
    # the ten identical deposits of one minute stay apart through their balance
    assert TreasuryTransaction.objects.filter(member_name="SpielerA", amount=Decimal("0.000001")).count() == 10
    newest = TreasuryTransaction.objects.first()
    assert newest.balance == Decimal("18000.00001")

    process(paste)  # reparse is idempotent
    assert TreasuryTransaction.objects.count() == 30 and TreasurySnapshot.objects.count() == 1

    # another member pastes a newer copy with one new deposit
    newer = (
        fixture_text(TREASURY)
        .replace(
            "Aktueller Kassenstand\n18.000,00001 Credits",
            "Aktueller Kassenstand\n18.100,00001 Credits",
        )
        .replace(
            "Transaktionshistorie\n",
            "Transaktionshistorie\nEinzahlung\nSpielerC\n12.12.26, 09:00\n+100\nStand: 18.100,00001\n",
        )
    )
    submit(newer, spieler_a)
    assert TreasuryTransaction.objects.count() == 31
    assert TreasurySnapshot.objects.first().balance == Decimal("18100.00001")
    assert TreasuryTransaction.objects.first().member_name == "SpielerC"


def test_member_is_linked_when_the_account_appears_later(member, make_user):
    paste = submit(fixture_text(TREASURY), member).paste
    assert not TreasuryTransaction.objects.filter(member__isnull=False).exists()
    spieler_b = make_user("spielerb", "member")
    process(paste)
    assert TreasuryTransaction.objects.filter(member=spieler_b).count() == 2


def test_older_paste_does_not_become_the_latest(member):
    old = submit(fixture_text(TREASURY), member).paste
    submit(fixture_text(TREASURY).replace("18.000,00001 Credits", "18.000,00002 Credits"), member)
    Paste.objects.filter(pk=old.pk).update(submitted_at=timezone.now() - timedelta(days=1))
    old.refresh_from_db()
    process(old)
    assert TreasurySnapshot.objects.first().balance == Decimal("18000.00002")


# --- page ---------------------------------------------------------------------------------------


def test_treasury_page(member_client, member):
    assert "Noch keine Daten" in member_client.get(reverse("treasury")).content.decode()
    submit(fixture_text(TREASURY), member)
    response = member_client.get(reverse("treasury"))
    content = response.content.decode()
    assert "18.000,00001 Credits" in content and "Einkommenssteuer" in content
    assert "14.816,93" in content and "148,17" in content
    totals = {row["member_name"]: row["total"] for row in response.context["members"]}
    assert totals["SpielerB"] == Decimal("6000") and totals["SpielerA"] == Decimal("844.67891")


def test_treasury_page_counts_payouts_for_the_receiver(member_client, member):
    submit(fixture_text("alliance_treasury_payouts_2026-12-18.txt"), member)
    response = member_client.get(reverse("treasury"))
    rows = {row["member_name"]: row for row in response.context["members"]}
    assert not any("→" in name for name in rows)
    assert rows["SpielerA"]["withdrawals"] == Decimal("-2")
    assert rows["SpielerB"]["withdrawals"] == Decimal("-8571.242063")
    assert rows["SpielerE"]["withdrawals"] is None and rows["SpielerE"]["count"] == 1
    assert "SpielerB → SpielerA" in response.content.decode()  # the history shows both names


def test_treasury_page_with_tax_settlement(member_client, member):
    submit(fixture_text(TREASURY), member)
    submit(fixture_text(WITH_TAX), member)
    response = member_client.get(reverse("treasury"))
    (statement,) = response.context["statements"]
    assert statement.income is None and statement.expected_tax is None
    assert statement.last_settlement["amount"] == Decimal("147.804306")
    content = response.content.decode()
    assert "20.051,495753 Credits" in content and "147,80" in content and "Bezahlt" in content
    assert TreasuryTransaction.objects.count() == 44


def test_guests_do_not_see_the_treasury(client, guest):
    client.force_login(guest)
    assert client.get(reverse("treasury")).status_code == 403
