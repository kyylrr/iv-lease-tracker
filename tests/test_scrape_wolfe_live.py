import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrape_wolfe_live as wl  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def pages():
    return [json.loads(read(wl.FEED_FIXTURE))]


def test_filters_to_isla_vista_rentals():
    addrs = [u["address"] for u in wl.parse_feed_pages(pages())]
    assert addrs == ["6520 Sueno #3", "6657 El Colegio #48", "6667 Picasso #2", "6670 Trigo #1", "6674 Trigo #2"]


def test_unit_fields():
    u = next(u for u in wl.parse_feed_pages(pages()) if u["address"] == "6670 Trigo #1")
    assert u["category"] == "2BR/2BA" and u["price"] == 4700.0 and u["is_per_bed"] is False
    assert u["vacate_date"] == "2027-06-23" and u["deposit"] == 4700.0
    assert u["utilities_included"] == ["Water", "Trash"]
    assert u["max_occupancy"] == 4 and u["occupancy_guessed"] is True
    assert u["detail_url"].endswith("/listings/detail/2701ba58-e710-48d5-a021-c736cda366be")
    assert "rental_applications" in u["apply_url"]


def test_studio_category():
    u = next(u for u in wl.parse_feed_pages(pages()) if u["address"] == "6520 Sueno #3")
    assert u["category"] == "Studio/1BA" and u["max_occupancy"] == 2


def test_occupancy_joined_from_rates_pdf():
    occ = {wl.match_key("6670 Trigo #1"): 5}
    u = next(u for u in wl.parse_feed_pages(pages(), occ) if u["address"] == "6670 Trigo #1")
    assert u["max_occupancy"] == 5 and u["occupancy_guessed"] is False


def test_match_key_ignores_suffix_and_padding():
    assert wl.match_key("6667 Picasso Road #02") == wl.match_key("6667 Picasso #2")


def test_home_banner():
    assert wl.parse_home(read(wl.HOME_FIXTURE), today=date(2026, 12, 17)) == (True, "2027-01-11")
    assert wl.parse_home("<p>Approvals begin March 3, 2028</p>", today=date(2026, 12, 17)) == (False, "2028-03-03")
    assert wl.parse_home("<p>Nothing here</p>") == (False, None)


def test_main_fixture_and_no_rewrite(tmp_path):
    out = tmp_path / "w.json"
    hist = tmp_path / "h.json"
    args = ["--fixture-dir", FIX, "--output", str(out), "--pdf-units", str(tmp_path / "none.json"),
            "--history", str(hist)]
    assert wl.main(args) == 0
    d = json.loads(out.read_text())
    assert d["applications_open"] is True and len(d["units"]) == 5
    assert "6670 Trigo #1 | 2BR/2BA" in json.loads(hist.read_text())["units"]
    p2 = dict(d, scraped_at="2030-01-01T00:00:00+00:00")
    assert wl.write_if_changed(p2, str(out)) is False


def test_empty_feed_exits_nonzero(tmp_path, monkeypatch):
    out = tmp_path / "w.json"
    out.write_text("keep")
    monkeypatch.setattr(wl, "load_pages", lambda d=None: ([{"values": []}], None))
    assert wl.main(["--output", str(out)]) == 1
    assert out.read_text() == "keep"
