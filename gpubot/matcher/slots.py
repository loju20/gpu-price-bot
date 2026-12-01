"""Ocena oferty dla slotu: ok / review (brak danych) / rejected (+powód)."""
from __future__ import annotations

import re

from ..config import ModelEntry, Watchlist
from .common import OK, REJECTED, REVIEW, MatchResult, norm, reject_common
from .parsers import EFF_RANK, parse_case, parse_cooler, parse_mb, parse_psu, parse_ram, parse_ssd

# Przyrostki, które zmieniają model (RX 9070 -> RX 9070 XT, RTX 5070 -> 5070 Ti, 9600X -> 9600X3D)
_SUFFIX = re.compile(r"^\s?-?(xtx|xt|gre|ti|super|x3d|3d|x|f|gt)\b", re.I)


def _model_regex(name: str) -> re.Pattern:
    tokens = [re.escape(t) for t in norm(name).split()]
    return re.compile(r"(?<![a-z0-9])" + r"[\s-]?".join(tokens) + r"(?![0-9])", re.I)


def match_model(title_n: str, model: ModelEntry) -> bool:
    """Dokładne dopasowanie modelu: bez przyrostków innych wariantów."""
    for m in _model_regex(model.name).finditer(title_n):
        if not _SUFFIX.match(title_n[m.end():]):
            return True
    return False


def _model_slot(slot: str, title_n: str, wl: Watchlist) -> MatchResult:
    cfg = wl.slots[slot]
    reject: MatchResult | None = None
    for model in cfg.models:
        if not match_model(title_n, model):
            continue
        params: dict = {"model": model.name}
        missing: list[str] = []
        if model.vram_gb:
            sizes = {int(x) for x in re.findall(r"\b(\d{1,2})\s?gb\b", title_n, re.I)}
            params["vram_candidates"] = sorted(sizes)
            if model.vram_gb in sizes:
                params["vram_gb"] = model.vram_gb
            elif sizes:
                # inny wariant pamięci: może pasować kolejny wpis o tej samej nazwie (np. RTX 5060 Ti 8 GB vs 16 GB)
                reject = reject or MatchResult(REJECTED, slot, None, params, f"inna pamięć VRAM ({sorted(sizes)} GB zamiast {model.vram_gb} GB)")
                continue
            else:
                missing.append("vram")
        if model.box == "required":
            if re.search(r"\bbox\b", title_n, re.I):
                params["box"] = True
            else:
                missing.append("box")
        return MatchResult(REVIEW if missing else OK, slot, model.id, params, "", missing)
    return reject or MatchResult(REJECTED, slot, None, {}, "poza watchlistą")


def _finish(slot: str, params: dict, violations: list[str], missing: list[str]) -> MatchResult:
    if violations:
        return MatchResult(REJECTED, slot, None, params, "; ".join(violations))
    if missing:
        return MatchResult(REVIEW, slot, None, params, "", missing)
    return MatchResult(OK, slot, None, params)


def _ram(t: str, spec: dict) -> MatchResult:
    p = parse_ram(t)
    v: list[str] = []
    miss: list[str] = []
    if p["sodimm"]:
        v.append("SO-DIMM/ECC/serwerowa")
    if "type" in p and p["type"] != spec["type"]:
        v.append(f"standard {p['type']}")
    if "total_gb" in p and p["total_gb"] != spec["total_gb"]:
        v.append(f"pojemność {p['total_gb']} GB")
    if "modules" in p and p["modules"] != spec["modules"]:
        v.append(f"{p['modules']} moduł(y)")
    if "speed_mts" in p and p["speed_mts"] not in spec["speeds_mts"]:
        v.append(f"{p['speed_mts']} MT/s")
    if "cl" in p and not spec["cl_min"] <= p["cl"] <= spec["cl_max"]:
        v.append(f"CL{p['cl']}")
    mode = spec.get("expo")
    if mode in (True, "required"):
        if p["xmp"] and not p["expo"]:
            v.append("tylko XMP (bez EXPO)")
    if "type" not in p and p.get("speed_mts", 0) >= 4800:
        p["type"], p["type_inferred"] = "DDR5", True       # DDR4 nie występuje w tych prędkościach
    for key, label in (("type", "standard"), ("total_gb", "pojemność"), ("modules", "liczba modułów"), ("speed_mts", "MT/s"), ("cl", "CL")):
        if key not in p:
            miss.append(label)
    if mode in (True, "required"):
        if not p["expo"] and not p["xmp"]:
            miss.append("EXPO")
    elif mode == "preferred" and not p["expo"]:
        # EXPO jest mile widziane, ale jego brak w tytule nie blokuje oferty (sklepy rzadko go podają); XMP działa na AM5
        p["unverified"] = ["profil EXPO niepotwierdzony" + (" (XMP)" if p["xmp"] else "")]
    return _finish("ram", p, v, miss)


