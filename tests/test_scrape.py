from pathlib import Path

import pytest

from scrape_embarcadero import parse_listings, parse_tenants, split_units

FIXTURE = Path(__file__).parent / "fixtures" / "rentals.html"


@pytest.fixture(scope="module")
def rows():
    return parse_listings(FIXTURE.read_text(encoding="utf-8"))


def test_row_count(rows):
    assert len(rows) == 9 + 10 + 8 + 8 + 8 + 2 + 2 + 1 == 48


def test_unit_row(rows):
    r = next(r for r in rows if r["address"] == "6596 El Greco, Unit 3")
    assert r == {
        "company": "Embarcadero Co.",
        "category": "ONE-BEDROOM (UNFURNISHED APTS.) - TWO TENANTS MAX",
        "address": "6596 El Greco, Unit 3",
        "building": "6596 El Greco",
        "unit": "3",
        "notes": None,
        "price": 1950.0,
        "is_per_bed": False,
        "max_occupancy": 2,
        "status": "Rented",
    }


def test_notes_and_ampersand(rows):
    got = [r for r in rows if r["building"] == "6604 Sabado Tarde"]
    assert [r["unit"] for r in got] == ["A", "B"]
    assert all(r["notes"] == "2 Baths" and r["price"] == 4300.0 for r in got)
    assert all(r["max_occupancy"] == 4 for r in got)


def test_house(rows):
    (r,) = [r for r in rows if r["building"] == "6669 Trigo"]
    assert r["unit"] is None and r["address"] == "6669 Trigo"
    assert r["notes"] == "2-1/2 Baths" and r["max_occupancy"] == 7


def test_irregular_spaces(rows):
    units = [r["unit"] for r in rows if r["building"] == "6504 Pardall"]
    assert units == [str(i) for i in range(1, 9)]


def test_per_building_counts(rows):
    assert sum(r["building"] == "6509 Madrid" for r in rows) == 10
    assert sum(r["max_occupancy"] == 6 for r in rows) == 2


def test_skips_and_reset():
    html = """<table><tr><td><table><tr><td>x</td></tr></table></td></tr>
    <tr><td>Address</td><td>Price</td><td>Status</td></tr>
    <tr><td>TWO-BEDROOM - FOUR TENANTS MAX</td></tr>
    <tr><td>1 A St, Unit 1</td><td>$1,000</td><td>Open</td></tr>
    <tr><td>3 B St</td><td>Call us</td><td>Open</td></tr>
    <tr><td>LOFT APTS</td></tr>
    <tr><td>2 B St</td><td>$2,000.50</td><td>Open</td></tr></table>"""
    a, b = parse_listings(html)
    assert (a["max_occupancy"], a["address"]) == (4, "1 A St, Unit 1")
    assert (b["max_occupancy"], b["category"], b["price"]) == (None, "LOFT APTS", 2000.5)


def test_empty_page():
    assert parse_listings("<html></html>") == []


@pytest.mark.parametrize("text,expected", [
    ("TWO TENANTS MAX", 2),
    ("ONE TENANT MAX", 1),
    ("3 TENANTS MAX", 3),
    ("TEN TENANTS", 10),
    ("MAX 5 TENANTS", 5),
    ("UP TO EIGHT TENANTS", 8),
    ("twelve tenants max", 12),
    ("SEVEN-BEDROOM HOUSE (UNFURNISHED) - SEVEN TENANTS MAX", 7),
    ("STUDIO APARTMENTS", None),
    ("", None),
])
def test_parse_tenants(text, expected):
    assert parse_tenants(text) == expected


@pytest.mark.parametrize("address,expected", [
    ("6596 El Greco, Units 1, 2, 3", ("6596 El Greco", ["1", "2", "3"], None)),
    ("6504 Pardall, Units 1, 2,  3, 4", ("6504 Pardall", ["1", "2", "3", "4"], None)),
    ("6604 Sabado Tarde, Units A & B (2 Baths)", ("6604 Sabado Tarde", ["A", "B"], "2 Baths")),
    ("6604 Sabado Tarde, Units A and B", ("6604 Sabado Tarde", ["A", "B"], None)),
    ("6669 Trigo (2-1/2 Baths)", ("6669 Trigo", [], "2-1/2 Baths")),
    ("6669 Trigo", ("6669 Trigo", [], None)),
    ("6509 Madrid, Unit A", ("6509 Madrid", ["A"], None)),
    ("6509 Madrid Unit A", ("6509 Madrid", ["A"], None)),
    ("6509 Madrid, Units 1-4", ("6509 Madrid", ["1", "2", "3", "4"], None)),
    ("6509 Madrid, Units A-D", ("6509 Madrid", list("ABCD"), None)),
    ("6509 Madrid, Units 1 thru 3", ("6509 Madrid", ["1", "2", "3"], None)),
    ("6509 Madrid, Units 1-2, 5 & 7 (Furnished)", ("6509 Madrid", ["1", "2", "5", "7"], "Furnished")),
])
def test_split_units(address, expected):
    assert split_units(address) == expected
