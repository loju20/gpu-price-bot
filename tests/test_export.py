import json
from datetime import datetime

from gpubot import db, export
from gpubot.config import load_shops
from tests.helpers import ROOT, WL, catalog, mk

NOW = datetime(2026, 12, 1, 6, 30, 0)
SHOPS = load_shops(ROOT / "shops.yml")


def seeded():
    conn = db.connect(":memory:")
    offers = catalog("x") + catalog("y", mult=1.05)
    for o in offers:
        o.ts = "2026-12-01T06:00:00Z"
    offers.append(mk("x", "ram", 400, params={}, url="https://x/review", match_status="review", ts="2026-12-01T06:00:00Z"))
    offers[0].ts = "2026-11-25T06:00:00Z"
    db.save_offers(conn, offers)
    db.record_run(conn, "2026-12-01T06:00:00Z", "x", "ram", "ok", 3)
    db.record_run(conn, "2026-12-01T06:00:00Z", "Komputronik", "ssd", "blocked", 0, note="HTTP 429")
    return conn


def test_export_structure_and_values(tmp_path):
    conn = seeded()
    p = export.export(conn, WL, SHOPS, NOW, tmp_path / "data.json")
    d = json.loads(p.read_text(encoding="utf-8"))
    assert {"builds", "slots", "review", "status", "disabled_shops", "coupons", "budget"} <= set(d)
    a = next(b for b in d["builds"] if b["id"] == "A")
    assert a["complete"] and a["total"] == 5720 and a["budget_diff"] == WL.budget_pln - 5720 and a["basket"]["shop"] == "y"
    assert [s["slot"] for s in d["slots"]] == ["gpu", "cpu", "mb", "ram", "psu", "cooler", "ssd", "case"]
    ram = next(s for s in d["slots"] if s["slot"] == "ram")["groups"][0]
    assert ram["offers"][0]["price_effective"] == 500 and ram["offers"][0]["cl"] == 30
    assert len(d["review"]) == 1 and d["review"][0]["url"] == "https://x/review"
    assert {"shop": "Komputronik", "slot": "ssd", "status": "blocked", "n": 0, "note": "HTTP 429", "ts": "2026-12-01T06:00:00Z"} in d["status"]
    assert {x["shop"] for x in d["disabled_shops"]} == {"Media Expert", "RTV Euro AGD"}


def test_export_has_history_series(tmp_path):
    d = export.build_data(seeded(), WL, SHOPS, NOW)
    gpu = next(g for g in next(s for s in d["slots"] if s["slot"] == "gpu")["groups"] if g["key"] == "rx-9070")
    assert len(gpu["history"]) == 2 and gpu["history"][0]["d"] == "2026-11-25"


def test_export_contains_no_webhook(tmp_path, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/1/secret-token")
    p = export.export(seeded(), WL, SHOPS, NOW, tmp_path / "d.json")
    assert "secret-token" not in p.read_text(encoding="utf-8")


def test_export_priorities_recommendation_and_requirements():
    d = export.build_data(seeded(), WL, SHOPS, NOW)
    gpus = next(s for s in d['slots'] if s['slot'] == 'gpu')['groups']
    assert [g['key'] for g in gpus][:2] == ['rtx-5070-ti', 'rx-9070-xt']          # najmocniejsze GPU na początku
    ids = [b['id'] for b in d['builds']]
    assert ids[0] == 'A' and d['builds'][0]['top'] == 1 and d['builds'][0]['eligible']       # jedyny kompletny wariant w danych testowych
    assert ids.index('F') < ids.index('B')                                              # reszta (niekompletna) od najmocniejszego GPU
    assert [b['id'] for b in d['builds'] if b['top']] == ['A'] and not any(b['eligible'] for b in d['builds'][1:])
    assert d['recommendation']['in_budget'] == 'A' and d['recommendation']['closest'] == 'A'     # jedyny kompletny wariant w danych testowych
    assert sum(b['recommended'] for b in d['builds']) == 1
    ram = next(s for s in d['slots'] if s['slot'] == 'ram')
    assert '32 GB' in ram['requirements'] and 'DDR5' in ram['requirements'] and 'Im niższe CL' in ram['requirements']
    assert all(s['requirements'] for s in d['slots'])
