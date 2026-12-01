"""Legalna droga do sklepów blokujących boty: oficjalne feedy produktowe z programów partnerskich.

Gdy zdobędziesz feed (np. RTV Euro AGD, Media Expert przez sieć afiliacyjną), wpisz jego adres do zmiennej środowiskowej
(adres zawiera token: traktuj go jak sekret) i włącz wpis w shops.yml (`feeds:`). Obsługiwane formaty XML:
  google - Google Merchant / Google Shopping (RSS z g:price, g:availability, g:link...)
  ceneo  - Ceneo (<offers><o id url price avail><name>...<cat>...)
Feed jest pobierany raz na przebieg i oceniany tym samym matcherem co reszta ofert. Nie omijamy żadnych blokad.
"""
from __future__ import annotations

import io
import os
import re
import xml.etree.ElementTree as ET

import requests

from .config import FeedConfig, Watchlist
from .matcher import evaluate
from .matcher.common import norm
from .models import Offer
from .pepper import SLOT_KEYWORDS
from .pricing import finalize

MAX_BYTES = 120 * 1024 * 1024
G = "{http://base.google.com/ns/1.0}"


def _strip(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _price(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d[\d\s.,]*)", text)
    if not m:
        return None
    raw = m.group(1).replace(" ", "")
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def _in_stock(value: str | None) -> bool:
    v = (value or "").strip().lower()
    if not v:
        return True
    return v in ("in stock", "in_stock", "instock", "1", "true", "tak", "available") or v.startswith("dost")


def iter_items(stream, fmt: str):
    """Strumieniowo: (title, url, price, in_stock, category, shipping, description) z feedu XML."""
    for _, el in ET.iterparse(stream, events=("end",)):
        name = _strip(el.tag)
        if fmt == "google" and name == "item":
            f = {_strip(c.tag): (c.text or "").strip() for c in el}
            ship = None
            for c in el:
                if _strip(c.tag) == "shipping":
                    ship = _price(next((x.text for x in c if _strip(x.tag) == "price"), None))
            yield (f.get("title", ""), f.get("link", ""), _price(f.get("sale_price") or f.get("price")), _in_stock(f.get("availability")),
                   f.get("product_type") or f.get("google_product_category", ""), ship, f.get("description", ""))
            el.clear()
        elif fmt == "ceneo" and name == "o":
            f = {_strip(c.tag): (c.text or "").strip() for c in el}
            attrs = " ".join(f"{a.get('name')}: {(a.text or '').strip()}" for c in el if _strip(c.tag) == "attrs" for a in c)
            yield (f.get("name", ""), el.get("url", ""), _price(el.get("price")), _in_stock(el.get("avail") or el.get("stock")),
                   f.get("cat", ""), None, f"{f.get('desc', '')} {attrs}")
            el.clear()


def _slots_for(title: str, category: str) -> list[str]:
    hay = norm(f"{title} {category}")
    found = [s for s, pat in SLOT_KEYWORDS.items() if re.search(pat, hay, re.I)]
    return found


def parse_feed(stream, cfg: FeedConfig, wl: Watchlist, ts: str, limit_per_slot: int = 400) -> list[Offer]:
    out: list[Offer] = []
    counts: dict[str, int] = {}
    for title, url, price, stock, category, ship, desc in iter_items(stream, cfg.format):
        if not title or not url or price is None or price <= 0:
            continue
        for slot in _slots_for(title, category):
            if counts.get(slot, 0) >= limit_per_slot:
                continue
            m = evaluate(slot, title, wl, desc[:1500])
            if m.status == "rejected":
                continue
            counts[slot] = counts.get(slot, 0) + 1
            o = Offer(shop=cfg.name, slot=slot, title=title, url=url, price_list=price, in_stock=stock, ts=ts, model_id=m.model_id,
                      match_status=m.status, reject_reason=",".join(m.missing), params=m.params, shipping=ship, source="feed")
            out.append(finalize(o, wl.settings["suspicious_promo_pct"]))
    return out


def fetch_feed(cfg: FeedConfig, user_agent: str, get=requests.get) -> bytes | None:
    url = os.environ.get(cfg.url_env)
    if not url:
        return None
    r = get(url, headers={"User-Agent": user_agent}, timeout=120, stream=False)
    if r.status_code != 200:
        raise RuntimeError(f"feed {cfg.name}: HTTP {r.status_code}")      # adres feedu (z tokenem) nie trafia do komunikatu
    if len(r.content) > MAX_BYTES:
        raise RuntimeError(f"feed {cfg.name}: plik zbyt duży")
    return r.content


def load_feeds(feeds: list[FeedConfig], wl: Watchlist, ts: str, user_agent: str, log=print, get=requests.get) -> list[Offer]:
    offers: list[Offer] = []
    for cfg in feeds:
        if not cfg.enabled:
            continue
        try:
            data = fetch_feed(cfg, user_agent, get)
        except (RuntimeError, requests.RequestException) as e:
            log(f"  feed pominięty: {cfg.name}: {type(e).__name__}")
            continue
        if data is None:
            log(f"  feed {cfg.name}: brak zmiennej {cfg.url_env} (pomijam)")
            continue
        try:
            got = parse_feed(io.BytesIO(data), cfg, wl, ts)
        except ET.ParseError:
            log(f"  feed {cfg.name}: niepoprawny XML")
            continue
        log(f"  feed {cfg.name}: {len(got)} ofert")
        offers.extend(got)
    return offers
