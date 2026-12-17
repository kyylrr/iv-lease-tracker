"""Scrape The Wave (6679 Abrego Rd) floor plans from Apartments.com.

The Wave's own RentCafe site (the-wave-0.rentcafewebsite.com) is dead, and RentCafe
returned 403 to GitHub runners. Apartments.com server-renders the floor plan cards, but it
sits behind Akamai Bot Manager, so a plain request from a datacenter IP is often refused.

When the request is blocked this script exits 1 and leaves the_wave_units.json untouched,
so the last good snapshot (possibly one captured by hand in a real browser) stays live and
the page shows its age. Refresh it by hand with:

    python scrape_the_wave.py --html saved_page.html --fetched-via browser
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup

from history import add_history_arg, history_path, write_history

COMPANY = "The Wave"
ADDRESS = "6679 Abrego Rd"
URL = "https://www.apartments.com/the-wave-goleta-ca/7ggy47x/"
OUTPUT_FILE = "the_wave_units.json"
FIXTURE = "the_wave_apartments_com.html"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


class Blocked(Exception):
    pass


def fetch(url=URL):
    r = requests.get(url, headers=HEADERS, timeout=20)
    if r.status_code in (403, 429) or "ldp-floorplan" not in r.text:
        raise Blocked(f"Apartments.com returned HTTP {r.status_code} without floor plans "
                      "(likely Akamai bot protection)")
    r.raise_for_status()
    return r.text


def _text(node):
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip() if node else ""


def parse_money(text):
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", text or "")
    return float(m.group(1).replace(",", "")) if m else None


def parse_number(pattern, text):
    m = re.search(pattern, text or "", re.I)
    return float(m.group(1).replace(",", "")) if m else None


def parse_availability(text, today):
    """'Available Now' -> (Available, today); 'Available Jan 15' -> (Available, date); else (status, None)."""
    t = (text or "").strip()
    if re.search(r"available\s+now", t, re.I):
        return "Available", today.isoformat()
    m = re.search(r"available\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?", t, re.I)
    if m and m.group(1).lower() in MONTHS:
        month, day = MONTHS[m.group(1).lower()], int(m.group(2))
        year = int(m.group(3)) if m.group(3) else (today.year if month >= today.month else today.year + 1)
        try:
            return "Available", datetime(year, month, day).date().isoformat()
        except ValueError:
            return "Available", None
    if re.search(r"not available|unavailable|waitlist|call", t, re.I):
        return "Not Available", None
    return (t or "Unknown"), None


def parse_page(html, today=None):
    today = today or datetime.now(timezone.utc).date()
    soup = BeautifulSoup(html, "html.parser")
    seg = soup.select_one('.ldp-floorplan-segment[data-segment="all"]') or soup
    units, seen = [], set()
    for card in seg.select("article.ldp-floorplan"):
        key = card.get("data-rental-key")
        if key in seen:
            continue
        seen.add(key)
        name = _text(card.select_one(".ldp-floorplan-name"))
        rent_text = _text(card.select_one(".ldp-floorplan-rent"))
        details = _text(card.select_one(".ldp-floorplan-details"))
        price = parse_money(rent_text)
        if not name or price is None:
            continue
        studio = re.search(r"\bstudio\b", details + " " + name, re.I)
        beds = 0 if studio else parse_number(r"(\d+)\s*bed", details)
        beds = int(beds) if beds is not None else None
        baths = parse_number(r"([\d.]+)\s*bath", details)
        sqft = parse_number(r"([\d,]+)\s*sq\s*ft", details)
        per_person = bool(re.search(r"/\s*(person|bed)", rent_text, re.I))
        status, vacate = parse_availability(_text(card.select_one(".ldp-floorplan-status")), today)
        units.append({
            "company": COMPANY,
            "category": name,
            "address": ADDRESS,
            "price": price,
            "is_per_bed": per_person,
            "max_occupancy": 2 * (beds or 1),
            "occupancy_guessed": True,
            "beds": beds,
            "baths": baths,
            "status": status,
            "vacate_date": vacate,
            "deposit": None,
            "annual_parking": None,
            "utilities_included": [],
            "lease_term": None,
            "description": rent_text,
            "sqft": int(sqft) if sqft else None,
            "detail_url": URL,
        })
    rng = None
    for cell in soup.select(".ldp-price-bar-cell"):
        if "rent" in _text(cell.select_one(".ldp-price-bar-label")).lower():
            nums = [float(n.replace(",", "")) for n in
                    re.findall(r"\$\s*([\d,]+)", _text(cell.select_one(".ldp-price-bar-value")))]
            rng = [min(nums), max(nums)] if nums else None
    return units, rng


def build_payload(html, fetched_via="requests", scraped_at=None, today=None):
    units, rng = parse_page(html, today)
    return {
        "company": COMPANY,
        "source_url": URL,
        "scraped_at": scraped_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fetched_via": fetched_via,
        "open_market_date": None,
        "renewal_deadline": None,
        "listed_rent_range": rng,
        "units": units,
    }


def _without_volatile(payload):
    # vacate_date for "Available Now" is the scrape day, so ignore it too.
    p = {k: v for k, v in payload.items() if k not in ("scraped_at", "fetched_via")}
    p["units"] = [{k: v for k, v in u.items() if k != "vacate_date"} for u in p.get("units") or []]
    return p


def write_if_changed(payload, path=OUTPUT_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            if _without_volatile(json.load(f)) == _without_volatile(payload):
                return False
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scrape The Wave floor plans from Apartments.com")
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--fixture-dir", help="read the saved test page from this directory")
    src.add_argument("--html", help="read a page you saved from a real browser")
    parser.add_argument("--fetched-via", default=None, help="label stored in the JSON (default: requests/fixture/file)")
    parser.add_argument("--output", default=OUTPUT_FILE)
    add_history_arg(parser)
    args = parser.parse_args(argv)

    try:
        if args.fixture_dir:
            with open(os.path.join(args.fixture_dir, FIXTURE), encoding="utf-8") as f:
                html, via = f.read(), "fixture"
        elif args.html:
            with open(args.html, encoding="utf-8") as f:
                html, via = f.read(), "file"
        else:
            html, via = fetch(), "requests"
    except Blocked as e:
        print(f"Blocked: {e}; leaving {args.output} untouched", file=sys.stderr)
        return 1

    payload = build_payload(html, args.fetched_via or via)
    if not payload["units"]:
        print("Error: no floor plans parsed from Apartments.com; leaving existing file untouched",
              file=sys.stderr)
        return 1

    changed = write_if_changed(payload, args.output)
    note = "" if changed else " (no changes, file untouched)"
    print(f"Success! Saved {len(payload['units'])} floor plans to {args.output}{note}")
    write_history(payload["units"], history_path(args) if not args.html else (args.history or "price_history.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
