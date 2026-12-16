import argparse
import io
import json
import os
import re
import sys
from datetime import datetime, timezone

import pdfplumber
import requests

COMPANY = "Wolfe & Associates"
PDF_URL_TEMPLATE = "https://irp.cdn-website.com/c2f20b23/files/uploaded/{season}+Portfolio+List.pdf"
OUTPUT_FILE = "wolfe_units.json"
PDF_FIXTURE = "wolfe_portfolio_2027-28.pdf"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/pdf,*/*",
}

# "A 2BR/1BA 5 $4,400 $71" / "HSE 4BR/2BA + Cottage 10 $11,200 10 passes"
ROW_RE = re.compile(r"^(\S+)\s+(.+?)\s+(\d+)\s+(\$[\d,]+(?:\.\d+)?|TBD)\s+(.+)$", re.I)
HEADING_RE = re.compile(r"^(\d+(?:\s*-\s*\d+)?)\s+([A-Z][A-Z .'&-]*)$")
TABLE_HEADER = "Unit Size Occupancy Rent Parking/ Month"
PAGE_BREAK = "\f"
HEADING_STOPWORDS = {"UNIT SIZE OCCUPANCY RENT"}


def season_url(season):
    return PDF_URL_TEMPLATE.format(season=season)


def season_label(start_year):
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def candidate_seasons(today=None):
    """Season starting next calendar year first, then the one starting this year."""
    year = (today or datetime.now(timezone.utc)).year
    return [season_label(year + 1), season_label(year)]


def fetch_pdf(url):
    """Return PDF bytes, or None when the URL is not a PDF (404, HTML, ...)."""
    response = requests.get(url, headers=HEADERS, timeout=15)
    if response.status_code != 200:
        return None
    ctype = response.headers.get("Content-Type", "").lower()
    if "pdf" not in ctype and not response.content.startswith(b"%PDF"):
        return None
    return response.content


def discover_pdf(today=None, fetcher=fetch_pdf):
    """Return (season, url, pdf_bytes) for the first candidate season that exists."""
    for season in candidate_seasons(today):
        url = season_url(season)
        try:
            data = fetcher(url)
        except requests.RequestException as e:
            print(f"Warning: could not fetch {url}: {e}", file=sys.stderr)
            continue
        if data:
            return season, url, data
    return None, None, None


def parse_money(text):
    match = re.search(r"\$?\s*([\d,]+(?:\.\d+)?)", text or "")
    return float(match.group(1).replace(",", "")) if match else None


def parse_size(size):
    """Return (beds, baths). Studio -> (0, 1.0)."""
    if re.search(r"studio", size, re.I):
        return 0, 1.0
    beds = re.search(r"(\d+(?:\.\d+)?)\s*BR", size, re.I)
    baths = re.search(r"(\d+(?:\.\d+)?)\s*BA", size, re.I)
    return (int(float(beds.group(1))) if beds else None,
            float(baths.group(1)) if baths else None)


def parse_parking(text):
    """Return monthly parking cost as a number, or None (passes / none / n.a.)."""
    return parse_money(text) if (text or "").strip().startswith("$") else None


def format_address(heading, unit):
    base = heading.title()
    return f"{base} #{unit}"


def extract_text(pdf_bytes):
    """Extract text from every page, pages separated by a form feed."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return PAGE_BREAK.join((page.extract_text() or "") for page in pdf.pages)


def parse_text(text):
    """Parse extracted portfolio text. Returns (units, tbd_count).

    Pages are separated by a form feed. Some pages carry two overlapping copies
    of the text layer (the table header appears twice); the second copy lags one
    row behind, so after a heading change its leftover row from the previous
    property is dropped instead of being attributed to the new property.
    """
    units = []
    seen = set()
    tbd = set()
    heading = None
    for page in text.split(PAGE_BREAK):
        lines = [re.sub(r"\s+", " ", raw).strip() for raw in page.splitlines()]
        layered = lines.count(TABLE_HEADER) > 1
        page_rows = {}  # heading -> set of row signatures parsed on this page
        prev_heading = None
        rows_in_heading = 0
        for line in lines:
            if not line:
                continue
            row = ROW_RE.match(line)
            if row and heading:
                unit, size, occ, rent, parking = row.groups()
                sig = (unit, size, occ, rent, parking)
                if (layered and rows_in_heading == 0 and prev_heading
                        and sig in page_rows.get(prev_heading, ())):
                    continue  # lagging copy of the previous property's last row
                rows_in_heading += 1
                page_rows.setdefault(heading, set()).add(sig)
                key = (heading, unit)
                if key in seen or key in tbd:
                    continue
                if rent.upper() == "TBD":
                    tbd.add(key)
                    continue
                seen.add(key)
                beds, baths = parse_size(size)
                units.append({
                    "company": COMPANY,
                    "category": size,
                    "address": format_address(heading, unit),
                    "price": parse_money(rent),
                    "is_per_bed": False,
                    "max_occupancy": int(occ),
                    "occupancy_guessed": False,
                    "beds": beds,
                    "baths": baths,
                    "status": "Listed",
                    "vacate_date": None,
                    "deposit": None,
                    "annual_parking": None,
                    "utilities_included": [],
                    "lease_term": None,
                    "description": f"{size}, occupancy {occ}",
                    "parking_monthly": parse_parking(parking),
                    "parking_text": parking,
                })
                continue
            if "$" in line:
                continue
            m = HEADING_RE.match(line)
            if m:
                number = re.sub(r"\s*-\s*", "-", m.group(1))
                new = f"{number} {m.group(2).strip()}"
                if new != heading:
                    prev_heading = heading
                    heading = new
                    rows_in_heading = 0
    return units, len(tbd)


def parse_pdf(pdf_bytes):
    return parse_text(extract_text(pdf_bytes))


def build_payload(pdf_bytes, season=None, source_url=None, scraped_at=None):
    units, tbd = parse_pdf(pdf_bytes)
    return {
        "company": COMPANY,
        "source_url": source_url,
        "season": season,
        "scraped_at": scraped_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "open_market_date": None,
        "renewal_deadline": None,
        "tbd_skipped": tbd,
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


def load_pdf(fixture_dir=None):
    """Return (season, url, pdf_bytes)."""
    if fixture_dir:
        with open(os.path.join(fixture_dir, PDF_FIXTURE), "rb") as f:
            data = f.read()
        season = re.search(r"(\d{4}-\d{2})", PDF_FIXTURE).group(1)
        return season, season_url(season), data
    return discover_pdf()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scrape Wolfe & Associates IV rates PDF")
    parser.add_argument("--fixture-dir", help="read the saved PDF from this directory instead of the network")
    parser.add_argument("--output", default=OUTPUT_FILE)
    args = parser.parse_args(argv)

    season, url, data = load_pdf(args.fixture_dir)
    if not data:
        print("Error: no Wolfe portfolio PDF found for candidate seasons; leaving existing file untouched",
              file=sys.stderr)
        return 1
    payload = build_payload(data, season, url)

    if not payload["units"]:
        print("Error: no units parsed from Wolfe portfolio PDF; leaving existing file untouched",
              file=sys.stderr)
        return 1

    changed = write_if_changed(payload, args.output)
    note = "" if changed else " (no changes, file untouched)"
    print(f"Success! Saved {len(payload['units'])} units ({payload['tbd_skipped']} TBD skipped, "
          f"season {season}) to {args.output}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
