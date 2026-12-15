"""Markup the mobile layout relies on (see docs/mobile.md)."""

import re

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db

TABLE_PAGES = [
    "scan_list",
    "player_list",
    "member_list",
    "paste_list",
    "order_list",
    "reservation_list",
    "scan_highscore",
    "universe_statistics",
    "member_planets",
]


def test_base_layout_has_collapsible_navigation(member_client):
    html = member_client.get(reverse("home")).content.decode()
    assert 'class="nav-toggle" aria-controls="mainnav"' in html
    assert 'id="mainnav"' in html
    assert "iudb/js/app.js" in html
    assert 'classList.add("js")' in html


@pytest.mark.parametrize("name", TABLE_PAGES)
def test_tables_scroll_horizontally(member_client, name):
    html = member_client.get(reverse(name)).content.decode()
    tables = re.findall(r"(\S+)\s*<table\b", html)
    assert tables, f"{name} shows no table"
    for before in tables:
        assert before in ('class="overflow-auto">', 'class="table-scroll">'), f"{name}: table without scroll wrapper"


@pytest.mark.parametrize("name", ["scan_list", "player_list", "tech_list"])
def test_filter_panel_is_closed_without_filter_and_open_with_one(member_client, name):
    url = reverse(name)
    assert '<details class="filter-panel">' in member_client.get(url).content.decode()
    html = member_client.get(url, {"q": "x"} if name != "scan_list" else {"rating": "gut"}).content.decode()
    assert '<details class="filter-panel" open>' in html
    assert "Filter (aktiv)" in html


def test_paste_page_offers_clipboard_button_and_keeps_text_unchanged(member_client):
    html = member_client.get(reverse("paste_new")).content.decode()
    assert 'data-paste-into="id_text"' in html
    for attr in ['autocorrect="off"', 'autocapitalize="off"', 'spellcheck="false"']:
        assert attr in html