def _ssd(t: str, spec: dict) -> MatchResult:
    p = parse_ssd(t)
    v: list[str] = []
    miss: list[str] = []
    if p["external"]:
        v.append("dysk zewnętrzny")
    if p["sata"] and not p["nvme"]:
        v.append("SATA/2.5\"")
    cap = spec["capacity_tb"] * 1000
    if "capacity_gb" in p and p["capacity_gb"] != cap:
        v.append(f"pojemność {p['capacity_gb']} GB")
    if "gen" in p and p["gen"] != spec["pcie_gen"]:
        v.append(f"PCIe Gen{p['gen']}")
    if "read_mbs" in p and p["read_mbs"] < spec["min_read_mbs"]:
        v.append(f"odczyt {p['read_mbs']} MB/s")
    if p["dramless"]:
        v.append("bez DRAM")
    if spec.get("reject_qlc_without_dram") and p["qlc"]:
        if not p["dram"]:
            v.append("QLC bez cache DRAM")
        else:
            miss.append("QLC z DRAM - potwierdź")
    if not (p["nvme"] or p["m2"] or "gen" in p):
        miss.append("NVMe/M.2")
    for key, label in (("capacity_gb", "pojemność"), ("gen", "PCIe"), ("read_mbs", "odczyt")):
        if key not in p:
            miss.append(label)
    return _finish("ssd", p, v, miss)


def _brand_check(title_n: str, spec: dict, p: dict, v: list[str], miss: list[str]) -> None:
    """Marka z listy zaufanych (po tytule, nie po szumie ze strony). brand_mode: review (domyślnie) albo reject."""
    brands = spec.get("trusted_brands") or []
    if not brands:
        return
    found = next((b for b in brands if _brand_regex(b).search(title_n)), None)
    if found:
        p["brand"] = found
    elif spec.get("brand_mode", "review") == "reject":
        v.append("marka spoza listy zaufanych")
    else:
        miss.append("marka spoza listy zaufanych")


def _psu(t: str, spec: dict, title_n: str = "") -> MatchResult:
    p = parse_psu(t)
    v: list[str] = []
    miss: list[str] = []
    if p["not_pc"]:
        v.append("nie zasilacz ATX do PC")
    if "atx" in p and p["atx"] != spec["atx"]:
        v.append(f"ATX {p['atx']}")
    if "efficiency" in p and EFF_RANK[p["efficiency"]] < EFF_RANK[spec["min_efficiency"]]:
        v.append(f"80 PLUS {p['efficiency']}")
    if p.get("modular") == "none":
        v.append("niemodularny")
    elif "modular" in p and p["modular"] not in spec["modular"]:
        v.append(f"modularność {p['modular']}")
    if "watts" in p and p["watts"] < spec["min_watts"]:
        v.append(f"{p['watts']} W < {spec['min_watts']} W")
    for key, label in (("watts", "moc"), ("atx", "ATX 3.1"), ("efficiency", "80 PLUS"), ("modular", "modularność")):
        if key not in p:
            miss.append(label)
    _brand_check(title_n or t, spec, p, v, miss)
    return _finish("psu", p, v, miss)


def _brand_regex(brand: str) -> re.Pattern:
    tokens = [re.escape(x) for x in norm(brand).replace("!", "").split()]
    return re.compile(r"(?<![a-z0-9])" + r"[\s-]?".join(tokens) + r"(?![a-z0-9])", re.I)


def _mb(t: str, spec: dict) -> MatchResult:
    p = parse_mb(t)
    v: list[str] = []
    miss: list[str] = []
    if "socket" in p and p["socket"] != spec["socket"]:
        v.append(f"socket {p['socket']}")
    if "chipset" in p and p["chipset"] not in spec["chipsets"]:
        v.append(f"chipset {p['chipset']}")
    if "memory" in p and p["memory"] != "DDR5":
        v.append(f"pamięć {p['memory']}")
    if "form" in p and p["form"] not in spec["form_factors"]:
        v.append(f"format {p['form']}")
    if "chipset" not in p:
        miss.append("chipset")
    elif "socket" not in p:
        p["socket"], p["socket_inferred"] = "AM5", True   # dozwolone chipsety to chipsety AM5
    if "form" not in p:
        miss.append("format")
    return _finish("mb", p, v, miss)


def _cooler(t: str, spec: dict, title_n: str = "") -> MatchResult:
    p = parse_cooler(t)
    if title_n:   # typ chłodzenia oceniamy po tytule: opis strony zawiera szum (polecane produkty)
        tp = parse_cooler(title_n)
        p["aio"], p["low_profile"], p["not_cooler"] = tp["aio"], tp["low_profile"], tp["not_cooler"]
    v: list[str] = []
    miss: list[str] = []
    if p["not_cooler"]:
        v.append("akcesorium, nie chłodzenie CPU")
    if p["aio"]:
        v.append("chłodzenie wodne/AIO")
    if p["low_profile"]:
        v.append("niskoprofilowe")
    if p["socket_other_only"]:
        v.append("bez AM5")
    if "fan_mm" in p and p["fan_mm"] not in spec["fan_mm"]:
        v.append(f"wentylator {p['fan_mm']} mm")
    if "tdp_w" in p and p["tdp_w"] < spec["min_tdp_w"]:
        v.append(f"TDP {p['tdp_w']} W")
    _brand_check(title_n or t, spec, p, v, miss)
    if not p["am5"] and not p["socket_other_only"]:
        miss.append("AM5")
    if "tdp_w" not in p:
        miss.append("TDP")
    return _finish("cooler", p, v, miss)


