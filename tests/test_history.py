import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import history  # noqa: E402


def unit(price, status="Available"):
    return {"address": "1 A St", "category": "1BR/1BA", "price": price, "status": status}


def test_change_only():
    h = {}
    history.update_history([unit(100)], h, "2026-01-01")
    history.update_history([unit(100)], h, "2026-01-02")
    history.update_history([unit(120)], h, "2026-01-03")
    assert [e["date"] for e in h["units"]["1 A St | 1BR/1BA"]] == ["2026-01-01", "2026-01-03"]


def test_same_day_revert_drops_entry():
    h = {}
    history.update_history([unit(100)], h, "2026-01-01")
    history.update_history([unit(120)], h, "2026-01-02")
    history.update_history([unit(100)], h, "2026-01-02")
    assert len(h["units"]["1 A St | 1BR/1BA"]) == 1


def test_skips_rows_without_key_or_price():
    h = {}
    history.update_history([unit(None), {"address": "", "category": "x", "price": 1, "status": "A"}], h, "2026-01-01")
    assert h["units"] == {}


def test_write_none_path_is_noop(tmp_path):
    history.write_history([unit(1)], None)
    p = tmp_path / "h.json"
    history.write_history([unit(1)], str(p), today="2026-01-01")
    assert json.loads(p.read_text())["units"]["1 A St | 1BR/1BA"][0]["price"] == 1
