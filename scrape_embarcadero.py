import json
import re
import sys
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

from history import HISTORY_FILE, update_history, write_history  # noqa: F401 (re-exported)

URL = "https://www.embarcaderorentals.com/rentals.html"
OUTPUT = "embarcadero_units.json"

NUMBER_WORDS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}
TENANTS_RE = re.compile(
    r"\b(\d+|" + "|".join(NUMBER_WORDS) + r")[\s-]+TENANTS?\b", re.I)
HEADER_WORDS = ("BEDROOM", "STUDIO", "HOUSE", "DUPLEX", "LOFT")
UNITS_RE = re.compile(r"^(.*?)[,\s]+Units?\s+(.+)$", re.I)
NOTES_RE = re.compile(r"\s*\(([^)]*)\)\s*$")
RANGE_RE = re.compile(r"^(\w+)\s*(?:-|–|thru|through|to)\s*(\w+)$", re.I)


def parse_tenants(text):
    """'TWO TENANTS MAX' / 'MAX 5 TENANTS' -> 2 / 5; None if no count found."""
    m = TENANTS_RE.search(text)
    if not m:
        return None
    n = m.group(1).lower()
    return int(n) if n.isdigit() else NUMBER_WORDS[n]


def expand_range(token):
    """'1-4' -> ['1','2','3','4'], 'A-D' -> ['A','B','C','D']; otherwise [token]."""
    m = RANGE_RE.match(token)
    if m:
        a, b = m.groups()
        if a.isdigit() and b.isdigit() and int(a) <= int(b):
            return [str(i) for i in range(int(a), int(b) + 1)]
        if len(a) == len(b) == 1 and a.isalpha() and a.upper() <= b.upper():
            return [chr(c) for c in range(ord(a.upper()), ord(b.upper()) + 1)]
    return [token]


def split_units(address):
    """'6604 Sabado Tarde, Units A & B (2 Baths)' -> ('6604 Sabado Tarde', ['A', 'B'], '2 Baths').

    Whole houses return an empty unit list; notes is None when absent."""
    address = re.sub(r"\s+", " ", address).strip()
    notes = None
    m = NOTES_RE.search(address)
    if m:
        notes, address = m.group(1).strip() or None, address[:m.start()]
    m = UNITS_RE.match(address)
    if not m:
        return address.strip(" ,"), [], notes
    building, unit_text = m.group(1).strip(" ,"), m.group(2)
    units = []
    for token in re.split(r",|&|\band\b", unit_text, flags=re.I):
        token = token.strip()
        if token:
            units.extend(expand_range(token))
    return building, units, notes


def parse_listings(html):
    soup = BeautifulSoup(html, "html.parser")
    listings = []
    current_category = "Unknown"
    current_max_tenants = None

    for row in soup.find_all("tr"):
        # Skip outer layout rows that contain nested tables
        if row.find("tr"):
            continue

        cells = [td.get_text(" ", strip=True) for td in row.find_all(["td", "th"])]
        non_empty = [c for c in cells if c]

        if not non_empty or non_empty[0].lower() == "address":
            continue

        # Category header row (only 1 filled cell)
        if len(non_empty) == 1:
            text = non_empty[0]
            if any(w in text.upper() for w in HEADER_WORDS):
                current_category = text
                current_max_tenants = parse_tenants(text)
            continue

        # Normal listing row: [Address, Price, Status]
        if len(cells) >= 3:
            address, raw_price, status = cells[0], cells[1], cells[2]

            # Only grab an actual dollar amount like "$3,500.00"
            match = re.search(r"\$([\d,]+(?:\.\d{2})?)", raw_price)
            if not match:
                continue
            price = float(match.group(1).replace(",", ""))

            building, units, notes = split_units(address)
            for unit in units or [None]:
                listings.append({
                    "company": "Embarcadero Co.",
                    "category": current_category,
                    "address": f"{building}, Unit {unit}" if unit else building,
                    "building": building,
                    "unit": unit,
                    "notes": notes,
                    "price": price,
                    "is_per_bed": False,
                    "max_occupancy": current_max_tenants,
                    "status": status,
                })
    return listings


if __name__ == "__main__":
    response = requests.get(URL, timeout=10)
    response.raise_for_status()

    units = parse_listings(response.text)
    if not units:
        # Exit before writing so a broken scrape never overwrites good JSON
        sys.exit("Error: parsed 0 listings; leaving existing JSON untouched.")

    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(units, f, indent=2)

    print(f"Success! Saved {len(units)} units to {OUTPUT}")
    write_history(units)
