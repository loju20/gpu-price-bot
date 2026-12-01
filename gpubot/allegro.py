"""Allegro (opcjonalnie): oficjalne REST API, OAuth client_credentials. Włącza się samo, gdy ustawisz
ALLEGRO_CLIENT_ID i ALLEGRO_CLIENT_SECRET (patrz README). Tylko modele GPU/CPU, tylko oferty „Kup teraz”,
stan „Nowy”, sprzedawcy firmowi lub Super Sprzedawcy. EKSPERYMENTALNE: nie testowane na żywo bez Twoich kluczy.
"""
from __future__ import annotations

import base64
import os
import time

import requests

from .config import Watchlist
from .matcher import evaluate
from .models import Offer
from .pricing import finalize

TOKEN_URL = "https://allegro.pl/auth/oauth/token"
API = "https://api.allegro.pl"
ACCEPT = "application/vnd.allegro.public.v1+json"
CONDITION_PARAM = ("parameter.11323", "11323_1")    # Stan: Nowy


def credentials() -> tuple[str, str] | None:
    cid, sec = os.environ.get("ALLEGRO_CLIENT_ID"), os.environ.get("ALLEGRO_CLIENT_SECRET")
    return (cid, sec) if cid and sec else None


def get_token(cid: str, secret: str, post=requests.post) -> str:
    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    r = post(TOKEN_URL, params={"grant_type": "client_credentials"}, headers={"Authorization": f"Basic {auth}"}, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Allegro: nie udało się uzyskać tokenu (HTTP {r.status_code})")
    return r.json()["access_token"]


def _amount(d) -> float | None:
    try:
        return float(d["amount"])
    except (TypeError, KeyError, ValueError):
        return None


def seller_ok(item: dict) -> bool:
    s = item.get("seller") or {}
    return bool(s.get("company") or s.get("superSeller"))


def item_to_offer(item: dict, slot: str, wl: Watchlist, ts: str) -> Offer | None:
    """Zamienia pozycję z odpowiedzi /offers/listing na Offer (po filtrach i matcherze)."""
    if (item.get("sellingMode") or {}).get("format") != "BUY_NOW" or not seller_ok(item):
        return None
    price = _amount((item.get("sellingMode") or {}).get("price"))
    if price is None or not item.get("name") or not item.get("id"):
        return None
    m = evaluate(slot, item["name"], wl)
    if m.status == "rejected":
        return None
    delivery = item.get("delivery") or {}
    ship = 0.0 if delivery.get("availableForFree") else _amount(delivery.get("lowestPrice"))
    stock = (item.get("stock") or {}).get("available")
    o = Offer(shop="Allegro", slot=slot, title=item["name"], url=f"https://allegro.pl/oferta/{item['id']}", price_list=price,
              in_stock=stock is None or stock > 0, ts=ts, model_id=m.model_id, match_status=m.status,
              reject_reason=",".join(m.missing), params=m.params, shipping=ship, source="api")
    return finalize(o, wl.settings["suspicious_promo_pct"])


def search(token: str, phrase: str, limit: int = 40, get=requests.get) -> list[dict]:
    r = get(f"{API}/offers/listing", params={"phrase": phrase, "sellingMode.format": "BUY_NOW", "sort": "+price",
            CONDITION_PARAM[0]: CONDITION_PARAM[1], "limit": limit},
            headers={"Authorization": f"Bearer {token}", "Accept": ACCEPT}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Allegro: wyszukiwanie '{phrase}' nie powiodło się (HTTP {r.status_code})")
    items = r.json().get("items") or {}
    return list(items.get("regular") or []) + list(items.get("promoted") or [])


def fetch_offers(wl: Watchlist, ts: str, log=print, get=requests.get, post=requests.post, sleep=time.sleep) -> list[Offer]:
    creds = credentials()
    if not creds:
        return []
    try:
        token = get_token(*creds, post=post)
    except RuntimeError as e:
        log(str(e))
        return []
    out: dict[str, Offer] = {}
    searched: set[str] = set()
    for slot in ("gpu", "cpu"):
        for model in wl.slots[slot].models:
            if (slot, model.name) in searched:      # np. RTX 5060 Ti 8 GB i 16 GB: jedno wyszukiwanie, rozróżnia matcher
                continue
            searched.add((slot, model.name))
            try:
                for item in search(token, model.name, get=get):
                    o = item_to_offer(item, slot, wl, ts)
                    if o:
                        out[o.url] = o
            except RuntimeError as e:
                log(str(e))
            sleep(1.0)
    log(f"Allegro: {len(out)} ofert")
    return list(out.values())
