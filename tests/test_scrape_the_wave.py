import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrape_the_wave as tw  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")
TODAY = date(2026, 12, 17)


def html():
    with open(os.path.join(FIX, tw.FIXTURE), encoding="utf-8") as f:
        return f.read()


def test_floorplans():
    units, rng = tw.parse_page(html(), TODAY)
    assert rng == [1195.0, 3595.0]
    assert [u["category"] for u in units] == ["1 bed + 1 bath Downstairs", "1 bed + 1 bath Upstaris"]
    u = units[0]
    assert u["price"] == 1195.0 and u["is_per_bed"] is True
    assert u["beds"] == 1 and u["baths"] == 1.0 and u["sqft"] == 560
    assert u["status"] == "Available" and u["vacate_date"] == "2026-12-17"
    assert u["max_occupancy"] == 2 and u["occupancy_guessed"] is True


def test_availability_text():
    assert tw.parse_availability("Available Jan 15", TODAY) == ("Available", "2027-01-15")
    assert tw.parse_availability("Available Dec 20, 2026", TODAY) == ("Available", "2026-12-20")
    assert tw.parse_availability("Not Available", TODAY) == ("Not Available", None)


def test_blocked_leaves_file(tmp_path, monkeypatch):
    out = tmp_path / "w.json"
    out.write_text("keep")

    def blocked():
        raise tw.Blocked("HTTP 403")
    monkeypatch.setattr(tw, "fetch", blocked)
    assert tw.main(["--output", str(out)]) == 1
    assert out.read_text() == "keep"


def test_no_rewrite_when_only_today_changes(tmp_path):
    out = tmp_path / "w.json"
    p = tw.build_payload(html(), scraped_at="2026-12-17T00:00:00+00:00", today=TODAY)
    assert tw.write_if_changed(p, str(out)) is True
    p2 = tw.build_payload(html(), fetched_via="browser", scraped_at="2026-12-18T00:00:00+00:00",
                          today=date(2026, 12, 18))
    assert tw.write_if_changed(p2, str(out)) is False
    assert json.loads(out.read_text())["scraped_at"].startswith("2026-12-17")
