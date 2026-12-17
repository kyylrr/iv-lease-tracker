# IV Lease Tracker

A one-page tracker for Isla Vista (UCSB) student leases. It pulls listings from the main
IV property managers every day, normalizes per-bed and per-unit prices, records price
changes, and tells you what to do next for each unit (apply now, prepare for an Open
Market drop, or verify directly).

Live site: GitHub Pages from `main` (`index.html` at the repo root).

## How it works

- **`index.html`** is the whole app: React 18 UMD + `htm` + Tailwind from CDNs, no build step.
  It fetches the `*_units.json` files and `price_history.json` next to it. Your quick-add
  units and calculator settings live in `localStorage`.
- **Scrapers** (`scrape_<company>.py`) each write `<company>_units.json` in a shared shape
  (`company, category, address, price, is_per_bed, max_occupancy, status, vacate_date, ...`).
  They exit non-zero and leave the old file alone when a scrape finds nothing.
- **`history.py`** appends to `price_history.json` only when a unit's price or status changes.
  Keys are `"<address> | <category>"`, the same key the page uses.
- **`.github/workflows/scrape.yml`** runs every scraper daily at 16:00 UTC and commits changed JSON.
- **`.github/workflows/ci.yml`** runs on every PR: `py_compile`, `pytest`, `node --check` on the
  inline script in `index.html`, and a JSON validity check.

## Data sources

| Company | Source | Notes |
| --- | --- | --- |
| Embarcadero Co. | embarcaderorentals.com/rentals.html | One row per unit; no move-in dates published. |
| Meridian Group | meridiangrouprem.com/iv-rent-list/ | Open Market date from the How to Apply page. |
| Wolfe & Associates | ivrentlist.com listings feed (`scrape_wolfe_live.py`) | Live availability; leased units drop off. Applications/approvals dates from the home page. Falls back to the yearly rates PDF (`scrape_wolfe.py`), shown as "verify directly". |
| Koto Group | kotogroup.appfolio.com listings | Filtered to 93117. |
| Breakpointe / Coronado | breakpointeandcoronado.com/floorplans/ | "Shared" price is per person. |
| The Wave | apartments.com listing (`scrape_the_wave.py`) | Apartments.com often blocks the runner; the page then shows the last snapshot's age and flags it after 7 days. |

To refresh The Wave by hand, save the Apartments.com page from your browser and run
`python scrape_the_wave.py --html saved.html --fetched-via browser`.

## Local checks

```sh
pip install -r requirements.txt pytest
python -m py_compile *.py tools/*.py
python -m pytest -q
python tools/check_index.py        # node --check on index.html's inline script
```

Each scraper also runs offline against the saved pages in `tests/fixtures`, e.g.
`python scrape_wolfe_live.py --fixture-dir tests/fixtures --output /tmp/w.json`
(fixture runs skip `price_history.json` unless you pass `--history`).

To preview the page, serve the folder (`python -m http.server`) and open `localhost:8000`.

Prices are scraped from public listings and can be wrong or stale. Confirm with each
company before you apply.
