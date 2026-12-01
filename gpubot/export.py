"""Eksport danych dla dashboardu (site/data/data.json). Bez sekretów i bez adresu webhooka."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from . import db
from .builds import cost, eligible_builds, evaluate_all, recommend, sort_builds, tier, top_builds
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
        "source": o.source, "checked": p.get("manual_checked"), "unverified": p.get("unverified") or [], "tdp_w": p.get("tdp_w"),
    }


def requirements(wl: Watchlist, slot: str) -> str:
    """Czytelny opis wymagań slotu (pokazywany na dashboardzie)."""
    cfg = wl.slots[slot]
    sp = cfg.spec
    cap = (f", limit ceny {cfg.max_price:g} zł" if cfg.max_price else "") + (f", ceny poniżej {cfg.min_price:g} zł pomijamy" if cfg.min_price else "")
    if slot == "gpu":
        return "Dokładne modele, od najmocniejszego: " + ", ".join(m.label for m in sorted(cfg.models, key=lambda m: tier(wl, "gpu", m.id)))
    if slot == "cpu":
        return "Dokładne modele, od najmocniejszego (CPU ma nie ograniczać GPU); wersja tray dozwolona: " + ", ".join(
            m.name for m in sorted(cfg.models, key=lambda m: tier(wl, "cpu", m.id)))
    if slot == "mb":
        return f"AM5, {'/'.join(sp['chipsets'])}, DDR5, {'/'.join(sp['form_factors'])}{cap}"
    if slot == "ram":
        return (f"{sp['total_gb']} GB ({sp['modules']}×{sp['total_gb'] // sp['modules']} GB) {sp['type']}, {'/'.join(map(str, sp['speeds_mts']))} MT/s, "
                f"CL{sp['cl_min']}–CL{sp['cl_max']}, {'EXPO wymagane' if sp['expo'] in (True, 'required') else 'EXPO mile widziane'}. Im niższe CL, tym lepiej (wybieramy je do +{wl.settings['ram_cl_prefer_pct']}% ceny)")
    if slot == "ssd":
        return f"{sp['capacity_tb']} TB M.2 NVMe PCIe Gen{sp['pcie_gen']}, odczyt ≥ {sp['min_read_mbs']} MB/s, bez QLC bez cache DRAM{cap}"
    if slot == "psu":
        return (f"ATX {sp['atx']}, 80 PLUS {sp['min_efficiency'].capitalize()}+, modularny, moc dobrana do GPU (min. {sp['min_watts']} W); "
                f"przy cenie do +{sp.get('prefer_within_pct', 10)}% wybieramy ≥ {sp.get('prefer_watts')} W; tylko zaufane marki{cap}")
    if slot == "cooler":
        return f"Wieżowe powietrzne {'/'.join(map(str, sp['fan_mm']))} mm, AM5, TDP ≥ {sp['min_tdp_w']} W{cap}"
    if slot == "case":
        return f"Standard ATX (mid tower), karta do ≥ {sp['min_gpu_length_mm']} mm, siatka z przodu i min. {sp['min_fans']} wentylatory (brak danych = ostrzeżenie){cap}"
    return ""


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

    rec = recommend(results, wl)
    names = {m.id: m.label for s in ("gpu", "cpu") for m in wl.slots[s].models}
    builds = []
    top = top_builds(results, wl, 5)
    top_pos = {r.id: i + 1 for i, r in enumerate(top)}
    ok_ids = {r.id for r in eligible_builds(results, wl)}
    ordered = top + [r for r in sort_builds(results, wl) if r.id not in top_pos]     # najpierw do 5 najlepszych, potem reszta
    for r in ordered:
        builds.append({
            "gpu_label": names[r.gpu], "cpu_label": names[r.cpu], "cost": cost(r),
            "recommended": r.id == rec["pick"], "eligible": r.id in ok_ids, "top": top_pos.get(r.id),
            "id": r.id, "gpu": r.gpu, "cpu": r.cpu, "total": r.total, "complete": r.complete, "missing": r.missing,
            "budget": r.budget_pln, "budget_target": rec["target"], "budget_diff": r.budget_diff, "within_budget": r.within_budget,
            "min_psu_watts": r.min_psu_watts, "min_cooler_tdp": r.min_cooler_tdp, "errors": r.errors, "warnings": r.warnings,
            "basket": ({"shop": r.basket.shop, "total": r.basket.total, "shipping": r.basket.shipping,
                        "diff": r.basket_diff} if r.basket else None),
            "parts": {s: (offer_json(o) if o else None) for s, o in r.parts.items()},
        })

    slots = []
    for slot in SLOTS:
        cfg = wl.slots[slot]
        groups = []
        if cfg.mode == "model":
            for m in sorted(cfg.models, key=lambda m: tier(wl, slot, m.id)):
                groups.append({"key": m.id, "label": m.label, "offers": [offer_json(o) for o in rank(ok, wl, slot, model_id=m.id)[:15]],
                               "history": history(conn, m.id, now), "threshold": m.max_price})
        else:
            groups.append({"key": slot, "label": slot, "offers": [offer_json(o) for o in rank(ok, wl, slot)[:15]],
                           "history": history(conn, slot, now), "threshold": cfg.alert_below})
        slots.append({"slot": slot, "mode": cfg.mode, "max_price": cfg.max_price, "groups": groups, "requirements": requirements(wl, slot)})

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
        "generated_at": db.iso(now), "last_run": last_ts, "budget": wl.budget_pln, "recommendation": rec,
        "builds": builds, "slots": slots, "review": review, "status": status, "disabled_shops": disabled, "coupons": coupons,
    }


def export(conn, wl: Watchlist, shops: Shops, now: datetime, out: str | Path = "site/data/data.json") -> Path:
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_data(conn, wl, shops, now), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path
