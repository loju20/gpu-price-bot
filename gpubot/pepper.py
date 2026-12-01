"""Pepper.pl (RSS): kody rabatowe jako 'niezweryfikowane'. Nie obniżają price_effective, tylko są pokazywane obok."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime

from .config import SLOTS, Watchlist
from .matcher.common import norm
from .matcher.slots import match_model
from .models import Offer

# Oficjalne kanały RSS Pepper.pl (robots.txt dopuszcza /rss/); 30 najnowszych wpisów na kanał
FEEDS = ["https://www.pepper.pl/rss/nowe", "https://www.pepper.pl/rss/kupony"]
NS = {"pepper": "http://www.pepper.com/rss"}

SHOP_ALIASES = {
    "x-kom": ["x-kom", "xkom"],
    "al.to": ["al.to", "alto"],
    "Morele": ["morele", "morele.net"],
    "Komputronik": ["komputronik"],
    "Proshop": ["proshop"],
    "Sferis": ["sferis"],
    "Media Markt": ["media markt", "mediamarkt"],
    "Neonet": ["neonet"],
}
SLOT_KEYWORDS = {
    "gpu": r"karta graficzna|karty graficzne|geforce|radeon|\brtx\b|\brx ?\d{4}",
    "cpu": r"procesor|ryzen",
    "mb": r"plyta glowna|plyty glowne",
    "ram": r"pamiec ram|pamieci ram|\bddr5\b|\bram\b",
    "ssd": r"\bssd\b|dysk m\.?2|nvme",
    "psu": r"zasilacz",
    "cooler": r"chlodzenie|chlodzenia",
    "case": r"obudow",
}
CODE_RE = re.compile(r"(?:\bkod(?:em|u)?|\bcode)\s*[:\-]?\s*[\"„”']?([A-Z0-9][A-Z0-9_-]{3,19})\b")
CODE_STOPWORDS = {"MWZ", "PLN", "ZLOTYCH", "RABAT", "RABATU", "VAT", "ZAKUP", "APLIKACJI", "SKLEP", "WWW", "HTTP", "HTTPS", "KOSZYKU", "KOSZYKA"}
PERCENT_RE = re.compile(r"-?\s?(\d{1,2})\s?%")
AMOUNT_RE = re.compile(r"(\d{2,5})\s?zl\s+rabat|rabat\w*\s+(\d{2,5})\s?zl|-\s?(\d{2,5})\s?zl", re.I)
MWZ_RE = re.compile(r"(?:mwz|min\w*\.?\s*(?:wartosc\w*\s*)?(?:zamowienia|koszyka)?|od)\s*(\d{2,6})\s?zl", re.I)
UNTIL_RE = re.compile(r"\bdo\s+(\d{1,2})[.\-/](\d{1,2})(?:[.\-/](\d{4}))?")


@dataclass
class Coupon:
    shop: str
    slot: str | None            # None = kod ogólny w sklepie
    model_id: str | None
    code: str
    title: str
    url: str
    published: str = ""
    percent: int | None = None
    amount: int | None = None
    min_order: int | None = None
    valid_until: str | None = None
    verified: bool = False       # zawsze False - to dane ze społeczności
    conditions: str = ""


def _text(raw_html: str) -> str:
    t = re.sub(r"<[^>]+>", " ", raw_html or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def detect_shop(merchant: str, text: str) -> str | None:
    hay = norm(f"{merchant} {text}").lower()
    for shop, aliases in SHOP_ALIASES.items():
        if any(re.search(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", hay) for a in aliases):
            return shop
    return None


def detect_slot(text: str, wl: Watchlist) -> tuple[str | None, str | None]:
    t = norm(text)
    for slot in ("gpu", "cpu"):
        for m in wl.slots[slot].models:
            if match_model(t, m):
                return slot, m.id
    import re as _re
    for slot, pat in SLOT_KEYWORDS.items():
        if _re.search(pat, t, _re.I):
            return slot, None
    return None, None


def _valid_until(text: str, today: date) -> str | None:
    m = UNTIL_RE.search(norm(text))
    if not m:
        return None
    d, mo = int(m.group(1)), int(m.group(2))
    y = int(m.group(3)) if m.group(3) else today.year
    try:
        dt = date(y, mo, d)
    except ValueError:
        return None
    if not m.group(3) and dt < today:
        dt = date(y + 1, mo, d)
    return dt.isoformat()


def parse_feed(xml_text: str, wl: Watchlist, today: date | None = None) -> list[Coupon]:
    today = today or datetime.now(timezone.utc).replace(tzinfo=None).date()
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out: list[Coupon] = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        desc = _text(it.findtext("description") or "")
        link = (it.findtext("link") or "").strip()
        merch = it.find("pepper:merchant", NS)
        merchant = merch.get("name", "") if merch is not None else ""
        body = f"{title}. {desc}"
        shop = detect_shop(merchant, title)
        if shop is None:
            continue
        m = CODE_RE.search(body)
        if not m or m.group(1) in CODE_STOPWORDS or not re.search(r"\d|[A-Z]{4}", m.group(1)):
            continue
        slot, model_id = detect_slot(body, wl)
        pct = PERCENT_RE.search(title) or PERCENT_RE.search(desc)
        amt = AMOUNT_RE.search(norm(body))
        mwz = MWZ_RE.search(norm(body))
        pub = ""
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate") or "").date().isoformat()
        except (TypeError, ValueError):
            pass
        until = _valid_until(body, today)
        if until and date.fromisoformat(until) < today:
            continue                              # wygasły
        cond = f"min. zamówienie {mwz.group(1)} zł" if mwz else ""
        out.append(Coupon(shop, slot, model_id, m.group(1), title[:140], link, pub,
                          int(pct.group(1)) if pct else None,
                          int(next(g for g in amt.groups() if g)) if amt else None,
                          int(mwz.group(1)) if mwz else None, until, False, cond))
    return out


def attach(offers: list[Offer], coupons: list[Coupon]) -> int:
    """Dopisuje niezweryfikowane kody do ofert (tylko informacyjnie: price_effective się nie zmienia).
    Oferta ze zweryfikowanym kodem sklepu zostaje bez zmian."""
    n = 0
    for o in offers:
        if o.code_source == "shop":
            continue
        for c in coupons:
            if c.shop != o.shop:
                continue
            same_slot = c.slot == o.slot and (c.model_id is None or c.model_id == o.model_id)
            if not (same_slot or c.slot is None):
                continue
            if c.min_order and o.price_best and o.price_best < c.min_order:
                continue
            o.code, o.code_source = c.code, "pepper_unverified"
            o.code_valid_until, o.code_conditions = c.valid_until, (c.conditions + " | " + c.url).strip(" |")
            if c.percent and not c.amount:
                o.price_with_code = round(o.price_list * (1 - c.percent / 100), 2)   # tylko do wyświetlenia
            elif c.amount:
                o.price_with_code = round(max(o.price_list - c.amount, 0), 2)
            n += 1
            break
    return n


def fetch_coupons(fetcher, wl: Watchlist, feeds: list[str] | None = None, log=print) -> list[Coupon]:
    from .scrapers.fetch import FetchError

    out: list[Coupon] = []
    for url in feeds or FEEDS:
        try:
            out.extend(parse_feed(fetcher.get(url), wl))
        except FetchError as e:
            log(f"  Pepper: pominięto {url}: {str(e)[:80]}")
    uniq = {(c.shop, c.code, c.url): c for c in out}
    return list(uniq.values())
