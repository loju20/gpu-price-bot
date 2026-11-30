"""Sonda sklepów: czy listing kart graficznych da się czytać bez blokady.

Dla każdego sklepu: robots.txt (czy wolno pobrać URL listingu), pobranie przez requests,
a przy 403/429/503 lub pustym wyniku jednorazowa próba w zwykłej przeglądarce (Playwright).
Nie omijamy zabezpieczeń: strona z wyzwaniem (Cloudflare/CAPTCHA) = status 'blocked'.
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .robots import Robots

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36 gpu-price-bot/0.1"
)
HEADERS = {"User-Agent": UA, "Accept-Language": "pl-PL,pl;q=0.9", "Accept": "text/html,application/xhtml+xml"}
CACHE = Path("data/cache/probe")

# Adresy listingów ustalone ręcznie w etapie 1 (w etapie 2 przejdą do shops.yml).
SHOPS: dict[str, str] = {
    "x-kom": "https://www.x-kom.pl/g-5/c/345-karty-graficzne.html",
    "Morele": "https://www.morele.net/kategoria/karty-graficzne-12/",
    "Komputronik": "https://www.komputronik.pl/category/1099/karty-graficzne.html",
    "Proshop": "https://www.proshop.pl/Karta-graficzna",
    "al.to": "https://www.al.to/g-68/c/345-karty-graficzne.html",
    "Sferis": "https://www.sferis.pl/karty-graficzne-2889",
    "Optimus": "https://optimus.pl/",
    "Media Expert": "https://www.mediaexpert.pl/komputery-i-tablety/podzespoly-komputerowe/karty-graficzne",
    "RTV Euro AGD": "https://www.euro.com.pl/karty-graficzne.bhtml",
    "Media Markt": "https://mediamarkt.pl/e/karty-graficzne-nvidia-rtx-5060-ti",
    "Neonet": "https://www.neonet.pl/g-7/c/4827-karty-graficzne.html",
}

CHALLENGE = re.compile(r"just a moment|cf-chl|captcha|access denied|attention required|verify you are human", re.I)
LD_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S | re.I)


@dataclass
class Result:
    shop: str
    url: str
    robots: str = "?"          # allowed | disallowed | none | error
    method: str = "requests"   # requests | browser
    status: int | None = None
    verdict: str = "?"         # ok | blocked | robots | error | empty
    size: int = 0
    seconds: float = 0.0
    jsonld_types: list[str] = field(default_factory=list)
    itemlist_items: int = 0
    price_mentions: int = 0
    gpu_mentions: int = 0
    note: str = ""


def _ld_types(html: str) -> tuple[list[str], int]:
    types: list[str] = []
    items = 0
    for block in LD_RE.findall(html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for obj in data if isinstance(data, list) else [data]:
            if isinstance(obj, dict):
                types.append(str(obj.get("@type")))
                if obj.get("@type") == "ItemList":
                    items = max(items, len(obj.get("itemListElement", [])))
    return types, items


def _analyze(res: Result, html: str) -> None:
    res.size = len(html)
    res.jsonld_types, res.itemlist_items = _ld_types(html)
    res.price_mentions = len(re.findall(r"\d[\d\s .]*[,.]\d{2}\s*(?:zł|PLN)|\d[\d\s ]{2,}\s*zł", html))
    res.gpu_mentions = len(re.findall(r"RTX\s?50\d0|RX\s?9[0-9]{3}", html, re.I))


def _browser_fetch(url: str) -> tuple[int | None, str]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=UA, locale="pl-PL")
        page = ctx.new_page()
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(3000)
        html = page.content()
        status = resp.status if resp else None
        browser.close()
    return status, html


def probe_shop(shop: str, url: str, save: bool = True) -> Result:
    res = Result(shop, url)
    host = urlsplit(url)
    try:
        r = requests.get(f"{host.scheme}://{host.netloc}/robots.txt", headers=HEADERS, timeout=20)
        if r.status_code == 200 and "user-agent" in r.text.lower():
            res.robots = "allowed" if Robots(r.text).allowed(url) else "disallowed"
        else:
            res.robots = "none"
    except requests.RequestException as e:
        res.robots = "error"
        res.note = f"robots: {type(e).__name__}"
    if res.robots == "disallowed":
        res.verdict = "robots"
        return res

    time.sleep(2)
    html = ""
    t0 = time.time()
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        res.status, html = r.status_code, r.text
    except requests.RequestException as e:
        res.verdict, res.note = "error", f"{type(e).__name__}: {str(e)[:80]}"
    res.seconds = round(time.time() - t0, 1)

    def usable(h: str, status: int | None) -> bool:
        return status == 200 and not CHALLENGE.search(h[:6000]) and len(re.findall(r"RTX\s?50\d0|RX\s?9[0-9]{3}", h, re.I)) > 0

    if not usable(html, res.status) and res.verdict != "error":
        time.sleep(2)
        try:
            t0 = time.time()
            res.status, html = _browser_fetch(url)
            res.method = "browser"
            res.seconds = round(time.time() - t0, 1)
        except Exception as e:  # noqa: BLE001 - sonda ma raportować, nie przerywać
            res.note = f"browser: {type(e).__name__}: {str(e)[:80]}"

    _analyze(res, html)
    if save and html:
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / f"{re.sub(r'[^a-z0-9]+', '_', shop.lower())}.html").write_text(html, encoding="utf-8")
    if res.verdict == "error":
        pass
    elif res.status != 200 or CHALLENGE.search(html[:6000]):
        res.verdict = "blocked"
    elif res.gpu_mentions == 0:
        res.verdict = "empty"
    else:
        res.verdict = "ok"
    return res


def run(only: list[str] | None = None) -> list[Result]:
    results = []
    for shop, url in SHOPS.items():
        if only and shop not in only:
            continue
        print(f"... {shop}", file=sys.stderr, flush=True)
        results.append(probe_shop(shop, url))
        time.sleep(3)
    return results


def render(results: list[Result]) -> str:
    head = f"{'Sklep':<14}{'robots':<12}{'metoda':<10}{'HTTP':<6}{'wynik':<9}{'KB':>6} {'ItemList':>8} {'GPU':>4}  JSON-LD / uwagi"
    lines = [head, "-" * len(head)]
    for r in results:
        lines.append(
            f"{r.shop:<14}{r.robots:<12}{r.method:<10}{str(r.status or '-'):<6}{r.verdict:<9}"
            f"{r.size // 1024:>6} {r.itemlist_items:>8} {r.gpu_mentions:>4}  "
            f"{','.join(sorted(set(r.jsonld_types))) or '-'} {r.note}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    only = list(argv) if argv else None
    results = run(only)
    print(render(results))
    Path("probe_report.json").write_text(
        json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0
