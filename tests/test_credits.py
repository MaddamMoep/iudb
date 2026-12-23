"""Credits per planet: tax, welfare and net from the game API, the balance counted once per member."""

import pytest
from django.urls import reverse

from economy.models import PlanetStatus
from ingest.parsers.api_player import ApiPlanetParser
from ingest.parsers.planet_status import parse_status
from ingest.services import submit
from tests.helpers import fixture_text

HOMEWORLD = "api_planet_2026-12-21.json"  # before the update: only "taxSettings"
COLONY = "api_planet_2026-12-22.json"  # after the update: "creditEconomy"
SIDEBAR = "start_page_colony_2026-12-21.txt"


def _credits(name):
    (record,) = ApiPlanetParser().parse(fixture_text(name)).records
    return record.data["resources"]["Credits"]


def test_api_credits_are_the_planets_own():
    # the balance and "hourlyRates.credits" (+17,22/h) belong to the player; the colony costs 2,50/h
    assert _credits(COLONY) == {
        "amount": 10809,
        "per_hour": -2.5,
        "player_per_hour": 17.22,
        "gross_per_hour": 0,
        "welfare_per_hour": 2.5,
        "tax_percent": 0,
    }


def test_api_credits_before_the_update_from_tax_settings():
    credits = _credits(HOMEWORLD)
    assert (credits["per_hour"], credits["player_per_hour"], credits["tax_percent"]) == (3.42, 2.13, 4)
    assert (credits["gross_per_hour"], credits["welfare_per_hour"]) == (7.33, 3.91)


def test_sidebar_rate_with_three_decimals():
    """The page writes German numbers: "+5,643/h" is 5,643 credits per hour, not 5643."""
    text = fixture_text(SIDEBAR).replace("💰 Credits(+7,3/h)", "💰 Credits(+5,643/h)")
    assert parse_status(text)["resources"]["Credits"]["per_hour"] == 5.643
    assert parse_status(fixture_text(SIDEBAR))["resources"]["Credits"]["per_hour"] == 7.3


@pytest.mark.django_db
def test_overview_counts_the_balance_once(member, member_client):
    submit(fixture_text(HOMEWORLD), member)  # 3:40:3, balance 11.691, +3,42/h
    submit(fixture_text(COLONY), member)  # 3:41:8, newer: balance 10.809, −2,50/h
    assert PlanetStatus.objects.filter(user=member, is_latest=True).count() == 2
    response = member_client.get(reverse("economy_overview"))
    index = [key for key, _ in response.context["columns"]].index("credits")
    (group,) = response.context["members"]
    total = group["totals"][index]
    assert total["amount"] == 10809  # the newest balance, not 11.691 + 10.809
    assert round(total["per_hour"], 2) == 0.92  # the planets' own rates add up
    assert response.context["total"][index]["amount"] == 10809
    content = response.content.decode()
    assert "Steuern 0 %: +0,00/h · Sozialkosten −2,50/h · alle Planeten 17,22/h" in content
