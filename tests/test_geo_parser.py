from ingest.parsers.base import detect
from ingest.parsers.geo_report import GeoReportParser
from tests.helpers import fixture_text


def parse(name):
    return GeoReportParser().parse(fixture_text(name))


def test_new_format_all_fields():
    result = parse("synthetic_geo_report_new.txt")
    assert len(result.records) == 1
    data = result.records[0].data
    assert (data["galaxy"], data["system"], data["position"]) == (2, 99, 7)
    assert data["reported_at"].startswith("2026-12-08T14:32:00")
    assert data["planet_type"] == "Steinplanet"
    assert data["life_conditions"] == 130
    assert data["ice_amount"] == 500000
    assert data["iron_density"] == 94
    assert data["chem_density"] == 112
    assert data["ice_density"] == 40
    assert data["gravity"] == 0.89
    assert data["has_moon"] is False
    assert "specials" not in data  # "Keine weiteren besonderen Eigenschaften." means none
    assert data["extra"] == {}
    assert result.records[0].warnings == []


def test_real_report_with_page_frame_and_info_icons():
    result = parse("geo_report_2026-12-09.txt")
    assert len(result.records) == 1
    record = result.records[0]
    data = record.data
    assert (data["galaxy"], data["system"], data["position"]) == (3, 43, 2)
    assert data["reported_at"].startswith("2026-12-09T00:20:16")
    assert data["planet_type"] == "Gesteinsplanet"
    assert data["life_conditions"] == 173
    assert data["ice_amount"] == 2820000
    assert data["iron_density"] == 55
    assert data["chem_density"] == 35
    assert data["ice_density"] == 94
    assert data["gravity"] == 2.68
    assert data["has_moon"] is False
    assert "specials" not in data  # "Keine weiteren besonderen Eigenschaften." means none
    assert data["extra"] == {}
    assert record.warnings == []


def test_values_in_same_line_as_labels():
    data = parse("synthetic_geo_report_inline.txt").records[0].data
    assert (data["system"], data["position"]) == (100, 3)
    assert data["life_conditions"] == 124
    assert data["ice_amount"] == 350000
    assert data["iron_density"] == 101
    assert data["gravity"] == 0.95
    assert data["has_moon"] is True
    assert data["reported_at"].startswith("2026-12-09T21:05")


def test_two_reports_and_unknown_field_goes_to_extra():
    records = parse("synthetic_geo_two_reports.txt").records
    assert [r.label for r in records] == ["Geoscan 2:99:1", "Geoscan 2:101:4"]
    first, second = (r.data for r in records)
    assert first["gravity"] == 1.05
    assert first["has_moon"] is True
    assert first["extra"] == {"Strahlung": "hoch"}
    assert second["planet_type"] == "Eisplanet"
    assert second["ice_amount"] == 2500000
    assert second["specials"] == "Eisquelle"


def test_message_list_only_gives_hint():
    result = parse("synthetic_geo_message_list.txt")
    assert result.records == []
    assert "Nachrichtenliste" in result.warnings[0]


def test_detection():
    assert detect(fixture_text("synthetic_geo_report_new.txt")).key == "geo_report"
    assert detect(fixture_text("unrecognized.txt")) is None


def test_special_property_with_glued_info_icon():
    data = parse("geo_report_gold_2026-12-08.txt").records[0].data
    assert (data["system"], data["position"]) == (42, 5)
    assert data["life_conditions"] == 39
    assert data["specials"] == "Gold"
    assert data["extra"] == {}


def test_special_property_with_value():
    data = parse("geo_report_spring_2026-12-08.txt").records[0].data
    assert data["iron_density"] == 64.4
    assert data["chem_density"] == 72.8
    assert data["specials"] == "Natürliche Quelle (15 / h), Wenig Rohstoffe"
    assert data["extra"] == {}


def test_decimal_percentages_with_three_digits():
    """'159,355 %' is a decimal, not 159355 (single separator followed by three digits)."""
    data = parse("geo_report_decimals_2026-12-12.txt").records[0].data
    assert (data["galaxy"], data["system"], data["position"]) == (2, 98, 4)
    assert data["life_conditions"] == 34.75
    assert data["ice_amount"] == 1827000
    assert data["iron_density"] == 45.5
    assert data["chem_density"] == 159.355
    assert data["ice_density"] == 60.9
    assert data["gravity"] == 1.87
    assert data["has_moon"] is False
    assert data["specials"] == "Natürliche Quelle (36 / h), Wenig Rohstoffe, Radioaktiv"


def test_open_tooltip_is_not_a_special():
    """Copied with the tooltip open: "AsteroidengürteliEin Asteroidengürtel ermöglicht ..." and the
    footer "Aktuelle Balancingwerte. ..." must give the property name only."""
    (record,) = parse("geo_report_tooltip_2026-12-13.txt").records
    assert (record.data["system"], record.data["position"]) == (98, 3)
    assert record.data["specials"] == "Asteroidengürtel"
    assert record.data["extra"] == {}
    (record,) = parse("geo_report_tooltip_2026-12-15.txt").records
    assert record.data["specials"] == "Ureinwohner"
    assert "ice_amount" not in record.data  # the game no longer reports "Natürliches Eisvorkommen"
    assert record.data["extra"] == {"Wasser durch Ureinwohner": "i 24 / h"}


def test_page_frame_glued_to_last_line_is_cut_off():
    """Several open reports copied in a row: the page frame follows each report, glued to its last
    line ("Planetarer RingiIceUniverse Pinguin-Logo"). Sidebar and planet status must not end up
    in the specials or in extra."""
    records = parse("geo_report_glued_frame_2026-12-16.txt").records
    by_position = {record.data["position"]: record.data for record in records}
    assert sorted(by_position) == [2, 3]
    assert "specials" not in by_position[2]  # "Keine weiteren besonderen Eigenschaften."
    assert by_position[2]["gravity"] == 1.3
    assert by_position[3]["specials"] == "Asteroidengürtel, Gold, Planetarer Ring"
    assert by_position[3]["gravity"] == 1.99
    for data in by_position.values():
        assert data["extra"] == {}


def test_report_copied_without_its_heading():
    text = fixture_text("geo_report_no_heading_2026-12-24.txt")
    assert detect(text).key == "geo_report"
    (record,) = parse("geo_report_no_heading_2026-12-24.txt").records
    data = record.data
    assert (data["galaxy"], data["system"], data["position"]) == (2, 19, 8)
    assert (data["life_conditions"], data["iron_density"], data["chem_density"], data["ice_density"]) == (
        92,
        104,
        168,
        47,
    )
    assert (data["gravity"], data["has_moon"]) == (2.46, False)
    assert data["specials"] == "Asteroidengürtel, Planetarer Ring" and data["extra"] == {}
    assert detect("Koordinaten: 2-19-8\nLebensbedingungen: i 92 %") is None


def test_heading_wins_over_the_coordinates_line():
    text = "Geologischer Sondierungsbericht: 2-19-8\n" + fixture_text("geo_report_no_heading_2026-12-24.txt")
    assert len(GeoReportParser().parse(text).records) == 1
