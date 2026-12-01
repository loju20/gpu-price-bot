"""Ceny: najlepsza cena, price_effective, podejrzane promocje."""
from __future__ import annotations

from datetime import date, datetime, timezone

from .models import Offer


def _today(today: date | str | None) -> date:
    if today is None:
        return datetime.now(timezone.utc).replace(tzinfo=None).date()
    return date.fromisoformat(today) if isinstance(today, str) else today


def code_is_usable(o: Offer, today: date | str | None = None) -> bool:
    """Kod obniża cenę tylko gdy pochodzi ze sklepu (zweryfikowany) i nie wygasł.
    Kody z Pepper.pl (pepper_unverified) NIGDY nie obniżają ceny."""
    if o.price_with_code is None or o.code_source != "shop":
        return False
    if o.code_valid_until and date.fromisoformat(o.code_valid_until) < _today(today):
        return False
    return True


def best_price(o: Offer, today: date | str | None = None) -> float:
    if code_is_usable(o, today) and o.price_with_code < o.price_list:
        return o.price_with_code
    return o.price_list


def is_suspicious_promo(price_before: float | None, lowest_30d: float | None, pct: float = 10) -> bool:
    """Omnibus: cena "przed" wyższa niż najniższa z 30 dni o więcej niż pct % = zawyżona promocja."""
    if price_before is None or lowest_30d is None or lowest_30d <= 0:
        return False
    return price_before > lowest_30d * (1 + pct / 100)


def finalize(o: Offer, suspicious_pct: float = 10, today: date | str | None = None) -> Offer:
    """Uzupełnia price_best, price_effective i flagi. Nieznana dostawa = 0 zł + flaga shipping_estimated."""
    o.price_best = best_price(o, today)
    if o.shipping is None:
        o.shipping_estimated = True
        ship = 0.0
    else:
        o.shipping_estimated = False
        ship = o.shipping
    o.price_effective = round(o.price_best + ship, 2)
    o.suspicious_promo = is_suspicious_promo(o.price_before, o.lowest_30d, suspicious_pct)
    return o
