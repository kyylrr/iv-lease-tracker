import json
import os
import sys
from datetime import datetime

import pytest
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrape_wolfe as sw  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")
SAMPLE_TXT = os.path.join(FIX, "wolfe_portfolio_sample.txt")
SAMPLE_PDF = os.path.join(FIX, "wolfe_portfolio_sample.pdf")


def sample_text():
    with open(SAMPLE_TXT, encoding="utf-8") as f:
        return f.read()


def by_address(units):
    return {u["address"]: u for u in units}


def test_sample_count_and_dedupe():
    units, tbd = sw.parse_text(sample_text())
    # page 1: 776 Camino Del Sur (20) + 984-986 (2) + 1000 El Embarcadero (8) = 30; page 2 = 32
    assert len(units) == 62 and tbd == 0
    assert len({u["address"] for u in units}) == 62
    # the lagging duplicate text layer on page 1 must not leak rows into the next property
    assert "984-986 Camino Del Sur #U" not in by_address(units)
    assert "1000 El Embarcadero #986" not in by_address(units)


def test_exact_fields():
    units = by_address(sw.parse_text(sample_text())[0])
    u = units["776 Camino Del Sur #A"]
    assert u["company"] == "Wolfe & Associates"
    assert u["category"] == "2BR/1BA"
    assert u["price"] == 4400.0 and u["is_per_bed"] is False
    assert u["max_occupancy"] == 5 and u["occupancy_guessed"] is False
    assert u["beds"] == 2 and u["baths"] == 1.0
    assert u["status"] == "Listed" and u["utilities_included"] == []
    assert u["parking_monthly"] == 71.0 and u["parking_text"] == "$71"
    assert u["vacate_date"] is None and u["deposit"] is None and u["lease_term"] is None
    studio = units["776 Camino Del Sur #F"]
    assert studio["beds"] == 0 and studio["baths"] == 1.0 and studio["price"] == 2250.0
    passes = units["984-986 Camino Del Sur #984"]
    assert passes["price"] == 6000.0 and passes["max_occupancy"] == 6
    assert passes["parking_monthly"] is None and passes["parking_text"] == "2 passes"
    assert units["6511 Del Playa #1"]["baths"] == 2.5
    assert units["6511 Del Playa #1"]["parking_monthly"] == 300.0


def test_tbd_stray_totals_and_parking_variants():
    text = "\n".join([
        "Unit Size Occupancy Rent Parking/ Month",
        "6575 SEGOVIA",
        "1 1BR/1BA 3 TBD $91",
        "2 1BR/1BA 3 $2,500 No Parking",
        "3 1BR/1BA 3 $2,500 N/A",
        "$8,370",
        "HSE 4BR/2BA + Cottage 10 $11,200 10 passes",
        "6606 - 6608 DEL PLAYA",
        "6606 3BR/2BA 7 $7,000 No",
        "Wolfe & Associates, Property Services Page 4",
    ])
    units, tbd = sw.parse_text(text)
    assert tbd == 1
    a = by_address(units)
    assert set(a) == {"6575 Segovia #2", "6575 Segovia #3", "6575 Segovia #HSE",
                      "6606-6608 Del Playa #6606"}
    assert a["6575 Segovia #2"]["parking_monthly"] is None
    assert a["6575 Segovia #2"]["parking_text"] == "No Parking"
    assert a["6575 Segovia #HSE"]["max_occupancy"] == 10
    assert a["6575 Segovia #HSE"]["price"] == 11200.0


def test_pdf_path_if_present():
    if not os.path.exists(SAMPLE_PDF):
        pytest.skip("no sample pdf committed")
    units, _ = sw.parse_pdf(open(SAMPLE_PDF, "rb").read())
    assert len(units) == 62


def test_season_candidates():
    assert sw.candidate_seasons(datetime(2026, 12, 16)) == ["2027-28", "2026-27"]
    assert sw.candidate_seasons(datetime(2027, 9, 1)) == ["2028-29", "2027-28"]
    assert sw.candidate_seasons(datetime(2099, 1, 1)) == ["2100-01", "2099-00"]
    assert sw.season_url("2027-28") == (
        "https://irp.cdn-website.com/c2f20b23/files/uploaded/2027-28+Portfolio+List.pdf")


def test_discovery_prefers_next_season():
    calls = []

    def fetcher(url):
        calls.append(url)
        return b"%PDF-next"

    season, url, data = sw.discover_pdf(datetime(2026, 12, 16), fetcher)
    assert season == "2027-28" and url.endswith("2027-28+Portfolio+List.pdf")
    assert data == b"%PDF-next" and len(calls) == 1


def test_discovery_falls_back_and_gives_up():
    def only_current(url):
        return b"%PDF-cur" if "2026-27" in url else None

    season, url, data = sw.discover_pdf(datetime(2026, 12, 16), only_current)
    assert season == "2026-27" and data == b"%PDF-cur"

    assert sw.discover_pdf(datetime(2026, 12, 16), lambda u: None) == (None, None, None)

    def boom(url):
        raise requests.ConnectionError("down")

    assert sw.discover_pdf(datetime(2026, 12, 16), boom) == (None, None, None)


def test_fetch_pdf_checks_status_and_type(monkeypatch):
    class R:
        def __init__(self, status, ctype, content):
            self.status_code, self.headers, self.content = status, {"Content-Type": ctype}, content

    responses = iter([R(404, "application/pdf", b"%PDF"), R(200, "text/html", b"<html>"),
                      R(200, "text/html", b"%PDF-1.7"), R(200, "application/pdf", b"xx")])
    monkeypatch.setattr(sw.requests, "get", lambda *a, **k: next(responses))
    assert sw.fetch_pdf("u") is None
    assert sw.fetch_pdf("u") is None
    assert sw.fetch_pdf("u") == b"%PDF-1.7"
    assert sw.fetch_pdf("u") == b"xx"


def test_no_rewrite_when_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(sw, "extract_text", lambda data: sample_text())
    out = tmp_path / "w.json"
    p = sw.build_payload(b"x", "2027-28", "http://x", "2026-01-01T00:00:00+00:00")
    assert p["season"] == "2027-28" and p["open_market_date"] is None
    assert sw.write_if_changed(p, str(out)) is True
    p2 = dict(p, scraped_at="2026-01-02T00:00:00+00:00")
    assert sw.write_if_changed(p2, str(out)) is False
    assert json.loads(out.read_text())["scraped_at"] == "2026-01-01T00:00:00+00:00"


def test_empty_exits_nonzero(tmp_path, monkeypatch):
    out = tmp_path / "w.json"
    out.write_text("keep")
    monkeypatch.setattr(sw, "load_pdf", lambda d=None: ("2027-28", "u", b"x"))
    monkeypatch.setattr(sw, "extract_text", lambda data: "nothing here")
    assert sw.main(["--output", str(out)]) == 1
    assert out.read_text() == "keep"
    monkeypatch.setattr(sw, "load_pdf", lambda d=None: (None, None, None))
    assert sw.main(["--output", str(out)]) == 1
    assert out.read_text() == "keep"
