import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from history import add_history_arg, history_path, write_history

COMPANY = "Koto Group"
LISTINGS_URL = "https://kotogroup.appfolio.com/listings/listings"
OUTPUT_FILE = "koto_units.json"
LISTINGS_FIXTURE = "koto_appfolio_listings.html"
ZIP_CODE = "93117"  # Isla Vista

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
}

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_NUM = r"(\d+|" + "|".join(NUMBER_WORDS) + r")"
_PEOPLE = r"(?:people|persons?|residents?|occupants?|tenants?)"
OCCUPANCY_PATTERNS = [
    r"max(?:imum)?\.?\s+occupancy\s*(?:is|of|:)?\s*" + _NUM + r"\b",
    r"(?:up to|maximum of|max of|accommodates? (?:a maximum of|up to)?)\s*" + _NUM + r"\s+" + _PEOPLE,
    r"accommodat\w*\s+" + _NUM + r"\s+" + _PEOPLE,
    r"\bfor\s+" + _NUM + r"\s+" + _PEOPLE,
]
LEASE_HINT_RE = re.compile(
    r"(\d{4})\s*-\s*(\d{2,4})\s+(academic year|school year|term|lease)", re.I)


def fetch(url):
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    return response.text


def parse_money(text):
    match = re.search(r"\$?\s*([\d,]+(?:\.\d+)?)", text or "")
    return float(match.group(1).replace(",", "")) if match else None


def parse_vacate_date(text):
    """'7/1/27' -> '2027-07-01'; 'Now' / blank -> 'Now'; unparseable -> None."""
    text = (text or "").strip()
    if not text or text.lower() in ("now", "available now", "immediately"):
        return "Now"
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", text)
    if match:
        year = int(match.group(3))
        if year < 100:
            year += 2000
        try:
            return datetime(year, int(match.group(1)), int(match.group(2))).date().isoformat()
        except ValueError:
            return None
    return None


def parse_bed_bath(text):
    """'1 bd / 1.5 ba' -> (1, 1.5); 'Studio / 1 ba' -> (0, 1.0)."""
    text = text or ""
    if re.search(r"studio", text, re.I):
        beds = 0
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*bd", text, re.I)
        beds = int(float(m.group(1))) if m else None
    m = re.search(r"(\d+(?:\.\d+)?)\s*ba", text, re.I)
    return beds, (float(m.group(1)) if m else None)


def parse_max_occupancy(text):
    for pattern in OCCUPANCY_PATTERNS:
        match = re.search(pattern, text or "", re.I)
        if match:
            raw = match.group(1).lower()
            return int(raw) if raw.isdigit() else NUMBER_WORDS[raw]
    return None


def parse_lease_term(text):
    match = LEASE_HINT_RE.search(text or "")
    if not match:
        return None
    return f"{match.group(1)}-{match.group(2)[-2:]} {match.group(3).lower()}"


def parse_utilities(text):
    parts = [p.strip() for p in re.split(r"[,/]", text or "") if p.strip()]
    return [p[0].upper() + p[1:] for p in parts]


def _text(node):
    return node.get_text(" ", strip=True) if node else ""


def _detail_value(item, label):
    for box in item.select(".detail-box__item"):
        if _text(box.select_one(".detail-box__label")).lower() == label.lower():
            return _text(box.select_one(".detail-box__value"))
    return ""


def _bold_field(item, label):
    for span in item.select("span"):
        if _text(span).rstrip(":").lower() == label.lower():
            sibling = span.next_sibling
            return str(sibling).strip() if sibling else ""
    return ""


def parse_listing(item, base_url=LISTINGS_URL):
    address = _text(item.select_one(".js-listing-address"))
    if not re.search(r"\bGoleta,\s*CA\s+" + ZIP_CODE + r"\b", address):
        return None

    price = parse_money(_detail_value(item, "RENT"))
    if price is None:
        return None

    title = _text(item.select_one(".js-listing-title"))
    short_desc = _text(item.select_one(".js-listing-description"))
    description = " - ".join(p for p in (title, short_desc) if p)

    beds, baths = parse_bed_bath(_detail_value(item, "Bed / Bath"))
    max_occ = parse_max_occupancy(f"{title} {short_desc}")
    guessed = max_occ is None
    if guessed and beds is not None:
        max_occ = 2 * (beds if beds else 1)  # studio counts as 1 bedroom

    link = item.select_one(".js-link-to-detail") or item.select_one(".js-listing-title a")
    sqft = parse_money(_detail_value(item, "Square Feet"))

    return {
        "company": COMPANY,
        "category": f"{beds}BR/{baths:g}BA" if beds is not None and baths is not None else None,
        "address": address,
        "price": price,
        "is_per_bed": False,
        "max_occupancy": max_occ,
        "occupancy_guessed": guessed,
        "beds": beds,
        "baths": baths,
        "status": "Available",
        "vacate_date": parse_vacate_date(_detail_value(item, "Available")),
        "deposit": None,
        "annual_parking": None,
        "utilities_included": parse_utilities(_bold_field(item, "Utilities Included")),
        "lease_term": parse_lease_term(f"{title} {short_desc}"),
        "description": description,
        "sqft": int(sqft) if sqft else None,
        "detail_url": urljoin(base_url, link["href"]) if link and link.get("href") else None,
    }


def parse_listings(html):
    """Return (units, total_listings_seen)."""
    soup = BeautifulSoup(html, "html.parser")
    items = soup.select("div.listing-item")
    units = []
    for item in items:
        unit = parse_listing(item)
        if unit:
            units.append(unit)
    return units, len(items)


def build_payload(html, scraped_at=None):
    return {
        "company": COMPANY,
        "source_url": LISTINGS_URL,
        "scraped_at": scraped_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "open_market_date": None,
        "renewal_deadline": None,
        "units": parse_listings(html)[0],
    }


def _without_timestamp(payload):
    return {k: v for k, v in payload.items() if k != "scraped_at"}


def write_if_changed(payload, path=OUTPUT_FILE):
    """Write payload unless it matches the existing file ignoring scraped_at."""
    try:
        with open(path, encoding="utf-8") as f:
            existing = json.load(f)
        if _without_timestamp(existing) == _without_timestamp(payload):
            return False
    except (OSError, ValueError, AttributeError):
        pass
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return True


def load_page(fixture_dir=None):
    if fixture_dir:
        with open(os.path.join(fixture_dir, LISTINGS_FIXTURE), encoding="utf-8") as f:
            return f.read()
    return fetch(LISTINGS_URL)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scrape Koto Group Isla Vista rentals")
    parser.add_argument("--fixture-dir", help="read saved HTML from this directory instead of the network")
    parser.add_argument("--output", default=OUTPUT_FILE)
    add_history_arg(parser)
    args = parser.parse_args(argv)

    html = load_page(args.fixture_dir)
    payload = build_payload(html)

    if not payload["units"]:
        print("Error: no Isla Vista units parsed from Koto listings; leaving existing file untouched",
              file=sys.stderr)
        return 1

    changed = write_if_changed(payload, args.output)
    note = "" if changed else " (no changes, file untouched)"
    print(f"Success! Saved {len(payload['units'])} units to {args.output}{note}")
    write_history(payload["units"], history_path(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
