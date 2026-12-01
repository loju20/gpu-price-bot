"""Ręczne oferty ze sklepów, których bot nie może pobierać (np. RTV Euro AGD, Media Expert: 403 dla botów).

Wpisujesz je do manual_offers.yml (cena ze strony sklepu + data sprawdzenia). Bot ocenia je tym samym matcherem
co oferty z listingów, ale NIE odwiedza tych sklepów. Oferta starsza niż max_age_days jest pomijana (ceny szybko się zmieniają).
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from .config import SLOTS, Watchlist
from .matcher import evaluate
from .models import Offer
from .pricing import finalize


class ManualError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("Błędy w manual_offers.yml:\n- " + "\n- ".join(errors))


def load_offers(wl: Watchlist, path: str | Path = "manual_offers.yml", ts: str = "", today: date | None = None,
                log=print) -> list[Offer]:
    p = Path(path)
    if not p.is_file():
        return []
    today = today or datetime.now(timezone.utc).date()
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ManualError([f"niepoprawny YAML ({e})"]) from None
    max_age = data.get("max_age_days", 7)
    if not isinstance(max_age, int) or max_age < 1:
        raise ManualError(["max_age_days musi być liczbą całkowitą >= 1"])
    err: list[str] = []
    out: list[Offer] = []
    for i, raw in enumerate(data.get("offers") or []):
        where = f"offers[{i}]"
        if not isinstance(raw, dict):
            err.append(f"{where}: oczekiwano słownika")
            continue
        slot, price = raw.get("slot"), raw.get("price")
        if slot not in SLOTS:
            err.append(f"{where}.slot: dozwolone {', '.join(SLOTS)} (jest: {slot!r})")
        if not isinstance(price, (int, float)) or isinstance(price, bool) or price <= 0:
            err.append(f"{where}.price: oczekiwano liczby > 0")
        for k in ("shop", "title", "url"):
            if not raw.get(k):
                err.append(f"{where}.{k}: pole wymagane")
        if raw.get("url") and urlsplit(str(raw["url"])).scheme != "https":
            err.append(f"{where}.url: adres musi zaczynać się od https://")
        checked = raw.get("checked")
        try:
            checked_d = checked if isinstance(checked, date) else date.fromisoformat(str(checked))
        except ValueError:
            err.append(f"{where}.checked: data sprawdzenia w formacie RRRR-MM-DD (jest: {checked!r})")
            continue
        for k in ("shipping", "lowest_30d", "price_before"):
            v = raw.get(k)
            if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0):
                err.append(f"{where}.{k}: liczba >= 0 lub puste")
        if err and any(e.startswith(where) for e in err):
            continue
        age = (today - checked_d).days
        if age > max_age:
            log(f"  ręczna oferta pominięta (sprawdzona {age} dni temu, limit {max_age}): {raw['shop']} - {str(raw['title'])[:50]}")
            continue
        m = evaluate(slot, str(raw["title"]), wl, str(raw.get("spec", "")))
        if m.status == "rejected":
            log(f"  ręczna oferta odrzucona przez matcher ({m.reason}): {str(raw['title'])[:60]}")
            continue
        o = Offer(shop=str(raw["shop"]), slot=slot, title=str(raw["title"]), url=str(raw["url"]), price_list=float(price),
                  in_stock=bool(raw.get("in_stock", True)), ts=ts, model_id=m.model_id, match_status=m.status,
                  reject_reason=",".join(m.missing), params={**m.params, "manual_checked": checked_d.isoformat()},
                  lowest_30d=raw.get("lowest_30d"), price_before=raw.get("price_before"), shipping=raw.get("shipping"),
                  source="manual")
        out.append(finalize(o, wl.settings["suspicious_promo_pct"]))
    if err:
        raise ManualError(err)
    return out
