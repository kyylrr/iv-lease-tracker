"""Change-only price history shared by every scraper.

price_history.json looks like {"units": {"<address> | <category>": [{date, price, status}, ...]}}.
A new entry is added only when a unit's price or status changes, so the file stays small.
"""
import json
from datetime import datetime, timezone

HISTORY_FILE = "price_history.json"


def history_key(unit):
    return f"{unit['address']} | {unit['category']}"


def update_history(units, history, today):
    """Append change-only entries to history["units"]; same-day entries are replaced."""
    hist = history.setdefault("units", {})
    for u in units:
        if u.get("price") is None or not u.get("address") or not u.get("category"):
            continue
        entry = {"date": today, "price": u["price"], "status": u["status"]}
        entries = hist.setdefault(history_key(u), [])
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


def write_history(units, path=HISTORY_FILE, today=None):
    """Merge units into the history file at path. path=None skips (used by fixture runs)."""
    if not path:
        return
    try:
        with open(path, encoding="utf-8") as f:
            history = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        history = {}
    if not isinstance(history, dict):
        history = {}
    update_history(units, history, today or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"Updated {path} ({len(history['units'])} tracked units)")


def add_history_arg(parser):
    parser.add_argument("--history", default=None,
                        help=f"price history file to update (default {HISTORY_FILE}; "
                             "skipped with --fixture-dir unless given)")


def history_path(args):
    if args.history:
        return args.history
    return None if getattr(args, "fixture_dir", None) else HISTORY_FILE
