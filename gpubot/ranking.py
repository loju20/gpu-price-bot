"""Ranking ofert w slocie: najtańsza ważna oferta, z regułami RAM (CL) i zasilacza (moc)."""
from __future__ import annotations

from .config import Watchlist
from .models import Offer


def eligible(offers: list[Offer], wl: Watchlist, slot: str, model_id: str | None = None,
             min_watts: int | None = None, min_tdp: int | None = None) -> list[Offer]:
    cap = wl.slots[slot].max_price
    floor = wl.slots[slot].min_price
    out = []
    for o in offers:
        if o.slot != slot or o.match_status != "ok" or not o.in_stock or o.price_effective is None:
            continue
        if model_id is not None and o.model_id != model_id:
            continue
        price = o.price_best if o.price_best is not None else o.price_list
        if cap is not None and price > cap:
            continue
        if floor is not None and price < floor:
            continue
        if min_watts is not None and (o.params.get("watts") or 0) < min_watts:
            continue
        if min_tdp is not None and (o.params.get("tdp_w") or 0) < min_tdp:
            continue
        out.append(o)
    return out


def rank(offers: list[Offer], wl: Watchlist, slot: str, model_id: str | None = None,
         min_watts: int | None = None, min_tdp: int | None = None) -> list[Offer]:
    """Lista ofert, zwycięzca pierwszy, reszta wg price_effective rosnąco.

    RAM: w granicach ram_cl_prefer_pct od najtańszej wygrywa niższe CL (remis: tańsza).
    Zasilacz: w granicach prefer_within_pct od najtańszej wygrywa najtańsza oferta o mocy >= prefer_watts.
    """
    items = sorted(eligible(offers, wl, slot, model_id, min_watts, min_tdp), key=lambda o: (o.price_effective, o.title))
    if len(items) < 2:
        return items
    cheapest = items[0]
    winner = cheapest
    if slot == "ram":
        limit = cheapest.price_effective * (1 + wl.settings["ram_cl_prefer_pct"] / 100)
        group = [o for o in items if o.price_effective <= limit and o.params.get("cl") is not None]
        if group:
            winner = min(group, key=lambda o: (o.params["cl"], o.price_effective))
    elif slot == "case":
        # obudowa: w granicach +30% ceny najtańszej wygrywa najtańsza z potwierdzoną siatką/airflow (lepsze chłodzenie)
        limit = cheapest.price_effective * 1.30
        airflow = [o for o in items if o.price_effective <= limit and o.params.get("mesh")]
        if airflow:
            winner = airflow[0]
    elif slot == "psu":
        spec = wl.slots["psu"].spec
        prefer = spec.get("prefer_watts")
        if prefer and (cheapest.params.get("watts") or 0) < prefer:
            limit = cheapest.price_effective * (1 + spec.get("prefer_within_pct", 10) / 100)
            strong = [o for o in items if o.price_effective <= limit and (o.params.get("watts") or 0) >= prefer]
            if strong:
                winner = strong[0]   # items posortowane po cenie
    if winner is not items[0]:
        items.remove(winner)
        items.insert(0, winner)
    return items


def best(offers: list[Offer], wl: Watchlist, slot: str, model_id: str | None = None,
         min_watts: int | None = None, min_tdp: int | None = None) -> Offer | None:
    r = rank(offers, wl, slot, model_id, min_watts, min_tdp)
    return r[0] if r else None
