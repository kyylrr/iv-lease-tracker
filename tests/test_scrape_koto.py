import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrape_koto as sk  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def read():
    with open(os.path.join(FIX, "koto_listings_sample.html"), encoding="utf-8") as f:
        return f.read()


def test_zip_filter_counts():
    units, seen = sk.parse_listings(read())
    assert seen == 4
    assert len(units) == 3
    assert all("Goleta, CA 93117" in u["address"] for u in units)
    assert not any("Santa Barbara" in u["address"] for u in units)


def test_exact_fields():
    u = sk.parse_listings(read())[0][0]
    assert u["company"] == "Koto Group"
    assert u["address"] == "6532 Sabado Tarde - One Bedroom/One Bathroom, Goleta, CA 93117"
    assert u["category"] == "1BR/1BA"
    assert u["price"] == 2876.0 and u["is_per_bed"] is False
    assert u["beds"] == 1 and u["baths"] == 1.0 and u["sqft"] == 650
    assert u["status"] == "Available"
    assert u["vacate_date"] == "2027-07-01"
    assert u["utilities_included"] == ["Internet"]
    assert u["lease_term"] == "2027-28 academic year"
    assert u["deposit"] is None and u["annual_parking"] is None
    assert u["detail_url"] == (
        "https://kotogroup.appfolio.com/listings/detail/88c9fa12-c8e0-4f33-8214-ef9417f4c5e0")
    assert u["description"].startswith("6532 Sabado Tarde One Bedroom/One Bathroom- Close to Campus!!")
    assert "2027-28 academic year" in u["description"]


def test_occupancy_text_and_fallback():
    units = sk.parse_listings(read())[0]
    by = {u["address"]: u for u in units}
    parsed = by["6532 Sabado Tarde - One Bedroom/One Bathroom, Goleta, CA 93117"]
    assert parsed["max_occupancy"] == 2 and parsed["occupancy_guessed"] is False  # "accommodating 2 residents"
    guessed = by["6565 Sabado Tarde, Goleta, CA 93117"]
    assert guessed["max_occupancy"] == 2 and guessed["occupancy_guessed"] is True
    assert guessed["sqft"] is None and guessed["utilities_included"] == []
    maxed = by["6568 Sabado Tarde - 2, Goleta, CA 93117"]
    assert maxed["max_occupancy"] == 2 and maxed["occupancy_guessed"] is False  # "maximum of 2 residents"
    assert maxed["lease_term"] == "2027-28 term"


def test_helpers():
    assert sk.parse_max_occupancy("Max occupancy: 4") == 4
    assert sk.parse_max_occupancy("sleeps up to 5 people") == 5
    assert sk.parse_max_occupancy("for two occupants") == 2
    assert sk.parse_max_occupancy("nice place") is None
    assert sk.parse_bed_bath("Studio / 1 ba") == (0, 1.0)
    assert sk.parse_bed_bath("3 bd / 2.5 ba") == (3, 2.5)
    assert sk.parse_vacate_date("7/1/27") == "2027-07-01"
    assert sk.parse_vacate_date("") == "Now"
    assert sk.parse_vacate_date("Now") == "Now"
    assert sk.parse_lease_term("great 2027-2028 academic year") == "2027-28 academic year"
    assert sk.parse_lease_term("nothing") is None


def test_no_rewrite_when_unchanged(tmp_path):
    out = tmp_path / "k.json"
    p = sk.build_payload(read(), "2026-01-01T00:00:00+00:00")
    assert p["open_market_date"] is None and p["renewal_deadline"] is None
    assert sk.write_if_changed(p, str(out)) is True
    p2 = dict(p, scraped_at="2026-01-02T00:00:00+00:00")
    assert sk.write_if_changed(p2, str(out)) is False
    assert json.loads(out.read_text())["scraped_at"] == "2026-01-01T00:00:00+00:00"


def test_empty_exits_nonzero(tmp_path, monkeypatch):
    out = tmp_path / "k.json"
    out.write_text("keep")
    monkeypatch.setattr(sk, "load_page", lambda d=None: "<html></html>")
    assert sk.main(["--output", str(out)]) == 1
    assert out.read_text() == "keep"
