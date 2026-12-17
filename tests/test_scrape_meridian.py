import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrape_meridian as sm  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def test_units():
    units = sm.parse_rent_list(read(sm.RENT_FIXTURE))
    assert len(units) == 2
    u = units[0]
    assert u["address"] == "6681 Berkshire Terrace #11, Goleta"
    assert u["price"] == 4800.0
    assert u["beds"] == 2 and u["baths"] == 1.0
    assert u["max_occupancy"] == 4 and u["occupancy_guessed"] is False
    assert u["utilities_included"] == ["Water", "Trash"]
    assert u["status"] == "Available"
    assert u["vacate_date"] == "2026-06-13"
    assert u["deposit"] == 4800.0 and u["annual_parking"] == 600.0
    assert u["lease_term"] == "1 Year"
    u2 = units[1]
    assert u2["baths"] == 1.5
    assert u2["max_occupancy"] == 4 and u2["occupancy_guessed"] is True
    assert u2["utilities_included"] == ["Water", "Trash", "Cable", "Internet"]


def test_dates():
    assert sm.parse_apply_page(read(sm.APPLY_FIXTURE)) == ("2027-01-06", "2027-01-04")


def test_apply_failure_gives_null_dates():
    p = sm.build_payload(read(sm.RENT_FIXTURE), None)
    assert p["open_market_date"] is None and p["renewal_deadline"] is None
    assert len(p["units"]) == 2


def test_no_rewrite_when_unchanged(tmp_path):
    out = tmp_path / "m.json"
    p = sm.build_payload(read(sm.RENT_FIXTURE), read(sm.APPLY_FIXTURE), "2026-01-01T00:00:00+00:00")
    assert sm.write_if_changed(p, str(out)) is True
    p2 = dict(p, scraped_at="2026-01-02T00:00:00+00:00")
    assert sm.write_if_changed(p2, str(out)) is False
    assert json.loads(out.read_text())["scraped_at"] == "2026-01-01T00:00:00+00:00"


def test_empty_exits_nonzero(tmp_path, monkeypatch):
    out = tmp_path / "m.json"
    out.write_text("keep")
    monkeypatch.setattr(sm, "load_pages", lambda d=None: ("<html></html>", None))
    assert sm.main(["--output", str(out)]) == 1
    assert out.read_text() == "keep"


def test_unclosed_tables_keep_each_listing_separate():
    # The live page never closes each listing's <table>, so listings nest.
    units = sm.parse_rent_list(read("meridian_iv_rent_list_unclosed.html"))
    assert [u["address"] for u in units] == ["6681 Berkshire Terrace #11, Goleta", "6643 Abrego Road #F6, Goleta"]
    assert units[0]["lease_term"] == "1 Year"
    assert units[0]["description"].startswith("MOVE IN SPECIAL")
    assert units[0]["max_occupancy"] == 4 and units[0]["occupancy_guessed"] is False
