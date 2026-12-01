"""Parsery listingów: JSON-LD ItemList oraz karty produktów w HTML (heurystyka niezależna od klas CSS)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from ..matcher.common import norm

LD_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S | re.I)
MONEY = re.compile(r"(\d{1,3}(?:[\s  ]\d{3})+|\d+)(?:[,.](\d{2}))?\s?(?:zł|zl|PLN)", re.I)
OUT_OF_STOCK = re.compile(r"niedostepn|brak towaru|powiadom o dostep|wyprzedan|chwilowo brak|zapytaj o dostepnosc|wycofan|tymczasowo niedostepn", re.I)
FREE_SHIPPING = re.compile(r"darmowa dostawa|dostawa gratis|bezplatna dostawa", re.I)


@dataclass
class Item:
    title: str
    url: str
    price: float
    in_stock: bool | None = None
    price_before: float | None = None
    shipping: float | None = None
    spec_text: str = ""
    source: str = "css"


def to_float(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[\s  ]", "", str(v)).replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def money_values(text: str) -> list[tuple[float, int, int]]:
    """(kwota, początek, koniec) dla kwot w zł, z pominięciem rat (np. '259,90 zł x 10 rat', '/mies.')."""
    out = []
    for m in MONEY.finditer(text):
        tail = text[m.end(): m.end() + 22].lower()
        head = text[max(0, m.start() - 12): m.start()].lower()
        if re.match(r"\s*(x\s?\d+\s?rat|/\s?mies|na\s?\d+\s?rat|\bx\b)", tail) or "rata" in head or head.rstrip().endswith("od"):
            continue
        val = float(re.sub(r"[\s  ]", "", m.group(1)) + ("." + m.group(2) if m.group(2) else ""))
        out.append((val, m.start(), m.end()))
    return out


# --- JSON-LD ItemList -------------------------------------------------------------------------
def _ld_objects(html: str) -> list[dict]:
    out: list[dict] = []
    for block in LD_RE.findall(html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for obj in data if isinstance(data, list) else [data]:
            if isinstance(obj, dict):
                out.append(obj)
                out.extend(g for g in obj.get("@graph", []) if isinstance(g, dict))
    return out


def _offer_of(item: dict) -> dict:
    off = item.get("offers")
    if isinstance(off, list):
        off = off[0] if off else {}
    return off if isinstance(off, dict) else {}


def _shipping_from_offer(off: dict) -> float | None:
    sd = off.get("shippingDetails")
    if isinstance(sd, dict):
        sd = [sd]
    vals = []
    for d in sd or []:
        rate = d.get("shippingRate") if isinstance(d, dict) else None
        v = to_float(rate.get("value")) if isinstance(rate, dict) else None
        if v is not None:
            vals.append(v)
    return min(vals) if vals else None


def parse_itemlist(html: str, base: str = "") -> list[Item]:
    items: list[Item] = []
    for obj in _ld_objects(html):
        if obj.get("@type") != "ItemList":
            continue
        for el in obj.get("itemListElement", []):
            prod = el.get("item", el) if isinstance(el, dict) else None
            if not isinstance(prod, dict) or not prod.get("name"):
                continue
            off = _offer_of(prod)
            price = to_float(off.get("price") if off.get("price") is not None else off.get("lowPrice"))
            url = prod.get("url") or off.get("url")
            if price is None or not url:
                continue
            avail = str(off.get("availability", ""))
            in_stock = None if not avail else ("InStock" in avail or "LimitedAvailability" in avail)
            if in_stock is None and re.search(r"\bniedostepn\w*\s*$", norm(str(prod["name"])), re.I):
                in_stock = False          # Media Markt dopisuje "niedostępny" do nazwy
            props = prod.get("additionalProperty") or []
            spec = "|".join(f"{p.get('name')}: {p.get('value')}" for p in props if isinstance(p, dict))
            items.append(Item(str(prod["name"]).strip(), urljoin(base, url), price, in_stock, None,
                              _shipping_from_offer(off), spec, "jsonld"))
    return items


# --- karty HTML ------------------------------------------------------------------------------------
def _clean_url(base: str, href: str) -> str:
    u = urlsplit(urljoin(base, href))
    return f"{u.scheme}://{u.netloc}{u.path}"


def _price_marker(text: str) -> tuple[float | None, float | None]:
    m = re.search(r"Cena:\s*(\d{1,3}(?:[\s  ]\d{3})+|\d+)(?:[,.](\d{2}))?\s?zł", text)
    if not m:
        return None, None
    price = float(re.sub(r"[\s  ]", "", m.group(1)) + ("." + m.group(2) if m.group(2) else ""))
    others = [v for v, s, e in money_values(text) if v > price and s < m.start()]
    return price, (others[-1] if others else None)


def _price_first(text: str) -> tuple[float | None, float | None]:
    vals = money_values(text)
    return (vals[0][0], None) if vals else (None, None)


def _price_proshop(text: str) -> tuple[float | None, float | None]:
    """Proshop: 'Normalna cena|677,00 zł||529,00 zł||(430,08 zł)' - w nawiasie cena netto (pomijana)."""
    vals = [(v, s) for v, s, e in money_values(text) if text[max(0, s - 1): s] != "("]
    if not vals:
        return None, None
    if "Normalna cena" in text and len(vals) >= 2:
        return vals[1][0], vals[0][0]
    return vals[0][0], None


PRICE_STRATEGIES = {"marker": _price_marker, "first": _price_first, "proshop": _price_proshop}


def parse_cards(html: str, base: str, href_re: str, price_strategy: str = "marker", max_text: int = 6000) -> list[Item]:
    tree = LexborHTMLParser(html)
    rx = re.compile(href_re)
    anchors = [(a, _clean_url(base, a.attributes["href"])) for a in tree.css("a[href]")
               if rx.search(urlsplit(urljoin(base, a.attributes["href"])).path)]
    price_fn = PRICE_STRATEGIES[price_strategy]
    items: list[Item] = []
    done: set[str] = set()
    for a, url in anchors:
        if url in done:
            continue
        done.add(url)
        node, best = a, a
        for _ in range(14):
            parent = node.parent
            if parent is None or parent.tag in ("body", "html"):
                break
            urls = {_clean_url(base, x.attributes["href"]) for x in parent.css("a[href]")
                    if rx.search(urlsplit(urljoin(base, x.attributes["href"])).path)}
            if len(urls) > 1:
                break
            node = parent
            if price_fn(node.text(separator="|", strip=True))[0] is not None:
                best = node
        text = best.text(separator="|", strip=True)[:max_text]
        price, before = price_fn(text)
        if price is None:
            continue
        title = ""
        for sel in ("h2", "h3", "h4"):
            h = best.css_first(sel)
            if h is not None and h.text(strip=True):
                title = h.text(strip=True)
                break
        title = title or a.attributes.get("title") or a.text(strip=True)
        if not title:
            continue
        tn = norm(text)
        in_stock = False if OUT_OF_STOCK.search(tn) else True
        shipping = 0.0 if FREE_SHIPPING.search(tn) else None
        items.append(Item(title.strip(), url, price, in_stock, before, shipping, text, "css"))
    return items
