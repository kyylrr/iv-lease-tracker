import json
import re
import requests
from bs4 import BeautifulSoup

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