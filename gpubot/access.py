"""Diagnostyka dostępu do sklepów (np. z serwera GitHub Actions): jedno zapytanie na sklep, status i nagłówki.

Nie omija żadnych blokad, tylko pokazuje, co sklep odpowiada botowi: 200, 403/429 albo strona z wyzwaniem.
Wynik (bez ciał stron, tylko krótki fragment) trafia do data/probe_access.json."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests

from .config import Shops

INTERESTING = ("server", "cf-ray", "cf-mitigated", "x-cache", "via", "x-sucuri-id", "x-akamai-transformed", "retry-after",
               "content-type", "x-iinfo", "x-datadome", "x-amzn-waf-action")
CHALLENGE = re.compile(r"just a moment|cf-chl|captcha|access denied|attention required|verify you are human|pardon our interruption|datadome", re.I)


def probe_shop(session, ua: str, name: str, url: str) -> dict:
    t0 = time.time()
    row: dict = {"shop": name, "url": url}
    try:
        r = session.get(url, headers={"User-Agent": ua, "Accept-Language": "pl-PL,pl;q=0.9"}, timeout=30)
        body = r.text[:6000]
        row.update({
            "status": r.status_code, "seconds": round(time.time() - t0, 1), "bytes": len(r.content),
            "headers": {k: v[:120] for k, v in r.headers.items() if k.lower() in INTERESTING},
            "challenge": bool(CHALLENGE.search(body)),
            "snippet": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))[:200].strip(),
        })
    except requests.RequestException as e:
        row.update({"status": None, "error": type(e).__name__})
    return row


def run(shops: Shops, session=None, sleep=time.sleep) -> list[dict]:
    session = session or requests.Session()
    out = []
    for shop in shops.enabled():
        url = shop.categories.get("gpu") or next(iter(shop.categories.values()))
        out.append(probe_shop(session, shops.user_agent, shop.name, url))
        sleep(max(shop.delay_s, 4))
    return out


def main(shops: Shops, path: str | Path = "data/probe_access.json") -> int:
    rows = run(shops)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        print(f"{r['shop']:<12} HTTP {r.get('status')} challenge={r.get('challenge')} {r.get('headers', {}).get('server', '')}")
    return 0
