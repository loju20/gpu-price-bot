"""Warianty zestawów: koszt, zgodność, budżet, koszyk w jednym sklepie."""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import SLOTS, Build, ShopConfig, Watchlist
from .models import Offer
from .ranking import best


@dataclass
class Basket:
    shop: str
    items_total: float
    shipping: float
    shipping_estimated: bool
    total: float
    items: dict[str, Offer]


@dataclass
class BuildResult:
    id: str
    gpu: str
    cpu: str
    parts: dict[str, Offer | None]
    total: float                       # suma price_effective znalezionych części
    complete: bool
    missing: list[str]
    budget_pln: float
    budget_diff: float | None          # budżet - suma (dodatnia = mieści się); None gdy zestaw niekompletny
    within_budget: bool | None
    min_psu_watts: int
    errors: list[str] = field(default_factory=list)      # niezgodności (zestaw nie jest poprawny)
    warnings: list[str] = field(default_factory=list)    # uwagi (wywnioskowane parametry, szacowana dostawa)
    basket: Basket | None = None
    basket_diff: float | None = None
    min_cooler_tdp: int = 0


def tier(wl: Watchlist, slot: str, model_id: str) -> int:
    """Pozycja modelu w priorytetach (0 = najlepszy). Modele spoza listy lądują na końcu."""
    order = wl.priorities.get(slot, [])
    return order.index(model_id) if model_id in order else len(order)


def sort_builds(results: list["BuildResult"], wl: Watchlist) -> list["BuildResult"]:
    """Najpierw najmocniejsze GPU, potem najmocniejszy CPU, potem tańszy zestaw."""
    return sorted(results, key=lambda r: (tier(wl, "gpu", r.gpu), tier(wl, "cpu", r.cpu), r.total))


def cost(r: "BuildResult") -> float:
    """Koszt do porównań z budżetem: tańsza z dwóch metod (suma części albo koszyk w jednym sklepie)."""
    return min(r.total, r.basket.total) if r.basket else r.total


def target_of(wl: Watchlist) -> float:
    """Cel cenowy (nie większy niż limit)."""
    return min(wl.budget_target_pln or wl.budget_pln, wl.budget_pln)


def recommend(results: list["BuildResult"], wl: Watchlist) -> dict:
    """Rekomendacja w duchu 'dobre GPU > CPU niebędący wąskim gardłem > reszta dopełnia'.

    in_target: najlepszy (GPU, potem CPU, potem cena) zestaw kompletny i poprawny w celu cenowym (np. 8000 zł).
    in_budget: to samo w limicie maksymalnym (np. 8500 zł).
    pick: in_target, a gdy go nie ma, in_budget; gdy nic się nie mieści, najtańszy (closest) z kwotą przekroczenia limitu."""
    ok = [r for r in results if r.complete and not r.errors]
    key = lambda r: (tier(wl, "gpu", r.gpu), tier(wl, "cpu", r.cpu), cost(r))
    target = target_of(wl)
    in_target = min((r for r in ok if cost(r) <= target), key=key, default=None)
    in_budget = min((r for r in ok if cost(r) <= wl.budget_pln), key=key, default=None)
    closest = min(ok, key=cost, default=None)
    pick = in_target or in_budget or closest
    return {"in_target": in_target.id if in_target else None, "in_budget": in_budget.id if in_budget else None,
            "closest": closest.id if closest else None, "pick": pick.id if pick else None,
            "target": target, "budget": wl.budget_pln,
            "closest_over_by": round(cost(closest) - wl.budget_pln, 2) if closest and cost(closest) > wl.budget_pln else None}


def eligible_builds(results: list["BuildResult"], wl: Watchlist) -> list["BuildResult"]:
    """Zestawy, które wolno proponować: kompletne, zgodne i w limicie budżetu (nigdy ponad maksimum)."""
    return [r for r in results if r.complete and not r.errors and cost(r) <= wl.budget_pln]


def top_builds(results: list["BuildResult"], wl: Watchlist, n: int = 5) -> list["BuildResult"]:
    """Do n najlepszych zestawów: najpierw te w celu cenowym, potem w limicie; w obrębie: najmocniejsze GPU, CPU, niższa cena."""
    target = target_of(wl)
    key = lambda r: (cost(r) > target, tier(wl, "gpu", r.gpu), tier(wl, "cpu", r.cpu), cost(r))
    return sorted(eligible_builds(results, wl), key=key)[:n]


def psu_min_watts(wl: Watchlist, gpu_id: str) -> int:
    return max(wl.psu_by_gpu[gpu_id] + wl.psu_margin_w, wl.slots["psu"].spec["min_watts"])


def cooler_min_tdp(wl: Watchlist, cpu_id: str) -> int:
    """Minimalne TDP chłodzenia dla procesora z wariantu: max(próg slotu, TDP CPU x margines)."""
    import math
    return max(wl.slots["cooler"].spec["min_tdp_w"], math.ceil(wl.cpu_tdp_w.get(cpu_id, 0) * wl.cooler_tdp_margin))


