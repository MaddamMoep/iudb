import pytest

from ingest.parsers.util import (
    clean_lines,
    find_labeled,
    parse_bool,
    parse_coords,
    parse_datetime,
    parse_decimal_small,
    parse_float,
    parse_int,
    parse_percent,
)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("0.89", 0.89),
        ("0,89", 0.89),
        ("157%", 157.0),
        ("157 %", 157.0),
        ("1.234,5", 1234.5),
        ("1,234.5", 1234.5),
        ("500.000", 500000.0),
        ("500,000", 500000.0),
        ("2.500.000", 2500000.0),
        ("-40", -40.0),
        ("keine Zahl", None),
    ],
)
def test_parse_float(text, expected):
    assert parse_float(text) == expected


def test_parse_int_and_small_decimal():
    assert parse_int("350.000 Eis") == 350000
    assert parse_decimal_small("1,050") == 1.05
    assert parse_decimal_small("0.4 g") == 0.4


def test_parse_coords_formats():
    assert parse_coords("3-42-3") == (3, 42, 3)
    assert parse_coords("[3:42:3]") == (3, 42, 3)
    assert parse_coords("Planet 2 : 118 : 10") == (2, 118, 10)
    assert parse_coords("nichts") is None


def test_parse_datetime_variants():
    dt = parse_datetime("08.12.2026 14:32")
    assert (dt.year, dt.month, dt.day, dt.hour, dt.minute) == (2026, 12, 8, 14, 32)
    assert parse_datetime("03.12.2026, 21:05").hour == 21
    assert parse_datetime("7.12.26 um 9:15:30").second == 30
    assert parse_datetime("32.13.2026 10:00") is None


def test_parse_bool():
    assert parse_bool("Ja") is True
    assert parse_bool("vorhanden") is True
    assert parse_bool("Nein") is False
    assert parse_bool("kein Mond") is False
    assert parse_bool("vielleicht") is None


def test_clean_lines_drops_info_icons():
    assert clean_lines("Lebensbedingungen\n i \n\n130%\n") == ["Lebensbedingungen", "130%"]


def test_find_labeled_same_and_next_line():
    lines = ["Eisendichte: 94%", "Chemiedichte", "112%"]
    assert find_labeled(lines, "Eisendichte") == ("94%", 0, 0)
    assert find_labeled(lines, "Chemiedichte") == ("112%", 1, 2)
    assert find_labeled(lines, "Gravitation") == (None, None, None)


def test_parse_percent_single_separator_is_decimal():
    assert parse_percent("159,355 %") == 159.355
    assert parse_percent("i 34,75 %") == 34.75
    assert parse_percent("100,00 %") == 100.0
    assert parse_percent("94%") == 94
