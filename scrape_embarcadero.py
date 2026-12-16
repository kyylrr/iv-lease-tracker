import json
import re
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

HISTORY_FILE = "price_history.json"


def update_history(units, history, today):
    """Append change-only entries to history["units"]; same-day entries are replaced."""
    hist = history.setdefault("units", {})
    for u in units:
        key = f"{u['address']} | {u['category']}"
        entry = {"date": today, "price": u["price"], "status": u["status"]}
        entries = hist.setdefault(key, [])
        last = entries[-1] if entries else None
        if last and last.get("price") == entry["price"] and last.get("status") == entry["status"]:
            continue
        if last and last.get("date") == today:
            entries[-1] = entry
            # A same-day change back to the previous value is not a change.
            prev = entries[-2] if len(entries) > 1 else None
            if prev and prev.get("price") == entry["price"] and prev.get("status") == entry["status"]:
                entries.pop()
        else:
            entries.append(entry)
    return history


def main():
    URL = "https://www.embarcaderorentals.com/rentals.html"

    response = requests.get(URL, timeout=10)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    units = []
import sys
import requests
from bs4 import BeautifulSoup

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
        # FIX 1: Skip outer layout rows that contain nested tables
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
            if "BEDROOM" in text.upper() or "STUDIO" in text.upper():
                current_category = text
                if "TWO TENANTS" in text.upper():
                    current_max_tenants = 2
                elif "FOUR TENANTS" in text.upper():
                    current_max_tenants = 4
                elif "SIX TENANTS" in text.upper():
                    current_max_tenants = 6
                elif "SEVEN TENANTS" in text.upper():
                    current_max_tenants = 7
            continue

        # Normal unit row: [Address, Price, Status]
        if len(cells) >= 3:
            address, raw_price, status = cells[0], cells[1], cells[2]

            # FIX 2: Only grab an actual dollar amount like "$3,500.00"
            match = re.search(r"\$([\d,]+(?:\.\d{2})?)", raw_price)
            if not match:
                continue

            price = float(match.group(1).replace(",", ""))

            units.append({
                "company": "Embarcadero Co.",
                "category": current_category,
                "address": address,
                "price": price,
                "is_per_bed": False,
                "max_occupancy": current_max_tenants,
                "status": status
            })

    with open("embarcadero_units.json", "w", encoding="utf-8") as f:
        json.dump(units, f, indent=2)

    print(f"Success! Saved {len(units)} units to embarcadero_units.json")

    if units:
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                history = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            history = {}
        if not isinstance(history, dict):
            history = {}
        update_history(units, history, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2, sort_keys=True)
            f.write("\n")
        print(f"Updated {HISTORY_FILE} ({len(history['units'])} tracked units)")


if __name__ == "__main__":
    main()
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