def _pick_parts(offers: list[Offer], wl: Watchlist, build: Build, min_w: int, min_tdp: int | None = None) -> dict[str, Offer | None]:
    parts: dict[str, Offer | None] = {}
    for slot in SLOTS:
        if slot == "gpu":
            parts[slot] = best(offers, wl, slot, model_id=build.gpu)
        elif slot == "cpu":
            parts[slot] = best(offers, wl, slot, model_id=build.cpu)
        elif slot == "psu":
            parts[slot] = best(offers, wl, slot, min_watts=min_w)
        elif slot == "cooler":
            parts[slot] = best(offers, wl, slot, min_tdp=min_tdp if min_tdp is not None else cooler_min_tdp(wl, build.cpu))
        else:
            parts[slot] = best(offers, wl, slot)
    return parts


def check_compat(parts: dict[str, Offer | None], wl: Watchlist, min_w: int, min_tdp: int = 0) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    mb, ram, psu, case, cooler = (parts.get(s) for s in ("mb", "ram", "psu", "case", "cooler"))
    if mb and mb.params.get("socket") not in (None, "AM5"):
        errors.append(f"płyta {mb.params.get('socket')} nie pasuje do procesora AM5")
    if mb and ram and mb.params.get("memory") not in (None, "DDR5"):
        errors.append(f"płyta z pamięcią {mb.params.get('memory')}, a RAM to DDR5")
    if ram and ram.params.get("type") not in (None, "DDR5"):
        errors.append(f"RAM {ram.params.get('type')} zamiast DDR5")
    if psu and (psu.params.get("watts") or 0) < min_w:
        errors.append(f"zasilacz {psu.params.get('watts')} W < wymagane {min_w} W dla tego GPU")
    if case:
        need = wl.slots["case"].spec["min_gpu_length_mm"]
        if case.params.get("gpu_len_mm") is not None and case.params["gpu_len_mm"] < need:
            errors.append(f"obudowa: maks. długość GPU {case.params.get('gpu_len_mm')} mm < {need} mm")
    if cooler and not cooler.params.get("am5") and cooler.params.get("socket_other_only", False):
        errors.append("chłodzenie bez wsparcia AM5")
    if cooler and cooler.params.get("tdp_w") is not None and cooler.params["tdp_w"] < min_tdp:
        errors.append(f"chłodzenie {cooler.params['tdp_w']} W TDP < wymagane {min_tdp} W dla tego procesora")
    for slot, o in parts.items():
        if not o:
            continue
        if o.params.get("gen_inferred") or o.params.get("socket_inferred"):
            warnings.append(f"{slot}: parametr wywnioskowany (nie podany wprost) - {o.shop}")
        if o.params.get("unverified"):
            warnings.append(f"{slot}: niepotwierdzone: {', '.join(o.params['unverified'])} - {o.shop}")
        if o.shipping_estimated:
            warnings.append(f"{slot}: nieznany koszt dostawy w {o.shop} (przyjęto 0 zł)")
    return errors, warnings


def cheapest_basket(offers: list[Offer], wl: Watchlist, build: Build, min_w: int,
                    shops: dict[str, ShopConfig] | None = None, min_tdp: int | None = None) -> Basket | None:
    """Najtańszy sklep, który ma wszystkie części naraz; dostawa liczona raz."""
    best_basket: Basket | None = None
    for shop in sorted({o.shop for o in offers}):
        shop_offers = [o for o in offers if o.shop == shop]
        parts = _pick_parts(shop_offers, wl, build, min_w, min_tdp)
        if any(p is None for p in parts.values()):
            continue
        items_total = round(sum(p.price_best for p in parts.values()), 2)
        threshold = shops[shop].free_shipping_from if shops and shop in shops else None
        known = [p.shipping for p in parts.values() if p.shipping is not None]
        estimated = not known
        if threshold is not None and items_total >= threshold:
            ship = 0.0
            estimated = False
        else:
            ship = min(known) if known else 0.0
        total = round(items_total + ship, 2)
        if best_basket is None or total < best_basket.total:
            best_basket = Basket(shop, items_total, ship, estimated, total, parts)
    return best_basket


def evaluate_build(build: Build, offers: list[Offer], wl: Watchlist,
                   shops: dict[str, ShopConfig] | None = None) -> BuildResult:
    min_w = psu_min_watts(wl, build.gpu)
    min_tdp = cooler_min_tdp(wl, build.cpu)
    parts = _pick_parts(offers, wl, build, min_w, min_tdp)
    missing = [s for s, o in parts.items() if o is None]
    total = round(sum(o.price_effective for o in parts.values() if o), 2)
    complete = not missing
    errors, warnings = check_compat(parts, wl, min_w, min_tdp)
    diff = round(wl.budget_pln - total, 2) if complete else None
    res = BuildResult(build.id, build.gpu, build.cpu, parts, total, complete, missing, wl.budget_pln, diff,
                      (diff >= 0) if diff is not None else None, min_w, errors, warnings, min_cooler_tdp=min_tdp)
    if complete:
        res.basket = cheapest_basket(offers, wl, build, min_w, shops, min_tdp)
        if res.basket:
            res.basket_diff = round(wl.budget_pln - res.basket.total, 2)
    return res


def evaluate_all(offers: list[Offer], wl: Watchlist, shops: dict[str, ShopConfig] | None = None) -> list[BuildResult]:
    return [evaluate_build(b, offers, wl, shops) for b in wl.builds]
