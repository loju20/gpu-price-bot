"""Model oferty używany w całym bocie."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Offer:
    shop: str
    slot: str
    title: str
    url: str
    price_list: float
    in_stock: bool = True
    ts: str = ""                         # ISO UTC
    model_id: str | None = None          # sloty model (gpu, cpu)
    match_status: str = "ok"             # ok | review | rejected
    reject_reason: str = ""
    params: dict = field(default_factory=dict)   # sparsowana specyfikacja (watts, cl, ...)
    ean: str | None = None
    # kody i Omnibus
    price_with_code: float | None = None
    code: str | None = None
    code_conditions: str | None = None
    code_valid_until: str | None = None  # YYYY-MM-DD
    code_source: str | None = None       # shop | pepper_unverified
    lowest_30d: float | None = None      # najniższa cena z 30 dni (Omnibus)
    price_before: float | None = None    # cena "przed" promocją
    shipping: float | None = None        # najtańsza dowolna opcja dostawy (odbiór 0 zł)
    source: str = "jsonld"               # jsonld | css | api
    # wyliczane w pricing.finalize
    price_best: float | None = None
    price_effective: float | None = None
    shipping_estimated: bool = False
    suspicious_promo: bool = False

    @property
    def group_key(self) -> str:
        """Klucz do historii cen: model dla slotów model, inaczej nazwa slotu."""
        return self.model_id or self.slot
