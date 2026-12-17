import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup

from history import add_history_arg, history_path, write_history

COMPANY = "Breakpointe / Coronado"
BASE_URL = "https://breakpointeandcoronado.com"
LIST_URL = BASE_URL + "/floorplans/"
ADDRESS = "6672 Abrego Rd, Isla Vista"
OUTPUT_FILE = "breakpointe_units.json"
LIST_FIXTURE = "breakpointe_floorplans_sample.html"
DETAIL_FIXTURE = "breakpointe_detail_{slug}.html"
REQUEST_DELAY = 1.0

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
}

SHARED_TERM = "shared"
PRIVATE_TERM = "private room"

# Per-bed vs per-unit evidence (captures of 2026-12-16, all 10 plans in the list
# page's embedded lease_terms): every plan, studio and 1x1 included, offers an
# "Annual-Shared" and an "Annual-Private Room" lease term. The Private Room base
# rent is 1.78x-2.0x the Shared base rent (4x3: 2300 vs 1150; 3x2: 2350 vs 1175;
# 2x2: 2250 vs 1225; studio: 2700 vs 1425; 1x1 A: 2850 vs 1575). So "Shared" is
# one person's half of a double-occupancy bedroom and the Shared price is a
# per-person (per-bed) price; Private Room is the whole bedroom to one tenant.
# The site never states this in words, so occupancy (2 per bedroom, studio = 1
# bedroom) is a guess and occupancy_guessed is always True.
PER_BED_RATIO = (1.5, 2.5)


def fetch(url):
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    return response.text


def parse_money(text):
    match = re.search(r"\$?\s*([\d,]+(?:\.\d+)?)", str(text) if text is not None else "")
    return float(match.group(1).replace(",", "")) if match else None


