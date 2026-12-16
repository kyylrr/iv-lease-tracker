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
    current_category = "Unknown"
    current_max_tenants = None

    for row in soup.find_all("tr"):
        # FIX 1: Skip outer layout rows that contain nested tables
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
