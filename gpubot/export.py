"""Eksport danych dla dashboardu (site/data/data.json). Bez sekretów i bez adresu webhooka."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from . import db
from .builds import evaluate_all
from .config import SLOTS, Shops, Watchlist
from .ranking import rank


def offer_json(o) -> dict:
    p = o.params
    return {
        "shop": o.shop, "title": o.title, "url": o.url, "price_list": o.price_list, "price_best": o.price_best,
        "price_effective": o.price_effective, "shipping": o.shipping, "shipping_estimated": o.shipping_estimated,
        "in_stock": o.in_stock, "code": o.code, "code_source": o.code_source, "price_with_code": o.price_with_code,
        "code_valid_until": o.code_valid_until, "code_conditions": o.code_conditions, "lowest_30d": o.lowest_30d,
        "suspicious_promo": o.suspicious_promo, "status": o.match_status, "missing": o.reject_reason,
        "cl": p.get("cl"), "watts": p.get("watts"), "speed_mts": p.get("speed_mts"), "ts": o.ts,
    }


def history(conn, key: str, now: datetime, days: int = 90) -> list[dict]:
    since = db.iso(now - timedelta(days=days))
    rows = conn.execute(
        "SELECT substr(ts,1,10) d, MIN(price_effective) m FROM offers WHERE group_key = ? AND ts >= ? "
        "AND in_stock = 1 AND match_status = 'ok' AND suspicious_promo = 0 AND price_effective IS NOT NULL GROUP BY d ORDER BY d",
        (key, since)).fetchall()
    return [{"d": r["d"], "p": r["m"]} for r in rows]


def build_data(conn, wl: Watchlist, shops: Shops, now: datetime, max_age_h: float = 12) -> dict:
    offers = db.current_offers(conn, now, max_age_h=max_age_h, match_status=None)
    ok = [o for o in offers if o.match_status == "ok"]
    results = evaluate_all(ok, wl, shops.shops)

    builds = []
    for r in results:
        builds.append({
            "id": r.id, "gpu": r.gpu, "cpu": r.cpu, "total": r.total, "complete": r.complete, "missing": r.missing,
            "budget": r.budget_pln, "budget_diff": r.budget_diff, "within_budget": r.within_budget,
            "min_psu_watts": r.min_psu_watts, "errors": r.errors, "warnings": r.warnings,
            "basket": ({"shop": r.basket.shop, "total": r.basket.total, "shipping": r.basket.shipping,
                        "diff": r.basket_diff} if r.basket else None),
            "parts": {s: (offer_json(o) if o else None) for s, o in r.parts.items()},
        })

    slots = []
    for slot in SLOTS:
        cfg = wl.slots[slot]
        groups = []
        if cfg.mode == "model":
            for m in cfg.models:
                groups.append({"key": m.id, "label": m.name, "offers": [offer_json(o) for o in rank(ok, wl, slot, model_id=m.id)[:15]],
                               "history": history(conn, m.id, now), "threshold": m.max_price})
        else:
            groups.append({"key": slot, "label": slot, "offers": [offer_json(o) for o in rank(ok, wl, slot)[:15]],
                           "history": history(conn, slot, now), "threshold": cfg.alert_below})
        slots.append({"slot": slot, "mode": cfg.mode, "max_price": cfg.max_price, "groups": groups})

    last_ts = conn.execute("SELECT MAX(ts) FROM runs").fetchone()[0]
    status = []
    if last_ts:
        since = db.iso(datetime.strptime(last_ts, "%Y-%m-%dT%H:%M:%SZ") - timedelta(hours=1))
        for r in conn.execute("SELECT shop, slot, status, n_offers, note, MAX(ts) ts FROM runs WHERE ts >= ? GROUP BY shop, slot", (since,)):
            status.append({"shop": r["shop"], "slot": r["slot"], "status": r["status"], "n": r["n_offers"], "note": r["note"], "ts": r["ts"]})
    disabled = [{"shop": s.name, "reason": s.reason} for s in shops.shops.values() if not s.enabled]
    review = [offer_json(o) for o in offers if o.match_status == "review"][:100]
    coupons = [dict(r) for r in conn.execute(
        "SELECT shop, slot, model_id, code, title, url, percent, amount, min_order, valid_until FROM coupons "
        "WHERE ts >= ? ORDER BY ts DESC LIMIT 50", (db.iso(now - timedelta(days=3)),))]
    return {
        "generated_at": db.iso(now), "last_run": last_ts, "budget": wl.budget_pln,
        "builds": builds, "slots": slots, "review": review, "status": status, "disabled_shops": disabled, "coupons": coupons,
    }


def export(conn, wl: Watchlist, shops: Shops, now: datetime, out: str | Path = "site/data/data.json") -> Path:
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_data(conn, wl, shops, now), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path
