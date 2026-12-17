"""Scrape Wolfe & Associates' live Isla Vista availability from ivrentlist.com.

rlwa.com's Isla Vista page is empty; Wolfe's student listings live on www.ivrentlist.com,
a Duda site whose listings widget reads an unauthenticated JSON collection that mirrors
AppFolio. Leased units drop out of the feed, so presence in the feed means available.
The home page also states when applications open and when lease approvals begin.

Writes wolfe_live_units.json in the shared units schema. Max occupancy is joined from
wolfe_units.json (the yearly rates PDF) when the address matches, otherwise guessed.
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timezone

import requests
from bs4 import BeautifulSoup

from history import add_history_arg, history_path, write_history

COMPANY = "Wolfe & Associates"
SITE = "https://www.ivrentlist.com"
HOME_URL = SITE + "/"
LISTINGS_PAGE_URL = SITE + "/listings"
FEED_URL = (SITE + "/rts/collections/public/c2f20b23/runtime/collection/appfolio-listings/"
            "query-data?language=ENGLISH&query=%28%29&pageSize=100&pageNumber={page}")
DETAIL_URL = "https://wolfeandassociates.appfolio.com/listings/detail/{uid}"
OUTPUT_FILE = "wolfe_live_units.json"
PDF_UNITS_FILE = "wolfe_units.json"
FEED_FIXTURE = "wolfe_live_feed_page0.json"
HOME_FIXTURE = "wolfe_live_home.html"
MAX_PAGES = 10
IV_ZIP = "93117"

# Streets inside Isla Vista. 93117 also covers the rest of Goleta (e.g. Ellwood), so filter by street.
IV_STREETS = re.compile(
    r"\b(del playa|el nido|sabado tarde|trigo|el embarcadero|embarcadero del (?:mar|norte)|pasado|sueno|"
    r"madrid|cordoba|picasso|abrego|segovia|el greco|el colegio|cervantes|camino del sur|fortuna|seville|"
    r"pardall|camino pescadero|camino corto|camino lindo|camino majorca|estero|fortuna)\b", re.I)
STREET_SUFFIX = re.compile(r"\s+(road|rd|drive|dr|lane|ln|street|st|avenue|ave)\.?(?=\s|$|,)", re.I)
MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/html;q=0.9",
}


def fetch(url):
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r


def clean_ws(text):
    return re.sub(r"\s+", " ", str(text or "")).replace(" ,", ",").strip()


def format_address(addr1, addr2):
    """'6667 Picasso Road', '#02' -> '6667 Picasso #2' (the rates PDF's style)."""
    street = STREET_SUFFIX.sub("", clean_ws(addr1))
    unit = clean_ws(addr2)
    m = re.fullmatch(r"#?\s*0*(\w+)", unit)
    if m:
        unit = "#" + m.group(1)
    return f"{street} {unit}".strip()


def match_key(address):
    """Loose key for joining live units to rates-PDF units."""
    a = STREET_SUFFIX.sub("", address.lower())
    a = re.sub(r"#\s*0*", "#", a)
    return re.sub(r"[^a-z0-9#]", "", a)


def category(beds, baths):
    b = f"{baths:g}BA" if baths is not None else "?BA"
    return f"Studio/{b}" if beds == 0 else f"{beds}BR/{b}"


def is_iv_listing(d):
    return (str(d.get("address_postal_code") or "").startswith(IV_ZIP)
            and IV_STREETS.search(d.get("full_address") or "")
            and d.get("property_type") not in ("Commercial", "Mixed-Use")
            and (d.get("market_rent") or 0) > 0
            and d.get("bedrooms") is not None
            and "application unit" not in (d.get("full_address") or "").lower())


def parse_utilities(text):
    return [p.strip().title() for p in re.split(r",|/|\band\b", text or "") if p.strip()]


def build_unit(d, pdf_occupancy=None):
    beds = d.get("bedrooms")
    baths = float(d["bathrooms"]) if d.get("bathrooms") is not None else None
    address = format_address(d.get("address_address1") or "", d.get("address_address2") or "")
    occ = (pdf_occupancy or {}).get(match_key(address))
    guessed = occ is None
    if guessed:
        occ = 2 * (beds or 1)
    rent = float(d["market_rent"])
    uid = d.get("listable_uid")
    return {
        "company": COMPANY,
        "category": category(beds, baths),
        "address": address,
        "price": rent,
        "is_per_bed": bool(d.get("by_the_bed")),
        "max_occupancy": occ,
        "occupancy_guessed": guessed,
        "beds": beds,
        "baths": baths,
        "status": "Available",
        "vacate_date": d.get("available_date") or None,
        "deposit": float(d["deposit"]) if d.get("deposit") else None,
        "annual_parking": None,
        "utilities_included": parse_utilities(d.get("utilities")),
        "lease_term": d.get("advertised_lease_term") or None,
        "description": clean_ws(d.get("marketing_title")),
        "sqft": d.get("square_feet") or None,
        "detail_url": DETAIL_URL.format(uid=uid) if uid else LISTINGS_PAGE_URL,
        "apply_url": d.get("rental_application_url") or None,
        "updated_at": d.get("updated_at") or None,
    }


def parse_feed_pages(pages, pdf_occupancy=None):
    units = []
    for page in pages:
        for v in page.get("values") or []:
            d = v.get("data") or {}
            if is_iv_listing(d):
                units.append(build_unit(d, pdf_occupancy))
    units.sort(key=lambda u: (u["address"], u["category"]))
    return units


def _next_date(month, day, today):
    """Month/day with no year -> the next such date on or after today (or within 60 days past)."""
    for year in (today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            return None
        if (d - today).days >= -60:
            return d
    return None


def parse_home(html, today=None):
    """Return (applications_open, approvals_begin ISO date or None)."""
    today = today or datetime.now(timezone.utc).date()
    text = clean_ws(BeautifulSoup(html, "html.parser").get_text(" "))
    apps_open = bool(re.search(r"applications\s+are\s+(?:now\s+)?open", text, re.I))
    approvals = None
    m = re.search(r"approvals\s+(?:begin|start)\s+(?:on\s+)?([A-Za-z]+)\.?\s+(\d{1,2})(?:,\s*(\d{4}))?", text, re.I)
    if m and m.group(1).lower() in MONTHS:
        month, day = MONTHS[m.group(1).lower()], int(m.group(2))
        d = date(int(m.group(3)), month, day) if m.group(3) else _next_date(month, day, today)
        approvals = d.isoformat() if d else None
    return apps_open, approvals


def load_pdf_occupancy(path=PDF_UNITS_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            units = json.load(f).get("units") or []
    except (OSError, ValueError, AttributeError):
        return {}
    return {match_key(u["address"]): u["max_occupancy"] for u in units
            if u.get("address") and u.get("max_occupancy") and not u.get("occupancy_guessed")}


def build_payload(pages, home_html=None, pdf_occupancy=None, scraped_at=None, today=None):
    apps_open, approvals = (None, None)
    if home_html:
        try:
            apps_open, approvals = parse_home(home_html, today)
        except Exception as e:  # the units still matter if the banner changes shape
            print(f"Warning: could not parse ivrentlist.com home page: {e}", file=sys.stderr)
    return {
        "company": COMPANY,
        "source_url": LISTINGS_PAGE_URL,
        "scraped_at": scraped_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "open_market_date": None,
        "renewal_deadline": None,
        "applications_open": apps_open,
        "approvals_begin": approvals,
        "units": parse_feed_pages(pages, pdf_occupancy),
    }


def _without_timestamp(payload):
    return {k: v for k, v in payload.items() if k != "scraped_at"}


def write_if_changed(payload, path=OUTPUT_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            if _without_timestamp(json.load(f)) == _without_timestamp(payload):
                return False
    except (OSError, ValueError, AttributeError):
        pass
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")
    return True


def load_pages(fixture_dir=None):
    """Return (feed pages, home html or None)."""
    if fixture_dir:
        with open(os.path.join(fixture_dir, FEED_FIXTURE), encoding="utf-8") as f:
            pages = [json.load(f)]
        with open(os.path.join(fixture_dir, HOME_FIXTURE), encoding="utf-8") as f:
            return pages, f.read()
    first = fetch(FEED_URL.format(page=0)).json()
    pages = [first]
    total = min(int((first.get("page") or {}).get("totalPages") or 1), MAX_PAGES)
    for n in range(1, total):
        pages.append(fetch(FEED_URL.format(page=n)).json())
    try:
        home = fetch(HOME_URL).text
    except Exception as e:
        print(f"Warning: could not fetch ivrentlist.com home page: {e}", file=sys.stderr)
        home = None
    return pages, home


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scrape Wolfe's live IV listings from ivrentlist.com")
    parser.add_argument("--fixture-dir", help="read saved responses from this directory instead of the network")
    parser.add_argument("--output", default=OUTPUT_FILE)
    parser.add_argument("--pdf-units", default=PDF_UNITS_FILE, help="rates-PDF units used for max occupancy")
    add_history_arg(parser)
    args = parser.parse_args(argv)

    pages, home = load_pages(args.fixture_dir)
    payload = build_payload(pages, home, load_pdf_occupancy(args.pdf_units))
    if not payload["units"]:
        print("Error: no Isla Vista units in the ivrentlist.com feed; leaving existing file untouched",
              file=sys.stderr)
        return 1

    changed = write_if_changed(payload, args.output)
    note = "" if changed else " (no changes, file untouched)"
    print(f"Success! Saved {len(payload['units'])} units to {args.output}{note}")
    write_history(payload["units"], history_path(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
