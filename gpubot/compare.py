"""Skąpiec.pl jako narzędzie do odkrywania sklepów (opcjonalne, ręczne: `python -m gpubot discover-shops`).

Nie jest źródłem cen do alertów (ceny z porównywarek bywają nieaktualne, bez kodów/Omnibus/dostawy).
Służy do jednego: sprawdzić, które sklepy poza naszą listą oferują dany model i po jakiej cenie.
Czytamy tylko strony dozwolone przez robots.txt (kategorie i karty modeli, bez /search, /redirect, sortowania).
Regulamin Skąpca nie został jednoznacznie sprawdzony pod kątem automatycznego pobierania: używaj oszczędnie.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from .config import Watchlist
from .matcher.common import norm
from .scrapers.parse import money_values
from .pepper import SHOP_ALIASES

CATEGORIES = {"gpu": "https://www.skapiec.pl/cat/14-karty-graficzne.html"}
COMP_RE = re.compile(r"^/site/cat/\d+/comp/\d+$")


@dataclass
class ModelPage:
    model_id: str
    title: str
    url: str
    offers: list[tuple[str, float]] = field(default_factory=list)   # (nazwa sklepu, cena)


def parse_category(html: str, base: str) -> list[tuple[str, str]]:
    """(tytuł, adres karty modelu) z listingu kategorii."""
    out, seen = [], set()
    for a in LexborHTMLParser(html).css('a[href*="/site/cat/"]'):
        href = a.attributes.get("href", "")
        path = re.sub(r"^https?://[^/]+", "", href).split("?")[0]
        if not COMP_RE.match(path) or path in seen:
            continue
        title = a.attributes.get("title") or a.text(strip=True)
        if title and len(title) > 8:
            seen.add(path)
            out.append((title, urljoin(base, path)))
    return out


def parse_comparison(html: str) -> list[tuple[str, float]]:
    """(sklep, cena) z karty modelu: nazwa sklepu pochodzi z atrybutu alt logo w wierszu oferty."""
    tree = LexborHTMLParser(html)
    out: dict[str, float] = {}
    for img in tree.css("img[alt]"):
        name = (img.attributes.get("alt") or "").strip()
        if not name or len(name) > 40:
            continue
        node = img
        for _ in range(6):
            node = node.parent
            if node is None:
                break
            alts = {(i.attributes.get("alt") or "").strip() for i in node.css("img[alt]")}
            if len(alts) > 1:      # wyszliśmy poza wiersz jednej oferty
                break
            text = node.text(separator=" ", strip=True).replace(" ,", ",")      # "2 220 ,00 zł" -> "2 220,00 zł"
            vals = money_values(text)
            if vals:
                price = max(v for v, _, _ in vals)       # w wierszu są też koszty dostawy (0-99 zł): cena towaru jest największa
                if name not in out or price < out[name]:
                    out[name] = price
                break
    return sorted(out.items(), key=lambda x: x[1])


def known_shop(name: str) -> str | None:
    n = norm(name).lower()
    for shop, aliases in SHOP_ALIASES.items():
        if any(a == n or a in n for a in aliases):
            return shop
    return None


def _is_model(slot: str, title: str, model_id: str, wl: Watchlist) -> bool:
    """Ten sam matcher co dla ofert (rozróżnia 9070/9070 XT oraz 5060 Ti 8 GB i 16 GB)."""
    from .matcher import evaluate

    m = evaluate(slot, title, wl)
    return m.model_id == model_id and m.status != "rejected"


def discover(fetcher, wl: Watchlist, categories: dict[str, str] | None = None, per_model: int = 1, log=print) -> list[ModelPage]:
    """Dla modeli GPU z watchlisty: znajdź kartę w Skąpcu i zbierz sklepy z cenami."""
    from .scrapers.fetch import FetchError

    pages: list[ModelPage] = []
    for slot, url in (categories or CATEGORIES).items():
        try:
            items = parse_category(fetcher.get(url), url)
        except FetchError as e:
            log(f"Skąpiec: kategoria {slot} pominięta ({str(e)[:80]})")
            continue
        for model in wl.slots[slot].models:
            hits = [(t, u) for t, u in items if _is_model(slot, t, model.id, wl)][:per_model]
            for title, link in hits:
                try:
                    offers = parse_comparison(fetcher.get(link))
                except FetchError as e:
                    log(f"Skąpiec: {title[:40]} pominięty ({str(e)[:60]})")
                    continue
                pages.append(ModelPage(model.id, title, link, offers))
    return pages


def report(pages: list[ModelPage]) -> str:
    lines = ["Skąpiec: sklepy oferujące modele z watchlisty (informacyjnie)"]
    new: dict[str, list[str]] = {}
    for p in pages:
        lines.append(f"\n{p.model_id}: {p.title[:60]}")
        for shop, price in p.offers:
            ours = known_shop(shop)
            lines.append(f"  {'*' if ours else ' '} {shop:<22}{price:>10.2f} zł" + ("" if ours else "   <- poza naszą listą"))
            if not ours:
                new.setdefault(shop, []).append(p.model_id)
    if new:
        lines.append("\nKandydaci na nowe sklepy (każdy wymaga osobnej sprawdzenia robots.txt/blokad i scrapera):")
        for shop, models in sorted(new.items(), key=lambda x: -len(x[1])):
            lines.append(f"  {shop}: {len(models)} modeli")
    return "\n".join(lines)


def save(pages: list[ModelPage], path: str | Path = "data/discovery.json") -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps([p.__dict__ for p in pages], ensure_ascii=False, indent=1), encoding="utf-8")
