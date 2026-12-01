"""Tekstowe podsumowania (konsola, dry-run)."""
from __future__ import annotations

from .builds import BuildResult
from .config import SLOTS, Watchlist
from .models import Offer
from .ranking import best, rank
from .runner import RunStat, ScrapeResult

SLOT_PL = {"gpu": "GPU", "cpu": "CPU", "mb": "Płyta", "ram": "RAM", "ssd": "SSD", "psu": "Zasilacz", "cooler": "Chłodz.", "case": "Obudowa"}


def zl(v: float | None) -> str:
    return "-" if v is None else f"{v:,.0f}".replace(",", " ") + " zł"


def stats_table(stats: list[RunStat]) -> str:
    shops = list(dict.fromkeys(s.shop for s in stats))
    lines = [f"{'Sklep':<13}" + "".join(f"{SLOT_PL[s]:<10}" for s in SLOTS)]
    for shop in shops:
        row = {s.slot: s for s in stats if s.shop == shop}
        cells = []
        for slot in SLOTS:
            s = row.get(slot)
            cells.append("" if s is None else (f"{s.ok}+{s.review}" if s.status in ("ok", "partial") else s.status.upper()[:8]))
        lines.append(f"{shop:<13}" + "".join(f"{c:<10}" for c in cells))
    lines.append("(ok+do weryfikacji; BLOCKED/ROBOTS/ERROR = problem ze sklepem)")
    return "\n".join(lines)


def describe(o: Offer) -> str:
    p = o.params
    bits = []
    if p.get("cl"):
        bits.append(f"CL{p['cl']}")
    if p.get("watts"):
        bits.append(f"{p['watts']} W")
    return f"{zl(o.price_effective)} {o.shop} {' '.join(bits)} - {o.title[:60]}"


def best_table(offers: list[Offer], wl: Watchlist) -> str:
    lines = []
    for slot in SLOTS:
        if slot in ("gpu", "cpu"):
            for m in wl.slots[slot].models:
                o = best(offers, wl, slot, model_id=m.id)
                lines.append(f"{SLOT_PL[slot]:<9}{m.label:<22}" + (describe(o) if o else "brak ofert"))
        else:
            o = best(offers, wl, slot)
            lines.append(f"{SLOT_PL[slot]:<9}{'':<18}" + (describe(o) if o else "brak ofert"))
    return "\n".join(lines)


def builds_table(results: list[BuildResult]) -> str:
    lines = [f"{'Wariant':<8}{'GPU + CPU':<26}{'Suma części':>13}{'Budżet':>12}{'Koszyk 1 sklep':>16}  Uwagi"]
    for r in results:
        diff = "niekompletny" if r.budget_diff is None else (f"+{zl(r.budget_diff)}" if r.budget_diff >= 0 else f"-{zl(-r.budget_diff)}")
        basket = zl(r.basket.total) + f" ({r.basket.shop})" if r.basket else "-"
        notes = ("brak: " + ",".join(r.missing)) if r.missing else ("; ".join(r.errors) if r.errors else "")
        lines.append(f"{r.id:<8}{r.gpu + ' + ' + r.cpu:<26}{zl(r.total):>13}{diff:>12}{basket:>16}  {notes}")
    return "\n".join(lines)


def review_list(offers: list[Offer], limit: int = 15) -> str:
    rev = [o for o in offers if o.match_status == "review"]
    lines = [f"Do ręcznej weryfikacji: {len(rev)}"]
    for o in rev[:limit]:
        lines.append(f"  [{SLOT_PL[o.slot]}] {o.shop}: {o.title[:70]} (brak: {o.reject_reason})")
    return "\n".join(lines)
