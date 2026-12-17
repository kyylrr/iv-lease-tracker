import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup

from history import add_history_arg, history_path, write_history

COMPANY = "Meridian Group"
RENT_URL = "https://meridiangrouprem.com/iv-rent-list/"
APPLY_URL = "https://meridiangrouprem.com/isla-vista-how-to-apply/"
OUTPUT_FILE = "meridian_units.json"
RENT_FIXTURE = "meridian_iv_rent_list.html"
APPLY_FIXTURE = "meridian_how_to_apply.html"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
}

STATUS_LABELS = {
    "*A*": "Approved application",
    "(A)": "Application being processed",
    "1STR": "Approved, still accepting applications",
    "R": "Ready",
    "S": "Can show",
}
UTILITY_LABELS = {"W": "Water", "T": "Trash"}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], 1)}
DATE_RE = (r"(?:(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
           r",?\s+)?([a-z]+)\s+(\d{1,2}),?\s+(\d{4})")


def fetch(url):
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    return response.text


def parse_money(text):
    match = re.search(r"\$?\s*([\d,]+(?:\.\d+)?)", text or "")
    return float(match.group(1).replace(",", "")) if match else None


def parse_vacate_date(text):
    text = (text or "").strip()
    if text.lower() == "now":
        return "Now"
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if match:
        try:
            return datetime(int(match.group(3)), int(match.group(1)),
                            int(match.group(2))).date().isoformat()
        except ValueError:
            return None
    return None


def parse_size(size):
    """Return (beds, baths). Studio -> (0, 1.0)."""
    if re.search(r"studio", size, re.I):
        return 0, 1.0
    beds = re.search(r"(\d+(?:\.\d+)?)\s*BR", size, re.I)
    baths = re.search(r"(\d+(?:\.\d+)?)\s*BA", size, re.I)
    return (int(float(beds.group(1))) if beds else None,
            float(baths.group(1)) if baths else None)


def parse_status(text):
    text = (text or "").strip()
    if not text or text.lower() == "not set":
        return "Available"
    return STATUS_LABELS.get(text.upper(), text)


def parse_utilities(text):
    text = (text or "").strip()
    if not text or text.lower() == "not set":
        return []
    parts = [p.strip() for p in text.split("/") if p.strip()]
    return [UTILITY_LABELS.get(p.upper(), p) for p in parts]


def parse_max_occupancy(description):
    match = re.search(r"max(?:imum)?\.?\s+occupancy\s*(?:is|of|:)?\s*(\d+)",
                      description or "", re.I)
    return int(match.group(1)) if match else None


def parse_listing(table):
    # The live page never closes each listing's <table>, so later listings nest
    # inside earlier ones. Only read rows whose nearest table is this one.
    rows = [r for r in table.find_all("tr") if r.find_parent("table") is table]
    if not rows:
        return None
    cells = rows[0].find_all("td", recursive=False)
    if len(cells) < 9:
        return None

    status_raw = cells[0].get_text(" ", strip=True)
    addr_cell = cells[1]
    for br in addr_cell.find_all("br"):
        br.replace_with("\n")
    addr_parts = [p.strip() for p in addr_cell.get_text().split("\n") if p.strip()]
    address = ", ".join(addr_parts)
    size = cells[2].get_text(" ", strip=True)

    if size.lower() == "storage" or "storage" in address.lower():
        return None

    fields = {}
    for row in rows[1:]:
        label = row.find("span")
        if not label:
            continue
        key = label.get_text(strip=True).rstrip(":").lower()
        value = row.get_text(" ", strip=True)[len(label.get_text(" ", strip=True)):].strip()
        fields.setdefault(key, value)
    description = fields.get("description", "")

    price = parse_money(cells[4].get_text(strip=True))
    if price is None:
        return None

    beds, baths = parse_size(size)
    max_occ = parse_max_occupancy(description)
    guessed = max_occ is None
    if guessed:
        max_occ = 2 * (beds if beds else 1)  # studio counts as 1 bedroom

    return {
        "company": COMPANY,
        "category": size,
        "address": address,
        "price": price,
        "is_per_bed": False,
        "max_occupancy": max_occ,
        "occupancy_guessed": guessed,
        "beds": beds,
        "baths": baths,
        "status": parse_status(status_raw),
        "vacate_date": parse_vacate_date(cells[3].get_text(" ", strip=True)),
        "deposit": parse_money(cells[5].get_text(strip=True)),
        "annual_parking": parse_money(cells[6].get_text(strip=True)),
        "utilities_included": parse_utilities(cells[7].get_text(strip=True)),
        "lease_term": fields.get("lease term") or None,
        "description": description,
    }


def parse_rent_list(html):
    soup = BeautifulSoup(html, "html.parser")
    units = []
    for table in soup.find_all("table"):
        if "border-bottom" not in (table.get("style") or ""):
            continue
        unit = parse_listing(table)
        if unit:
            units.append(unit)
    return units


def _to_iso(match):
    month = MONTHS.get(match.group(1).lower())
    if not month:
        return None
    try:
        return datetime(int(match.group(3)), month, int(match.group(2))).date().isoformat()
    except ValueError:
        return None


def parse_apply_page(html):
    """Return (open_market_date, renewal_deadline) as ISO strings or None."""
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    open_market = renewal = None
    m = re.search(r"open market\s*(?:begins|starts|opens|:|-)?\s*(?:on\s+)?" + DATE_RE,
                  text, re.I)
    if m:
        open_market = _to_iso(m)
    m = re.search(r"have until\s+" + DATE_RE, text, re.I)
    if m:
        renewal = _to_iso(m)
    return open_market, renewal


def build_payload(rent_html, apply_html, scraped_at=None):
    units = parse_rent_list(rent_html)
    open_market = renewal = None
    if apply_html:
        try:
            open_market, renewal = parse_apply_page(apply_html)
        except Exception as e:
            print(f"Warning: could not parse how-to-apply page: {e}", file=sys.stderr)
    return {
        "company": COMPANY,
        "source_url": RENT_URL,
        "scraped_at": scraped_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "open_market_date": open_market,
        "renewal_deadline": renewal,
        "units": units,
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


def load_pages(fixture_dir=None):
    if fixture_dir:
        with open(os.path.join(fixture_dir, RENT_FIXTURE), encoding="utf-8") as f:
            rent_html = f.read()
        try:
            with open(os.path.join(fixture_dir, APPLY_FIXTURE), encoding="utf-8") as f:
                apply_html = f.read()
        except OSError:
            apply_html = None
        return rent_html, apply_html
    rent_html = fetch(RENT_URL)
    try:
        apply_html = fetch(APPLY_URL)
    except Exception as e:
        print(f"Warning: could not fetch how-to-apply page: {e}", file=sys.stderr)
        apply_html = None
    return rent_html, apply_html


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scrape Meridian Group IV rentals")
    parser.add_argument("--fixture-dir", help="read saved HTML from this directory instead of the network")
    parser.add_argument("--output", default=OUTPUT_FILE)
    add_history_arg(parser)
    args = parser.parse_args(argv)

    rent_html, apply_html = load_pages(args.fixture_dir)
    payload = build_payload(rent_html, apply_html)

    if not payload["units"]:
        print("Error: no units parsed from Meridian rent list; leaving existing file untouched",
              file=sys.stderr)
        return 1

    changed = write_if_changed(payload, args.output)
    note = "" if changed else " (no changes, file untouched)"
    print(f"Success! Saved {len(payload['units'])} units to {args.output}{note}")
    write_history(payload["units"], history_path(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
