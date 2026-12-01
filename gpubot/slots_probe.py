"""Sonda slotów (etap 1b): sklep × slot zestawu.

Uczciwy User-Agent, robots.txt, 1 zapytanie naraz, odstęp >= 3 s. Bez przeglądarki, bez maskowania.
Dla każdej pary: status, ItemList, sygnały parametrów w treści listingu, próbka 1 strony produktu
(JSON-LD Product, parametry techniczne), obecność linku do kolejnej strony i czy robots go dopuszcza.
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

from .robots import Robots

UA = "gpu-price-bot/0.1 (hobby, non-commercial price monitor; +https://github.com/loju20/gpu-price-bot)"
HEADERS = {"User-Agent": UA, "Accept-Language": "pl-PL,pl;q=0.9", "Accept": "text/html,application/xhtml+xml"}
CACHE = Path("data/cache/slots")
DELAY = 3.0

SLOTS = ["gpu", "cpu", "mb", "ram", "ssd", "psu", "cooler", "case"]

# Adresy kategorii (znalezione w sitemapach/nawigacji sklepów; None = sklep nie ma takiej kategorii)
TARGETS: dict[str, dict[str, str | None]] = {
    "x-kom": {
        "gpu": "https://www.x-kom.pl/g-5/c/345-karty-graficzne.html",
        "cpu": "https://www.x-kom.pl/g-5/c/11-procesory.html",
        "mb": "https://www.x-kom.pl/g-5/c/14-plyty-glowne.html",
        "ram": "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html",
        "ssd": "https://www.x-kom.pl/g-5/c/1779-dyski-ssd.html",
        "psu": "https://www.x-kom.pl/g-5/c/2493-zasilacze-komputerowe.html",
        "cooler": "https://www.x-kom.pl/g-5/c/105-chlodzenia-procesorow.html",
        "case": "https://www.x-kom.pl/g-5/c/388-obudowy-komputerowe.html",
    },
    "al.to": {
        "gpu": "https://www.al.to/g-68/c/345-karty-graficzne.html",
        "cpu": "https://www.al.to/g-68/c/11-procesory.html",
        "mb": "https://www.al.to/g-68/c/14-plyty-glowne.html",
        "ram": "https://www.al.to/g-68/c/3402-pamieci-ram-ddr5.html",
        "ssd": "https://www.al.to/g-68/c/1779-dyski-ssd.html",
        "psu": "https://www.al.to/g-68/c/2493-zasilacze-komputerowe.html",
        "cooler": "https://www.al.to/g-68/c/105-chlodzenia-procesorow.html",
        "case": "https://www.al.to/g-68/c/388-obudowy-komputerowe.html",
    },
    "Morele": {
        "gpu": "https://www.morele.net/kategoria/karty-graficzne-12/",
        "cpu": "https://www.morele.net/kategoria/procesory-45/",
        "mb": "https://www.morele.net/kategoria/plyty-glowne-42/",
        "ram": "https://www.morele.net/kategoria/pamieci-ram-38/",
        "ssd": "https://www.morele.net/kategoria/dyski-ssd-518/",
        "psu": "https://www.morele.net/kategoria/zasilacze-komputerowe-61/",
        "cooler": "https://www.morele.net/kategoria/chlodzenie-cpu-633/",
        "case": "https://www.morele.net/kategoria/obudowy-33/",
    },
    "Komputronik": {
        "gpu": "https://www.komputronik.pl/category/1099/karty-graficzne.html",
        "cpu": "https://www.komputronik.pl/category/401/procesory.html",
        "mb": "https://www.komputronik.pl/category/757/plyty-glowne.html",
        "ram": "https://www.komputronik.pl/category/437/pamiec-ram.html",
        "ssd": "https://www.komputronik.pl/category/857/dyski-ssd.html",
        "psu": "https://www.komputronik.pl/category/2869/zasilacze-komputerowe.html",
        "cooler": "https://www.komputronik.pl/category/3215/chlodzenie.html",
        "case": "https://www.komputronik.pl/category/2701/obudowy-komputerowe.html",
    },
    "Proshop": {
        "gpu": "https://www.proshop.pl/Karta-graficzna",
        "cpu": "https://www.proshop.pl/Procesor",
        "mb": "https://www.proshop.pl/Plyta-glowna",
        "ram": "https://www.proshop.pl/RAM",
        "ssd": "https://www.proshop.pl/Dysk-SSD",
        "psu": "https://www.proshop.pl/Zasilacz-do-komputera",
        "cooler": "https://www.proshop.pl/Chlodzenie-CPU",
        "case": "https://www.proshop.pl/Obudowa-komputerowa",
    },
    "Sferis": {
        "gpu": "https://www.sferis.pl/karty-graficzne-2889",
        "cpu": "https://www.sferis.pl/procesory-2895",
        "mb": "https://www.sferis.pl/plyty-glowne-2894",
        "ram": "https://www.sferis.pl/pamieci-ram-2893",
        "ssd": "https://www.sferis.pl/dyski-ssd-2900",
        "psu": "https://www.sferis.pl/zasilacze-pc-2896",
        "cooler": "https://www.sferis.pl/chlodzenie-komputerowe-2887",
        "case": "https://www.sferis.pl/obudowy-komputerowe-2892",
    },
    "Media Markt": {
        "gpu": "https://mediamarkt.pl/e/karty-graficzne-nvidia-rtx-5060-ti",
        "cpu": None,
        "mb": "https://mediamarkt.pl/e/plyty-glowne-do-komputerow",
        "ram": "https://mediamarkt.pl/e/pamiec-ram-ddr5-32-gb",
        "ssd": "https://mediamarkt.pl/e/dyski-m-2-ssd",
        "psu": None,
        "cooler": None,
        "case": "https://mediamarkt.pl/e/obudowy-atx-do-komputera",
    },
    "Neonet": {
        "gpu": "https://www.neonet.pl/g-7/c/4827-karty-graficzne.html",
        "cpu": "https://www.neonet.pl/g-7/c/4719-procesory.html",
        "mb": "https://www.neonet.pl/g-7/c/4717-plyty-glowne.html",
        "ram": "https://www.neonet.pl/g-7/c/4828-pamieci-ram.html",
        "ssd": "https://www.neonet.pl/g-8/c/4848-dyski-ssd.html",
        "psu": "https://www.neonet.pl/g-7/c/4831-zasilacze-komputerowe.html",
        "cooler": "https://www.neonet.pl/g-7/c/4830-chlodzenia-komputerowe.html",
        "case": "https://www.neonet.pl/g-7/c/4829-obudowy-komputerowe.html",
    },
}

# Sygnały parametrów, które chcemy widzieć na listingu / stronie produktu.
SIGNALS: dict[str, dict[str, str]] = {
    "gpu": {"model": r"RTX\s?50\d0|RX\s?9[0-9]{3}", "pamiec": r"\b(8|12|16)\s?GB\b"},
    "cpu": {"AM5": r"\bAM5\b", "model": r"Ryzen\s?\d\s?\d{4}", "BOX": r"\bBOX\b", "tray": r"\bTRAY\b"},
    "mb": {"chipset": r"\b[BXA]\d{3}E?\b", "DDR5": r"DDR5", "format": r"\b(m?ATX|Micro ?ATX|ITX)\b", "AM5": r"\bAM5\b"},
    "ram": {"DDR5": r"DDR5", "MT/s": r"\b\d{4,5}\s?(MT/s|MHz)", "CL": r"\bCL\s?\d{2}\b", "zestaw": r"\b[12]\s?x\s?\d{1,2}\s?GB\b",
            "EXPO": r"EXPO"},
    "ssd": {"pojemnosc": r"\b[1-4]\s?TB\b|\b\d{3}\s?GB\b", "PCIe": r"(PCIe|PCI-E|Gen)\s?[\d.]+|Gen\s?[345]", "odczyt": r"\b\d{4,5}\s?MB/s",
            "M.2": r"M\.?2"},
    "psu": {"moc": r"\b\d{3,4}\s?W\b", "80+": r"80\s?(PLUS|\+)", "ATX3.1": r"ATX\s?3\.[01]", "modularny": r"[Mm]odularn|[Mm]odular"},
    "cooler": {"AM5": r"\bAM5\b", "TDP": r"TDP|\b\d{3}\s?W\b", "typ": r"wie[żz]owe|powietrzn|tower|AIO|wodne", "mm": r"\b1[24]0\s?mm\b"},
    "case": {"ATX": r"\bATX\b", "GPU_dl": r"\b3[0-9]{2}\s?mm\b", "wentylatory": r"wentylator|fan", "mesh": r"mesh|airflow"},
}

CHALLENGE = re.compile(r"just a moment|cf-chl|captcha|access denied|attention required|verify you are human", re.I)
LD_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S | re.I)
NEXT_RE = re.compile(r'rel="next"[^>]*href="([^"]+)"|href="([^"]+)"[^>]*rel="next"|href="([^"]*[?&/]page[=/-]?2[^"]*)"', re.I)


@dataclass
class SlotResult:
    shop: str
    slot: str
    url: str | None
    robots: str = "-"
    status: int | None = None
    verdict: str = "brak kategorii"   # ok | czesciowo | blokada | robots | blad | brak kategorii
    seconds: float = 0.0
    itemlist: int = 0
    product_ld: int = 0
    signals: dict[str, int] = field(default_factory=dict)  # sygnał -> liczba trafień w listingu
    signal_coverage: float = 0.0
    next_page: str = ""
    next_allowed: str = "-"
    sample_url: str = ""
    sample_status: int | None = None
    sample_signals: list[str] = field(default_factory=list)
    sample_product_ld: bool = False
    note: str = ""


_robots_cache: dict[str, Robots | None] = {}
_last_hit: dict[str, float] = {}


def _robots(url: str) -> Robots | None:
    host = urlsplit(url)
    key = f"{host.scheme}://{host.netloc}"
    if key not in _robots_cache:
        try:
            r = requests.get(f"{key}/robots.txt", headers=HEADERS, timeout=20)
            _robots_cache[key] = Robots(r.text) if r.status_code == 200 and "user-agent" in r.text.lower() else None
        except requests.RequestException:
            _robots_cache[key] = None
    return _robots_cache[key]


def _get(url: str) -> requests.Response:
    host = urlsplit(url).netloc
    wait = DELAY - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    try:
        return requests.get(url, headers=HEADERS, timeout=30)
    finally:
        _last_hit[host] = time.time()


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


def _signals(slot: str, text: str) -> dict[str, int]:
    return {name: len(re.findall(pat, text, re.I if name not in {"BOX", "tray"} else 0)) for name, pat in SIGNALS[slot].items()}


def _sample_product(html: str, base: str) -> str:
    for obj in _ld_objects(html):
        if obj.get("@type") == "ItemList":
            for el in obj.get("itemListElement", []):
                u = el.get("url") or (el.get("item") or {}).get("url") if isinstance(el, dict) else None
                if u:
                    return urljoin(base, u)
    m = re.search(r'href="([^"]*(?:/p/\d+|-i\d+|/pl/product/|/produkt/|,\d+\.html|/[A-Za-z0-9-]+-\d{5,})[^"]*)"', html)
    return urljoin(base, m.group(1).replace("&amp;", "&")) if m else ""


def probe_pair(shop: str, slot: str, url: str | None, save: bool = True) -> SlotResult:
    res = SlotResult(shop, slot, url)
    if not url:
        return res
    rb = _robots(url)
    res.robots = "allowed" if rb is None or rb.allowed(url) else "disallowed"
    if res.robots == "disallowed":
        res.verdict = "robots"
        return res
    t0 = time.time()
    try:
        r = _get(url)
    except requests.RequestException as e:
        res.verdict, res.note = "blad", f"{type(e).__name__}: {str(e)[:80]}"
        return res
    res.seconds = round(time.time() - t0, 1)
    res.status, html = r.status_code, r.text
    if res.status != 200 or CHALLENGE.search(html[:6000]):
        res.verdict = "blokada"
        return res
    if save:
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / f"{re.sub(r'[^a-z0-9]+', '_', shop.lower())}__{slot}.html").write_text(html, encoding="utf-8")

    objs = _ld_objects(html)
    res.itemlist = max((len(o.get("itemListElement", [])) for o in objs if o.get("@type") == "ItemList"), default=0)
    res.product_ld = sum(1 for o in objs if o.get("@type") == "Product")
    res.signals = _signals(slot, html)
    res.signal_coverage = round(sum(1 for v in res.signals.values() if v) / len(res.signals), 2)

    m = NEXT_RE.search(html)
    if m:
        nxt = urljoin(url, next(g for g in m.groups() if g).replace("&amp;", "&"))
        res.next_page = nxt
        res.next_allowed = "allowed" if rb is None or rb.allowed(nxt) else "disallowed"

    sample = _sample_product(html, url)
    if sample and (rb is None or rb.allowed(sample)):
        res.sample_url = sample
        try:
            pr = _get(sample)
            res.sample_status = pr.status_code
            if pr.status_code == 200 and not CHALLENGE.search(pr.text[:6000]):
                res.sample_product_ld = any(o.get("@type") == "Product" for o in _ld_objects(pr.text))
                res.sample_signals = [k for k, v in _signals(slot, pr.text).items() if v]
        except requests.RequestException as e:
            res.note = f"sample: {type(e).__name__}"

    has_data = res.itemlist > 0 or res.product_ld > 0 or sum(res.signals.values()) > 0
    res.verdict = "ok" if has_data and res.signal_coverage >= 0.5 else ("czesciowo" if has_data else "blad")
    if not has_data:
        res.note = (res.note + " pusty listing").strip()
    return res


def run(shops: list[str] | None = None, slots: list[str] | None = None) -> list[SlotResult]:
    results: list[SlotResult] = []
    for shop, cats in TARGETS.items():
        if shops and shop not in shops:
            continue
        for slot in SLOTS:
            if slots and slot not in slots:
                continue
            print(f"... {shop} / {slot}", file=sys.stderr, flush=True)
            results.append(probe_pair(shop, slot, cats.get(slot)))
    return results


def render_matrix(results: list[SlotResult]) -> str:
    sym = {"ok": "ok", "czesciowo": "cz.", "blokada": "BLOK", "robots": "ROBOTS", "blad": "BŁĄD", "brak kategorii": "-"}
    shops = list(dict.fromkeys(r.shop for r in results))
    lines = [f"{'Sklep':<13}" + "".join(f"{s:<8}" for s in SLOTS)]
    for shop in shops:
        row = {r.slot: r for r in results if r.shop == shop}
        lines.append(f"{shop:<13}" + "".join(f"{sym[row[s].verdict] if s in row else '':<8}" for s in SLOTS))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    results = run(shops=list(argv) if argv else None)
    print(render_matrix(results))
    Path("probe_slots_report.json").write_text(
        json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0