def _case(t: str, spec: dict, title_n: str = "") -> MatchResult:
    """Obudowa: wymagany standard ATX (mid tower go z definicji obsługuje). Pozostałe parametry (klasa wieży,
    mesh, wentylatory, długość GPU) odrzucają ofertę tylko, gdy są wprost sprzeczne; brak danych = ostrzeżenie."""
    p = parse_case(t)
    if title_n:   # czy to w ogóle obudowa PC oceniamy po tytule (opis strony zawiera szum, np. "miejsca na dyski")
        p["not_case"] = parse_case(title_n)["not_case"]
    v: list[str] = []
    miss: list[str] = []
    if p["not_case"]:
        v.append("nie obudowa PC")
    if p.get("tower") == "other":
        v.append("nie mid tower")
    if p.get("small_only"):
        v.append("tylko mATX/ITX (brak ATX)")
    if re.search(r"\bsolid\b", title_n or t, re.I) and not p["mesh"]:
        v.append("front pełny (wersja Solid), nie airflow")
    if "fans" in p and p["fans"] < spec["min_fans"]:
        v.append(f"{p['fans']} wentylator(y) w zestawie")
    if "gpu_len_mm" in p and p["gpu_len_mm"] < spec["min_gpu_length_mm"]:
        v.append(f"max długość GPU {p['gpu_len_mm']} mm")
    _brand_check(title_n or t, spec, p, v, miss)
    if p["atx"]:
        p["atx_source"] = "podany"
    elif p.get("tower") == "mid":
        p["atx"], p["atx_source"] = True, "mid tower"      # mid tower obsługuje ATX z definicji
    else:
        miss.append("format ATX")
    unverified = []   # brak tych danych nie blokuje oferty (sklepy rzadko je podają), ale zostaje ostrzeżenie
    if "tower" not in p:
        unverified.append("klasa wieży")
    if spec.get("mesh_front") and not p["mesh"]:
        unverified.append("przód mesh/airflow")
    if "fans" not in p:
        unverified.append("liczba wentylatorów")
    if "gpu_len_mm" not in p:
        unverified.append("max długość GPU")
    if unverified:
        p["unverified"] = unverified
    return _finish("case", p, v, miss)


_SPEC_EVAL = {"ram": _ram, "ssd": _ssd, "psu": _psu, "mb": _mb, "cooler": _cooler, "case": _case}


def evaluate(slot: str, title: str, wl: Watchlist, extra: str = "") -> MatchResult:
    """Ocena oferty: title + opcjonalny extra (parametry z JSON-LD/strony produktu)."""
    title_n = norm(title)
    allow_tray = wl.settings["allow_oem_tray"] or (slot == "cpu" and wl.settings["allow_tray_cpu"])
    reason = reject_common(title_n, allow_tray)
    if reason:
        return MatchResult(REJECTED, slot, None, {}, reason)
    full = norm(f"{title} {extra}") if extra else title_n
    if slot in ("gpu", "cpu"):
        return _model_slot(slot, full, wl)
    if slot == "cooler":
        res = _cooler(full, wl.slots[slot].spec, title_n)
    elif slot == "case":
        res = _case(full, wl.slots[slot].spec, title_n)
    elif slot == "psu":
        res = _psu(full, wl.slots[slot].spec, title_n)
    else:
        res = _SPEC_EVAL[slot](full, wl.slots[slot].spec)
    if res.status == REVIEW and not _has_signal(slot, res.params):
        # brak jakiejkolwiek cechy tej części (np. czujnik czadu w kategorii RAM): to nie jest kandydat do weryfikacji
        return MatchResult(REJECTED, slot, None, res.params, f"brak cech części ({slot})")
    return res


_SIGNALS = {
    "ram": ("type", "total_gb", "speed_mts", "cl", "modules"),
    "ssd": ("capacity_gb", "gen", "read_mbs", "nvme", "m2"),
    "psu": ("watts", "efficiency", "atx", "modular"),
    "mb": ("chipset", "socket", "form", "memory"),
    "cooler": ("am5", "tdp_w", "fan_mm"),
    "case": ("tower", "atx", "mesh", "fans", "gpu_len_mm"),
}


def _has_signal(slot: str, params: dict) -> bool:
    return any(params.get(k) not in (None, False, 0, "") for k in _SIGNALS.get(slot, ()))
