"""Skąpiec.pl jako źródło cen z DUŻYCH sklepów, do których bot nie ma bezpośredniego dostępu
(x-kom/Komputronik/Proshop blokują serwery GitHuba, Media Expert/RTV Euro AGD blokują boty, Amazon zabrania scrapingu).

Czytamy tylko strony dozwolone przez robots.txt Skąpca: listingi kategorii (z filtrami w ścieżce) i karty produktów.
Z karty produktu bierzemy ceny wybranych dużych sklepów. Link w ofercie prowadzi przez przekierowanie Skąpca do sklepu
(bot go nie otwiera). Ceny z porównywarki mogą być lekko opóźnione, a koszt dostawy jest nieznany: oferta ma to oznaczone.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from .config import Watchlist
from .matcher import evaluate
from .matcher.common import norm
from .models import Offer
from .pricing import finalize
from .scrapers.parse import money_values

BASE = "https://www.skapiec.pl"
# slot -> (adres listingu, ile stron); RAM od razu z filtrami pod zestaw 2x16 GB DDR5 6000
CATEGORIES: dict[str, tuple[str, int]] = {
    "gpu": (f"{BASE}/cat/14-karty-graficzne.html", 4),
    "cpu": (f"{BASE}/cat/1-procesory.html", 3),
    "ram": (f"{BASE}/cat/7-pamieci-ram/typ:ddr5/pojemnosc:32gb/czestotliwosc:6000mhz/liczba-modulow:2", 1),
    "mb": (f"{BASE}/cat/13-plyty-glowne.html", 2),
    "ssd": (f"{BASE}/cat/3124-dyski-ssd/format:m-2/pojemnosc:1tb/typ-dysku:wewnetrzny", 2),
    "psu": (f"{BASE}/cat/37-zasilacze-komputerowe/certyfikat-80-plus:80-plus-gold/modularnosc:tak/standard:atx", 2),
    "case": (f"{BASE}/cat/11-obudowy.html", 2),
}
# Tylko duże, znane sklepy (wzorzec nazwy ze Skąpca -> nazwa w bocie)
BIG_SHOPS: list[tuple[str, str]] = [
    (r"x-?kom", "x-kom"), (r"komputronik", "Komputronik"), (r"proshop", "Proshop"),
    (r"media ?expert", "Media Expert"), (r"rtv ?euro|euro\.com", "RTV Euro AGD"), (r"ole ?ole", "OleOle!"),
    (r"amazon", "Amazon.pl"), (r"media ?markt", "Media Markt"), (r"morele", "Morele"), (r"neonet", "Neonet"),
    (r"sferis", "Sferis"), (r"\bal\.to\b", "al.to"), (r"avans", "Avans"), (r"electro\.pl", "Electro.pl"), (r"empik", "Empik"),
]
# Dodatkowe listingi (Skąpiec nie każdemu zestawowi przypisuje częstotliwość; matcher i tak sprawdza 6000 MHz)
EXTRA_LISTINGS: dict[str, list[tuple[str, int]]] = {
    "ram": [(f"{BASE}/cat/7-pamieci-ram/typ:ddr5/pojemnosc:32gb/liczba-modulow:2", 2)],
}
COMP_RE = re.compile(r"^/site/cat/\d+/comp/\d+$")


@dataclass
class Listed:
    title: str
    url: str
    price_from: float | None


def big_shop(name: str) -> str | None:
    n = norm(name).lower()
    for pat, display in BIG_SHOPS:
        if re.search(pat, n):
            return display
    return None


def page_url(base: str, n: int) -> str:
    if n == 1:
        return base
    return (base[:-5] if base.endswith(".html") else base) + f"/page/{n}"


def parse_listing(html: str, base: str) -> list[Listed]:
    """Pozycje listingu: tytuł, adres karty produktu i cena 'od' (gdy jest)."""
    tree = LexborHTMLParser(html)
    out: dict[str, Listed] = {}
    for a in tree.css('a[href*="/site/cat/"]'):
        path = re.sub(r"^https?://[^/]+", "", a.attributes.get("href", "")).split("?")[0]
        if not COMP_RE.match(path):
            continue
        url = urljoin(base, path)
        title = (a.attributes.get("title") or a.text(strip=True) or "").strip()
        node, price = a, None
        for _ in range(6):
            node = node.parent
            if node is None:
                break
            text = node.text(separator=" ", strip=True).replace(" ,", ",")
            vals = money_values(re.sub(r"\bod\s+", "", text))      # na Skąpcu "od 4 299 zł" to najniższa cena, nie rata
            if vals:
                price = min(v for v, _, _ in vals)
                break
        prev = out.get(url)
        if prev is None or (len(title) > len(prev.title)):
            out[url] = Listed(title or (prev.title if prev else ""), url, price if price is not None else (prev.price_from if prev else None))
    return [x for x in out.values() if len(x.title) > 8]


def parse_offers(html: str) -> list[tuple[str, float, str | None]]:
    """(sklep, cena, link przekierowania) z karty produktu. Nazwa sklepu pochodzi z atrybutu alt logo w wierszu oferty."""
    tree = LexborHTMLParser(html)
    out: dict[str, tuple[float, str | None]] = {}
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
            if len(alts) > 1:
                break
            vals = money_values(node.text(separator=" ", strip=True).replace(" ,", ","))
            if vals:
                price = max(v for v, _, _ in vals)          # w wierszu są też koszty dostawy: cena towaru jest największa
                link = None
                for a in node.css('a[href*="/site/red/"]'):
                    link = urljoin(BASE, a.attributes["href"].replace("&amp;", "&"))
                    break
                if name not in out or price < out[name][0]:
                    out[name] = (price, link)
                break
    return [(n, p, l) for n, (p, l) in out.items()]


def spec_text(html: str, limit: int = 4000) -> str:
    """Tekst specyfikacji technicznej z karty produktu (tabele/listy parametrów)."""
    from .scrapers.product import extract_spec_text

    return extract_spec_text(LexborHTMLParser(html), limit)


def pick_candidates(slot: str, items: list[Listed], wl: Watchlist, per_model: int = 2, per_slot: int = 6) -> list[tuple[Listed, object]]:
    """Pozycje pasujące do watchlisty (status ok). Modele: do per_model najtańszych na model; reszta: per_slot najtańszych."""
    matched = []
    for it in items:
        m = evaluate(slot, it.title, wl)
        # części "spec" (SSD, zasilacz...): tytuły rzadko mają wszystkie parametry, więc bierzemy też "do weryfikacji"
        # i oceniamy ponownie po specyfikacji z karty produktu (pobieranej i tak)
        if m.status == "ok" or (slot not in ("gpu", "cpu") and m.status == "review"):
            matched.append((it, m))
    matched.sort(key=lambda x: x[0].price_from if x[0].price_from is not None else 1e12)
    if slot in ("gpu", "cpu"):
        out, count = [], {}
        for it, m in matched:
            if count.get(m.model_id, 0) < per_model:
                out.append((it, m))
                count[m.model_id] = count.get(m.model_id, 0) + 1
        return out
    return matched[:per_slot]


def sanity_filter(sk_offers: list[Offer], direct_offers: list[Offer], ratio: float = 0.75, min_direct: int = 3, log=print) -> list[Offer]:
    """Odrzuca ceny ze Skąpca podejrzanie niskie względem cen z bezpośrednio pobranych sklepów (ta sama grupa: model albo slot).

    Porównywarki mają czasem błędne lub nieaktualne ceny (np. RAM za 752 zł zamiast około 2200 zł). Gdy mamy co najmniej
    min_direct własnych ofert w grupie, oferta ze Skąpca tańsza niż ratio x mediana z nich jest pomijana."""
    import statistics

    groups: dict[str, list[float]] = {}
    for o in direct_offers:
        if o.match_status == "ok" and o.in_stock and o.price_effective is not None and o.source != "skapiec":
            groups.setdefault(o.group_key, []).append(o.price_effective)
    kept: list[Offer] = []
    for o in sk_offers:
        ref = groups.get(o.group_key, [])
        if len(ref) >= min_direct:
            med = statistics.median(ref)
            if o.price_effective < ratio * med:
                log(f"  Skąpiec: odrzucona cena {o.price_effective:.0f} zł ({o.shop}, {o.title[:40]}): poniżej {ratio:.0%} mediany {med:.0f} zł z własnych ofert")
                continue
        kept.append(o)
    return kept


def fetch_offers(fetcher, wl: Watchlist, ts: str, skip_shops: set[str], max_comp_pages: int = 40, log=print) -> tuple[list[Offer], dict[str, int]]:
    """Oferty dużych sklepów spoza skip_shops (tych, które bot pobrał bezpośrednio). Zwraca też liczbę ofert per slot."""
    from .scrapers.fetch import FetchError

    offers: dict[tuple[str, str], Offer] = {}
    per_slot: dict[str, int] = {}
    budget = max_comp_pages
    for slot, first in CATEGORIES.items():
        items: list[Listed] = []
        seen: set[str] = set()
        for base, pages in [first] + EXTRA_LISTINGS.get(slot, []):
            for n in range(1, pages + 1):
                try:
                    got = parse_listing(fetcher.get(page_url(base, n)), base)
                except FetchError as e:
                    log(f"  Skąpiec {slot}: listing pominięty ({str(e)[:60]})")
                    break
                got = [g for g in got if g.url not in seen]
                if not got:
                    break
                seen.update(g.url for g in got)
                items.extend(got)
        for it, m in pick_candidates(slot, items, wl):
            if budget <= 0:
                break
            budget -= 1
            try:
                html = fetcher.get(it.url)
            except FetchError as e:
                log(f"  Skąpiec: karta pominięta ({str(e)[:60]})")
                continue
            if slot not in ("gpu", "cpu"):
                m = evaluate(slot, it.title, wl, spec_text(html))
                if m.status != "ok":
                    continue                     # po specyfikacji nadal brak danych albo niezgodne: nie proponujemy
            rows = parse_offers(html)
            prices = sorted(p for _, p, _ in rows if p > 0)
            median = prices[len(prices) // 2] if prices else 0
            for name, price, link in rows:
                shop = big_shop(name)
                if shop is None or shop in skip_shops or price <= 0:
                    continue
                if len(prices) >= 3 and price < 0.6 * median:
                    log(f"  Skąpiec: pominięta podejrzanie niska cena {price:.0f} zł ({shop}, mediana {median:.0f} zł): {it.title[:40]}")
                    continue                     # najpewniej błąd danych porównywarki albo inny wariant produktu
                key = (shop, it.url)
                if key in offers and offers[key].price_list <= price:
                    continue
                o = Offer(shop=f"{shop} (Skąpiec)", slot=slot, title=it.title, url=link or it.url, price_list=price, in_stock=True,
                          ts=ts, model_id=m.model_id, match_status="ok", params={**m.params, "via": "skapiec", "compare_url": it.url},
                          shipping=None, source="skapiec")
                offers[key] = finalize(o, wl.settings["suspicious_promo_pct"])
        per_slot[slot] = sum(1 for (s, u), o in offers.items() if o.slot == slot)
    log(f"Skąpiec: {len(offers)} ofert z dużych sklepów bez bezpośredniego dostępu")
    return list(offers.values()), per_slot
