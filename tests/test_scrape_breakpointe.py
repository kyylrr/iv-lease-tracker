import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrape_breakpointe as sb  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def details(*slugs):
    return {s: read(sb.DETAIL_FIXTURE.format(slug=s)) for s in slugs}


def by_category(payload):
    return {u["category"]: u for u in payload["units"]}


def test_plan_count_and_shape():
    p = sb.build_payload(read(sb.LIST_FIXTURE), {}, "2026-01-01T00:00:00+00:00")
    assert len(p["units"]) == 10
    assert p["company"] == "Breakpointe / Coronado"
    assert p["open_market_date"] is None and p["renewal_deadline"] is None
    for u in p["units"]:
        assert u["address"] == "6672 Abrego Rd, Isla Vista"
        assert u["detail_url"].startswith("https://breakpointeandcoronado.com/floorplans/")
        assert set(u) >= {"company", "category", "address", "price", "is_per_bed", "max_occupancy",
                          "occupancy_guessed", "beds", "baths", "status", "vacate_date", "deposit",
                          "annual_parking", "utilities_included", "lease_term", "description",
                          "sqft", "detail_url", "installment_price", "private_room_price"}


def test_4x3_detail_per_bed():
    p = sb.build_payload(read(sb.LIST_FIXTURE), details("breakpointe-4x3", "studio"))
    u = by_category(p)["Breakpointe 4x3 (4BR/3BA)"]
    assert u["price"] == 1150.0 and u["installment_price"] == 1156.74
    assert u["private_room_price"] == 2300.0
    assert u["is_per_bed"] is True
    assert u["max_occupancy"] == 8 and u["occupancy_guessed"] is True
    assert u["beds"] == 4 and u["baths"] == 3.0 and u["sqft"] == 1403
    assert u["vacate_date"] == "2027-09-17"
    assert u["lease_term"] == "2027-2028"
    assert u["status"] == "Available"
    assert u["detail_url"].endswith("/floorplans/breakpointe-4x3/")
    assert "Detail page unavailable" not in u["description"]


def test_studio_detail():
    p = sb.build_payload(read(sb.LIST_FIXTURE), details("studio"))
    u = by_category(p)["Studio (1BA)"]
    assert u["beds"] == 0 and u["baths"] == 1.0
    assert u["price"] == 1425.0 and u["private_room_price"] == 2700.0
    assert u["is_per_bed"] is True and u["max_occupancy"] == 2
    assert u["vacate_date"] == "2027-08-20"
    assert "3 units available" in u["description"]


def test_fallback_without_detail_page():
    p = sb.build_payload(read(sb.LIST_FIXTURE), {"studio": None})
    u = by_category(p)["Breakpointe 2x2 (2BR/2BA)"]
    assert u["price"] == 1225.0 and u["private_room_price"] == 2250.0
    assert u["is_per_bed"] is True and u["max_occupancy"] == 4
    assert u["lease_term"] == "2027-2028"
    assert "Detail page unavailable" in u["description"]


def test_fallback_bed_count_heuristic_without_private_price():
    html = read(sb.LIST_FIXTURE)
    m = re.search(r'(<script type="application/json" id="jd-fp-data-script-app">)(.*?)(</script>)', html, re.S)
    data = json.loads(m.group(2))
    for unit in data["units"]:
        unit["lease_terms"] = []
        unit["price_entity"]["term"] = "Annual-Shared"
    html = html[:m.start(2)] + json.dumps(data) + html[m.end(2):]
    cats = by_category(sb.build_payload(html, {}))
    big = cats["Breakpointe 4x3 (4BR/3BA)"]
    studio = cats["Studio (1BA)"]
    assert big["is_per_bed"] is True and big["private_room_price"] is None
    assert studio["is_per_bed"] is False
    assert "guessed from bedroom count" in studio["description"]


def test_garbage_detail_page_falls_back():
    p = sb.build_payload(read(sb.LIST_FIXTURE), {"studio": "<html>nope</html>"})
    u = by_category(p)["Studio (1BA)"]
    assert u["price"] == 1425.0 and "Detail page unavailable" in u["description"]


def test_fixture_dir_main(tmp_path, capsys):
    out = tmp_path / "b.json"
    assert sb.main(["--fixture-dir", FIX, "--output", str(out)]) == 0
    assert len(json.loads(out.read_text())["units"]) == 10
    assert "Saved 10 units" in capsys.readouterr().out


def test_no_rewrite_when_unchanged(tmp_path):
    out = tmp_path / "b.json"
    p = sb.build_payload(read(sb.LIST_FIXTURE), {}, "2026-01-01T00:00:00+00:00")
    assert sb.write_if_changed(p, str(out)) is True
    p2 = dict(p, scraped_at="2026-01-02T00:00:00+00:00")
    assert sb.write_if_changed(p2, str(out)) is False
    assert json.loads(out.read_text())["scraped_at"] == "2026-01-01T00:00:00+00:00"


def test_empty_exits_nonzero(tmp_path, monkeypatch):
    out = tmp_path / "b.json"
    out.write_text("keep")
    monkeypatch.setattr(sb, "load_pages", lambda d=None: ("<html></html>", {}))
    assert sb.main(["--output", str(out)]) == 1
    assert out.read_text() == "keep"
