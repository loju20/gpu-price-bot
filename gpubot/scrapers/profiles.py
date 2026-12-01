"""Profile sklepów: jak parsować listing i jak budować adresy kolejnych stron (ustalone w sondzie)."""
from __future__ import annotations

from dataclasses import dataclass

from .parse import Item, parse_cards, parse_itemlist


@dataclass(frozen=True)
class Profile:
    kind: str                    # itemlist | cards
    href_re: str = ""            # dla cards: wzorzec ścieżki produktu
    price: str = "marker"        # strategia ceny dla cards
    pager: str | None = None     # "query:page" | "query:p" | "query:pn" | "morele" | None (brak paginacji)


PROFILES: dict[str, Profile] = {
    "x-kom": Profile("cards", r"^/p/\d+", "marker", "query:page"),
    "al.to": Profile("cards", r"^/p/\d+", "marker", "query:page"),
    "Neonet": Profile("cards", r"^/p/\d+", "marker", "query:page"),
    "Komputronik": Profile("cards", r"^/product/\d+", "first", "query:p"),
    "Proshop": Profile("cards", r"^/[^/]+/[^/]+/\d+$", "proshop", "query:pn"),
    "Morele": Profile("itemlist", pager="morele"),
    "Sferis": Profile("itemlist", pager="query:p"),            # ?p=N (sprawdzone na żywo; paginacja renderowana w JS)
    "Media Markt": Profile("itemlist", pager="query:page"),    # 12 wyników na stronę, ?page=N (sprawdzone na żywo)
}


def page_url(profile: Profile, base: str, n: int) -> str | None:
    """Adres strony n (1 = adres kategorii). None gdy sklep nie ma paginacji."""
    if n == 1:
        return base
    if not profile.pager:
        return None
    if profile.pager.startswith("query:"):
        key = profile.pager.split(":", 1)[1]
        return f"{base}{'&' if '?' in base else '?'}{key}={n}"
    if profile.pager == "morele":
        return f"{base.rstrip('/')}/,,,,,,,,0,,,,/{n}/"
    return None


def parse_listing(profile: Profile, html: str, base: str) -> list[Item]:
    if profile.kind == "itemlist":
        return parse_itemlist(html, base)
    return parse_cards(html, base, profile.href_re, profile.price)
