"""Strona produktu (tylko dla zwycięzców): dostępność, dostawa, Omnibus, kod rabatowy ze sklepu."""
from __future__ import annotations

import re
from dataclasses import dataclass

from selectolax.lexbor import LexborHTMLParser

from ..matcher.common import norm
from .parse import _ld_objects, _offer_of, _shipping_from_offer, to_float

OMNIBUS = re.compile(r"najnizsza cena[^0-9]{0,70}30\s*dni[^0-9]{0,40}(\d{1,3}(?:[ ]\d{3})*(?:,\d{2})?)\s?zl", re.I)
CODE = re.compile(r"(?:cena\s+)?z kodem\s+([A-Z0-9][A-Z0-9_-]{3,19})\b\D{0,30}?(\d{1,3}(?:[ ]\d{3})*(?:,\d{2})?)\s?zl", re.I)
CODE_UNTIL = re.compile(r"(?:wazny|wazna|do dnia|do)\s+(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})")


@dataclass
class ProductInfo:
    in_stock: bool | None = None
    price: float | None = None
    shipping: float | None = None
    lowest_30d: float | None = None
    code: str | None = None
    price_with_code: float | None = None
    code_valid_until: str | None = None
    code_conditions: str | None = None
    spec_text: str = ""


def extract_spec_text(tree: LexborHTMLParser, limit: int = 5000) -> str:
    """Tabela parametrów: wiersze tabel (th/td) i pary dt/dd, jako 'Nazwa: wartość'."""
    rows: list[str] = []
    for tr in tree.css("tr"):
        cells = [c.text(strip=True) for c in tr.css("th, td")]
        cells = [c for c in cells if c]
        if 2 <= len(cells) <= 4:
            rows.append(f"{cells[0]}: {' '.join(cells[1:])}")
    for dt in tree.css("dt"):
        dd = dt.next
        while dd is not None and dd.tag != "dd":
            dd = dd.next
        if dd is not None and dt.text(strip=True):
            rows.append(f"{dt.text(strip=True)}: {dd.text(strip=True)}")
    text = " | ".join(rows)[:limit]
    if len(text) < 80:
        # sklepy renderujące parametry w <div>: bierzemy tekst po nagłówku "Specyfikacja"
        body = tree.body.text(separator="|", strip=True) if tree.body is not None else ""
        i = body.find("|Specyfikacja|")
        if i < 0:
            i = body.find("Specyfikacja")
        if i >= 0:
            text = body[i + 1: i + 1 + limit]
    return text


def parse_product_page(html: str) -> ProductInfo:
    info = ProductInfo()
    for obj in _ld_objects(html):
        if obj.get("@type") != "Product":
            continue
        off = _offer_of(obj)
        if off:
            avail = str(off.get("availability", ""))
            if avail:
                info.in_stock = "InStock" in avail or "LimitedAvailability" in avail
            info.price = to_float(off.get("price"))
            info.shipping = _shipping_from_offer(off)
        break
    tree = LexborHTMLParser(html) if html else None
    if tree is not None:
        info.spec_text = extract_spec_text(tree)
    text = norm(tree.text(separator=" ", strip=True)) if tree is not None else ""
    m = OMNIBUS.search(text)
    if m:
        info.lowest_30d = to_float(m.group(1).replace(" ", ""))
    m = CODE.search(text)
    if m and "producenta" not in text[max(0, m.start() - 20): m.start()]:
        info.code = m.group(1).upper()
        info.price_with_code = to_float(m.group(2).replace(" ", ""))
        tail = text[m.end(): m.end() + 160]
        u = CODE_UNTIL.search(tail)
        if u:
            info.code_valid_until = f"{u.group(3)}-{int(u.group(2)):02d}-{int(u.group(1)):02d}"
        cond = re.search(r"(od \d+ zl|min\w*\.? \w+ \d+ zl|przy zakupie[^.]{0,60}|tylko dla[^.]{0,50})", tail)
        info.code_conditions = cond.group(1) if cond else None
    return info
