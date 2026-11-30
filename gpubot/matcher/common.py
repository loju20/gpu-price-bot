"""Wspólne: normalizacja tekstu, odrzucenia ogólne, wynik dopasowania."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

OK, REVIEW, REJECTED = "ok", "review", "rejected"


@dataclass
class MatchResult:
    status: str                      # ok | review | rejected
    slot: str
    model_id: str | None = None      # dla slotów model
    params: dict = field(default_factory=dict)
    reason: str = ""                 # powód odrzucenia / uwagi
    missing: list[str] = field(default_factory=list)  # czego brakuje (status review)


def norm(text: str) -> str:
    """Bez polskich znaków, jedna spacja, '×' -> 'x'."""
    t = text.replace("ł", "l").replace("Ł", "L").replace("×", "x").replace(" ", " ")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t).strip()


_I = re.I
COMMON_REJECT: list[tuple[str, re.Pattern]] = [
    ("laptop", re.compile(r"\b(laptop\w*|notebook\w*|ultrabook\w*|do laptopa|do laptopow)\b", _I)),
    ("komputer gotowy", re.compile(r"\b(komputer(y)?|pc gamingowy|gaming pc|stacja robocza|all[- ]in[- ]one|mini ?pc)\b|zestaw komputerowy", _I)),
    ("zestaw/bundle", re.compile(r"\bzestaw\s+(komputerowy|gamingowy|pc)\b|\bbundle\b|\bcombo\b|\+\s*(plyta|procesor|cpu|ram\b|ssd\b|gra\b)|\b(procesor|cpu)\s*\+", _I)),
    ("outlet/uzywany/uszkodzony", re.compile(r"\b(outlet|uszkodz\w*|uzywan\w*|powystawow\w*|po zwrocie|refurbish\w*|odnowion\w*|z demontazu|demontaz\w*|poleasingow\w*|open ?box|defekt\w*)\b", _I)),
    ("akcesorium", re.compile(r"^\W*(kabel|adapter|wspornik|riser|stojak|uchwyt|blok wodny|waterblock|backplate|podstawka|naklejk\w*|oslona)\b", _I)),
]
TRAY_OEM = ("tray/OEM", re.compile(r"\b(tray|oem|bulk|mpk|multipack)\b", _I))


def reject_common(title_norm: str, allow_oem_tray: bool) -> str | None:
    for reason, rx in COMMON_REJECT:
        if rx.search(title_norm):
            return reason
    if not allow_oem_tray and TRAY_OEM[1].search(title_norm):
        return TRAY_OEM[0]
    return None