def parse_iso_date(text):
    try:
        return datetime.strptime((text or "").strip(), "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def parse_beds(text):
    """Studio -> 0, '3' -> 3."""
    text = str(text or "").strip()
    if re.search(r"studio", text, re.I):
        return 0
    match = re.search(r"\d+", text)
    return int(match.group(0)) if match else None


def parse_baths(text):
    match = re.search(r"\d+(?:\.\d+)?", str(text or ""))
    return float(match.group(0)) if match else None


def clean_title(title):
    title = re.sub(r"\s+", " ", title or "").strip()
    title = re.sub(r"\s*-\s*", " ", title)
    return re.sub(r"(\d)\s*x\s*(\d)", r"\1x\2", title)


def _json_script(soup, **attrs):
    tag = soup.find("script", attrs=dict(type="application/json", **attrs))
    if not tag or not tag.string:
        return None
    try:
        return json.loads(tag.string)
    except ValueError:
        return None


def _term_base(price_entity):
    adjusted = price_entity.get("adjusted") or {}
    if not isinstance(adjusted, dict):
        adjusted = {}
    base = parse_money(adjusted.get("low_no_fees"))
    if base is None:
        base = parse_money(price_entity.get("priceDisplayNoFees"))
    if base is None:
        base = parse_money(price_entity.get("priceLow"))
    installment = parse_money(adjusted.get("low"))
    return base, installment


def _normalize_term(term, base, installment, date):
    return {"term": (term or "").strip(), "base": base,
            "installment": installment, "date": parse_iso_date(date)}


def parse_floorplans(html):
    """Plans from the list page's embedded JSON (jd-fp-data-script-app)."""
    data = _json_script(BeautifulSoup(html, "html.parser"), id="jd-fp-data-script-app")
    if not data:
        return []
    units_by_plan = {}
    for unit in data.get("units") or []:
        units_by_plan.setdefault(unit.get("floorplan_id"), []).append(unit)

    plans = []
    for fp in data.get("floorplans") or []:
        slug = fp.get("slug")
        entity = fp.get("price_entity") or {}
        base, installment = _term_base(entity)
        if not slug or base is None:
            continue
        terms = []
        units = units_by_plan.get(fp.get("id"), [])
        for unit in units:
            for t in unit.get("lease_terms") or []:
                tb, ti = _term_base(t)
                terms.append(_normalize_term(t.get("term"), tb, ti, t.get("date")))
            ue = unit.get("price_entity") or {}
            ub, ui = _term_base(ue)
            terms.append(_normalize_term(ue.get("term"), ub, ui, ue.get("date")))
        plans.append({
            "slug": slug,
            "title": clean_title(fp.get("title")),
            "beds": parse_beds(fp.get("bedrooms")),
            "baths": parse_baths(fp.get("bathrooms")),
            "sqft": _int(fp.get("square_feet")),
            "base": base,
            "installment": installment,
            "term": entity.get("term"),
            "availability_count": fp.get("availability_count") or len(units),
            "terms": [t for t in terms if t["base"] is not None],
        })
    return plans


def _int(value):
    match = re.search(r"\d+", str(value or ""))
    return int(match.group(0)) if match else None


def parse_detail(html):
    """Lease terms and lease year from a /floorplans/<slug>/ detail page.

    Returns {"terms": [...], "lease_term": "2027-2028" | None}; terms is empty
    if the page carries no unit-data blocks.
    """
    soup = BeautifulSoup(html, "html.parser")
    terms = []
    for tag in soup.find_all("script", attrs={"data-jd-fp-selector": "unit-data"}):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        entity = data.get("price_entity") or {}
        base, installment = _term_base(entity)
        if base is None:
            continue
        terms.append(_normalize_term(entity.get("term") or data.get("title"),
                                     base, installment, entity.get("date")))
    lease_term = None
    match = re.search(r"(\d{4})\s*-\s*(\d{4})\s+School Year", soup.get_text(" ", strip=True))
    if match:
        lease_term = f"{match.group(1)}-{match.group(2)}"
    return {"terms": terms, "lease_term": lease_term}


def _pick(terms, name):
    """Cheapest base rent and earliest date for lease terms matching name."""
    matches = [t for t in terms if name in t["term"].lower()]
    if not matches:
        return None, None, None
    best = min(matches, key=lambda t: (t["base"], t["installment"] is None))
    dates = [t["date"] for t in matches if t["date"]]
    return best["base"], best["installment"], min(dates) if dates else None


def _money(value):
    return f"${value:,.0f}" if value == int(value) else f"${value:,.2f}"


def build_unit(plan, detail=None):
    terms = detail["terms"] if detail and detail.get("terms") else None
    source = terms or plan["terms"]
    shared, shared_inst, shared_date = _pick(source, SHARED_TERM)
    private, _, private_date = _pick(source, PRIVATE_TERM)
    notes = []
    if terms is None:
        notes.append("Detail page unavailable; used list-page prices.")
    if shared is None:
        # No Shared term at all: only the whole-unit/private price is known.
        shared, shared_inst = plan["base"], plan["installment"]
        if private is None:
            notes.append("No Shared/Private Room terms found; price is the list-page base rent.")

    beds = plan["beds"]
    ratio = private / shared if private and shared else None
    if ratio is not None:
        per_bed = PER_BED_RATIO[0] <= ratio <= PER_BED_RATIO[1]
    else:
        per_bed = bool(beds and beds >= 2)
        notes.append("is_per_bed guessed from bedroom count (beds>=2), no Private Room price to compare.")

    move_in = min([d for d in (shared_date, private_date) if d], default=None)
    lease_term = detail.get("lease_term") if detail else None
    if not lease_term and move_in:
        year = int(move_in[:4])
        lease_term = f"{year}-{year + 1}"
        notes.append("lease_term derived from move-in year.")

    parts = []
    if per_bed:
        parts.append(f"Annual-Shared {_money(shared)}/person base rent (per bed, 2 per bedroom assumed)")
    else:
        parts.append(f"Annual-Shared {_money(shared)} base rent")
    if shared_inst:
        parts[-1] += f", {_money(shared_inst)}/installment incl. fees"
    if private:
        parts.append(f"Annual-Private Room {_money(private)} base rent")
    count = plan["availability_count"]
    parts.append(f"{count} unit{'s' if count != 1 else ''} available")
    description = "; ".join(parts) + "." + "".join(" " + n for n in notes)

    bed_label = "Studio" if beds == 0 else f"{beds}BR/"
    bath_label = f"{plan['baths']:g}BA" if plan["baths"] is not None else ""
    category = f"{plan['title']} ({bath_label})" if beds == 0 else f"{plan['title']} ({bed_label}{bath_label})"

    return {
        "company": COMPANY,
        "category": category,
        "address": ADDRESS,
        "price": shared,
        "is_per_bed": per_bed,
        "max_occupancy": 2 * max(beds or 0, 1),
        "occupancy_guessed": True,
        "beds": beds,
        "baths": plan["baths"],
        "status": "Available" if count else "Unavailable",
        "vacate_date": move_in,
        "deposit": None,
        "annual_parking": None,
        "utilities_included": [],
        "lease_term": lease_term,
        "description": description,
        "sqft": plan["sqft"],
        "detail_url": f"{LIST_URL}{plan['slug']}/",
        "installment_price": shared_inst,
        "private_room_price": private,
    }


def parse_detail_safe(html, slug):
    if not html:
        return None
    try:
        return parse_detail(html)
    except Exception as e:
        print(f"Warning: could not parse detail page for {slug}: {e}", file=sys.stderr)
        return None


def build_payload(list_html, details=None, scraped_at=None):
    details = details or {}
    units = [build_unit(plan, parse_detail_safe(details.get(plan["slug"]), plan["slug"]))
             for plan in parse_floorplans(list_html)]
    return {
        "company": COMPANY,
        "source_url": LIST_URL,
        "scraped_at": scraped_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "open_market_date": None,
        "renewal_deadline": None,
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
    """Return (list_html, {slug: detail_html or None})."""
    if fixture_dir:
        with open(os.path.join(fixture_dir, LIST_FIXTURE), encoding="utf-8") as f:
            list_html = f.read()
    else:
        list_html = fetch(LIST_URL)
    details = {}
    for i, plan in enumerate(parse_floorplans(list_html)):
        slug = plan["slug"]
        try:
            if fixture_dir:
                path = os.path.join(fixture_dir, DETAIL_FIXTURE.format(slug=slug))
                with open(path, encoding="utf-8") as f:
                    details[slug] = f.read()
            else:
                time.sleep(REQUEST_DELAY)
                details[slug] = fetch(f"{LIST_URL}{slug}/")
        except Exception as e:
            if not fixture_dir:
                print(f"Warning: could not fetch detail page for {slug}: {e}", file=sys.stderr)
            details[slug] = None
    return list_html, details


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scrape Breakpointe / Coronado IV floor plans")
    parser.add_argument("--fixture-dir", help="read saved HTML from this directory instead of the network")
    parser.add_argument("--output", default=OUTPUT_FILE)
    add_history_arg(parser)
    args = parser.parse_args(argv)

    list_html, details = load_pages(args.fixture_dir)
    payload = build_payload(list_html, details)

    if not payload["units"]:
        print("Error: no units parsed from Breakpointe floor plans; leaving existing file untouched",
              file=sys.stderr)
        return 1

    changed = write_if_changed(payload, args.output)
    note = "" if changed else " (no changes, file untouched)"
    print(f"Success! Saved {len(payload['units'])} units to {args.output}{note}")
    write_history(payload["units"], history_path(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
