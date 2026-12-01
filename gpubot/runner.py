"""Przebieg bota: pobranie listingów -> matcher -> ceny -> zwycięzcy (strona produktu) -> baza."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime

from . import db
from .builds import BuildResult, evaluate_all, psu_min_watts
from .config import SLOTS, ShopConfig, Shops, Watchlist
from .matcher import evaluate
from .models import Offer
from .pricing import finalize
from .ranking import best, rank
from .scrapers.fetch import Blocked, Fetcher, FetchError, RobotsDisallowed
from .scrapers.parse import Item
from .scrapers.product import parse_product_page
from .scrapers.profiles import PROFILES, page_url, parse_listing


@dataclass
class RunStat:
    shop: str
    slot: str
    status: str = "ok"            # ok | partial | blocked | robots | error
    pages: int = 0
    items: int = 0
    ok: int = 0
    review: int = 0
    rejected: int = 0
    seconds: float = 0.0
    note: str = ""


@dataclass
class ScrapeResult:
    offers: list[Offer] = field(default_factory=list)
    stats: list[RunStat] = field(default_factory=list)


def item_to_offer(shop: str, slot: str, item: Item, wl: Watchlist, ts: str) -> Offer | None:
    extra = item.spec_text if item.spec_text and item.spec_text != item.title else ""
    m = evaluate(slot, item.title, wl, extra)
    if m.status == "rejected":
        return None
    o = Offer(shop=shop, slot=slot, title=item.title, url=item.url, price_list=item.price,
              in_stock=True if item.in_stock is None else item.in_stock, ts=ts, model_id=m.model_id,
              match_status=m.status, reject_reason=",".join(m.missing), params=m.params,
              price_before=item.price_before, shipping=item.shipping, source=item.source)
    return finalize(o, wl.settings["suspicious_promo_pct"])


def scrape_shop_slot(fetcher: Fetcher, shop: ShopConfig, slot: str, wl: Watchlist, ts: str,
                     log=lambda s: None) -> tuple[list[Offer], RunStat]:
    stat = RunStat(shop.name, slot)
    profile = PROFILES.get(shop.name)
    base = shop.categories[slot]
    if profile is None:
        stat.status, stat.note = "error", "brak profilu parsera dla sklepu"
        return [], stat
    t0 = time.time()
    offers: dict[str, Offer] = {}
    seen_urls: set[str] = set()
    for n in range(1, shop.max_pages + 1):
        url = page_url(profile, base, n)
        if url is None:
            break
        try:
            html = fetcher.get(url)
        except Blocked as e:
            stat.status, stat.note = ("blocked" if n == 1 else "partial"), str(e)[:120]
            break
        except RobotsDisallowed:
            stat.status, stat.note = ("robots" if n == 1 else "partial"), f"robots.txt zabrania {url}"
            break
        except FetchError as e:
            stat.status, stat.note = ("error" if n == 1 else "partial"), str(e)[:120]
            break
        items = parse_listing(profile, html, url)
        new = [i for i in items if i.url not in seen_urls]
        if not new:
            if n == 1:
                stat.status, stat.note = "error", "pusty listing (zmiana HTML?)"
            break
        stat.pages += 1
        seen_urls.update(i.url for i in new)
        stat.items += len(new)
        for it in new:
            o = item_to_offer(shop.name, slot, it, wl, ts)
            if o is None:
                stat.rejected += 1
            else:
                offers[o.url] = o
                stat.ok += o.match_status == "ok"
                stat.review += o.match_status == "review"
    stat.seconds = round(time.time() - t0, 1)
    log(f"  {shop.name}/{slot}: {stat.status} stron={stat.pages} pozycji={stat.items} ok={stat.ok} review={stat.review}")
    return list(offers.values()), stat


def scrape(wl: Watchlist, shops: Shops, fetcher: Fetcher, ts: str, only_shops: list[str] | None = None,
           only_slots: list[str] | None = None, log=print) -> ScrapeResult:
    res = ScrapeResult()
    for shop in shops.enabled():
        if only_shops and shop.name not in only_shops:
            continue
        log(f"[{shop.name}]")
        for slot in SLOTS:
            if slot not in shop.categories or (only_slots and slot not in only_slots):
                continue
            offers, stat = scrape_shop_slot(fetcher, shop, slot, wl, ts, log)
            res.offers.extend(offers)
            res.stats.append(stat)
            if stat.status == "blocked":
                log(f"  {shop.name}: blokada ({stat.note}) - pomijam resztę sklepu w tym przebiegu")
                break
    return res


def winners(offers: list[Offer], wl: Watchlist, top: int = 2) -> list[Offer]:
    """Oferty warte pobrania strony produktu: top N per model (gpu/cpu) i per slot (reszta), także dla PSU wg wariantów."""
    out: dict[str, Offer] = {}
    for slot in SLOTS:
        if slot in ("gpu", "cpu"):
            for m in wl.slots[slot].models:
                for o in rank(offers, wl, slot, model_id=m.id)[:top]:
                    out[o.url] = o
        elif slot == "psu":
            for b in wl.builds:
                for o in rank(offers, wl, slot, min_watts=psu_min_watts(wl, b.gpu))[:top]:
                    out[o.url] = o
        else:
            for o in rank(offers, wl, slot)[:top]:
                out[o.url] = o
    return list(out.values())


def enrich(fetcher: Fetcher, offers: list[Offer], wl: Watchlist, log=print) -> int:
    n = 0
    for o in winners(offers, wl, top=2):
        try:
            info = parse_product_page(fetcher.get(o.url))
        except FetchError as e:
            log(f"  strona produktu pominięta ({o.shop}): {str(e)[:80]}")
            continue
        if info.in_stock is not None:
            o.in_stock = info.in_stock
        if info.shipping is not None:
            o.shipping = info.shipping
        if info.lowest_30d is not None:
            o.lowest_30d = info.lowest_30d
        if info.code and info.price_with_code:
            o.code, o.price_with_code, o.code_source = info.code, info.price_with_code, "shop"
            o.code_valid_until, o.code_conditions = info.code_valid_until, info.code_conditions
        finalize(o, wl.settings["suspicious_promo_pct"])
        n += 1
    return n


def save_run(conn, ts: str, result: ScrapeResult, wl: Watchlist) -> int:
    for s in result.stats:
        db.record_run(conn, ts, s.shop, s.slot, s.status, s.ok + s.review, s.seconds, s.note)
    return db.save_offers(conn, result.offers, wl.settings["candidates_per_shop_slot"])


def now_ts() -> tuple[datetime, str]:
    n = datetime.utcnow().replace(microsecond=0)
    return n, db.iso(n)
