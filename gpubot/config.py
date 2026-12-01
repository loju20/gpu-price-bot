"""Wczytywanie i walidacja watchlist.yml oraz shops.yml (komunikaty po polsku)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import yaml

# Kolejność logiczna: najpierw rdzeń (GPU, CPU), potem platforma, zasilanie i chłodzenie, na końcu SSD i obudowa
SLOTS = ("gpu", "cpu", "mb", "ram", "psu", "cooler", "ssd", "case")
MODEL_SLOTS = ("gpu", "cpu")
SPEC_SLOTS = tuple(s for s in SLOTS if s not in MODEL_SLOTS)

# dozwolone klucze spec per slot
SPEC_KEYS: dict[str, set[str]] = {
    "mb": {"socket", "chipsets", "form_factors"},
    "ram": {"type", "total_gb", "modules", "speeds_mts", "cl_min", "cl_max", "expo"},
    "ssd": {"capacity_tb", "pcie_gen", "min_read_mbs", "reject_qlc_without_dram"},
    "psu": {"atx", "min_efficiency", "modular", "min_watts", "prefer_watts", "prefer_within_pct", "trusted_brands", "brand_mode"},
    "cooler": {"type", "socket", "fan_mm", "min_tdp_w", "trusted_brands", "brand_mode"},
    "case": {"form", "tower", "mesh_front", "min_fans", "min_gpu_length_mm", "trusted_brands", "brand_mode"},
}
KNOWN_CHIPSETS = {"A620", "B650", "B650E", "B840", "B850", "X670", "X670E", "X870", "X870E"}
KNOWN_FORMS = {"ATX", "mATX", "ITX", "EATX"}
SETTINGS_DEFAULTS = {
    "allow_oem_tray": False,
    "allow_tray_cpu": True,
    "ram_cl_prefer_pct": 5,
    "candidates_per_shop_slot": 5,
    "drop_alert_pct": 5,
    "suspicious_promo_pct": 10,
}


class ConfigError(Exception):
    """Błąd configu; .errors to lista czytelnych komunikatów."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("Błędy konfiguracji:\n- " + "\n- ".join(errors))


@dataclass
class ModelEntry:
    id: str
    name: str
    vram_gb: int | None = None
    box: str = "any"            # any | required
    max_price: float | None = None

    @property
    def label(self) -> str:
        """Nazwa do wyświetlania; z pojemnością VRAM, gdy rozróżnia warianty (np. RTX 5060 Ti 8GB i 16GB)."""
        return f"{self.name} {self.vram_gb}GB" if self.vram_gb else self.name


@dataclass
class SlotConfig:
    name: str
    mode: str                   # model | spec
    models: list[ModelEntry] = field(default_factory=list)
    spec: dict = field(default_factory=dict)
    max_price: float | None = None      # limit ceny towaru w rankingu (sloty spec)
    alert_below: float | None = None    # próg alertu price_effective (sloty spec; dla modeli służy ModelEntry.max_price)
    min_price: float | None = None      # dolny próg sensownej ceny: tańsze oferty uznajemy za podejrzane/tandetne i pomijamy w rankingu


@dataclass
class Build:
    id: str
    gpu: str
    cpu: str


@dataclass
class Watchlist:
    budget_pln: float
    settings: dict
    slots: dict[str, SlotConfig]
    psu_by_gpu: dict[str, int]
    psu_margin_w: int
    builds: list[Build]
    priorities: dict[str, list[str]] = field(default_factory=dict)   # gpu/cpu: id modeli od najlepszego
    cpu_tdp_w: dict[str, int] = field(default_factory=dict)
    cooler_tdp_margin: float = 1.5
    budget_target_pln: float = 0                # cel (<= budget_pln); 0 = jak budżet

    def model_ids(self, slot: str) -> set[str]:
        return {m.id for m in self.slots[slot].models} if slot in self.slots else set()


@dataclass
class ShopConfig:
    name: str
    enabled: bool
    engine: str
    delay_s: float
    categories: dict[str, str]
    free_shipping_from: float | None = None
    reason: str = ""
    max_pages: int = 3
    default_shipping: float | None = None   # koszt dostawy, gdy sklep go nie podaje (oferta oznaczona jako szacowana)
    slot_pages: dict[str, int] = field(default_factory=dict)   # nadpisanie max_pages dla wybranych slotów (np. RAM głębiej)


@dataclass
class FeedConfig:
    name: str
    url_env: str                 # nazwa zmiennej środowiskowej z adresem feedu (adres zawiera token: sekret)
    format: str = "google"       # google | ceneo
    enabled: bool = True


@dataclass
class Shops:
    user_agent: str
    shops: dict[str, ShopConfig]
    feeds: list[FeedConfig] = field(default_factory=list)
    skapiec: dict = field(default_factory=lambda: {"enabled": False, "max_comp_pages": 40})

    def enabled(self) -> list[ShopConfig]:
        return [s for s in self.shops.values() if s.enabled]


def _num(v, allow_none=True) -> bool:
    if v is None:
        return allow_none
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _load_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError([f"Brak pliku {path}"]) from None
    except yaml.YAMLError as e:
        raise ConfigError([f"{path}: niepoprawny YAML ({e})"]) from None
    if not isinstance(data, dict):
        raise ConfigError([f"{path}: oczekiwano słownika na najwyższym poziomie"])
    return data


def parse_watchlist(data: dict, source: str = "watchlist.yml") -> Watchlist:
    err: list[str] = []
    budget = data.get("budget_pln")
    if not _num(budget, False) or budget <= 0:
        err.append("budget_pln musi być liczbą większą od 0")
    target = data.get("budget_target_pln", budget)
    if not _num(target, False) or (budget and _num(budget, False) and not 0 < target <= budget):
        err.append("budget_target_pln musi być liczbą > 0 i nie większą niż budget_pln (maksimum)")
    settings = dict(SETTINGS_DEFAULTS)
    raw_settings = data.get("settings") or {}
    for k, v in raw_settings.items():
        if k not in SETTINGS_DEFAULTS:
            err.append(f"settings.{k}: nieznane ustawienie (dozwolone: {', '.join(SETTINGS_DEFAULTS)})")
        else:
            settings[k] = v
    for k in ("ram_cl_prefer_pct", "drop_alert_pct", "suspicious_promo_pct"):
        if not _num(settings[k], False) or settings[k] < 0:
            err.append(f"settings.{k} musi być liczbą >= 0")
    if not isinstance(settings["candidates_per_shop_slot"], int) or settings["candidates_per_shop_slot"] < 1:
        err.append("settings.candidates_per_shop_slot musi być liczbą całkowitą >= 1")
    for key in ("allow_oem_tray", "allow_tray_cpu"):
        if not isinstance(settings[key], bool):
            err.append(f"settings.{key} musi być true/false")

    slots: dict[str, SlotConfig] = {}
    for name, raw in (data.get("slots") or {}).items():
        if name not in SLOTS:
            err.append(f"slots.{name}: nieznany slot (dozwolone: {', '.join(SLOTS)})")
            continue
        if not isinstance(raw, dict):
            err.append(f"slots.{name}: oczekiwano słownika")
            continue
        mode = raw.get("mode")
        expected = "model" if name in MODEL_SLOTS else "spec"
        if mode != expected:
            err.append(f"slots.{name}.mode: dla slotu {name} wymagany tryb '{expected}', podano '{mode}'")
            continue
        sc = SlotConfig(name, mode)
        if not _num(raw.get("max_price")) or (raw.get("max_price") or 0) < 0:
            err.append(f"slots.{name}.max_price: oczekiwano liczby >= 0 lub null")
        else:
            sc.max_price = raw.get("max_price")
        if not _num(raw.get("min_price")) or (raw.get("min_price") or 0) < 0:
            err.append(f"slots.{name}.min_price: oczekiwano liczby >= 0 lub null")
        else:
            sc.min_price = raw.get("min_price")
        if not _num(raw.get("alert_below")) or (raw.get("alert_below") or 0) < 0:
            err.append(f"slots.{name}.alert_below: oczekiwano liczby >= 0 lub null")
        else:
            sc.alert_below = raw.get("alert_below")
        if mode == "model":
            ids: set[str] = set()
            for i, m in enumerate(raw.get("models") or []):
                where = f"slots.{name}.models[{i}]"
                if not isinstance(m, dict) or not m.get("id") or not m.get("name"):
                    err.append(f"{where}: wymagane pola id i name")
                    continue
                if m["id"] in ids:
                    err.append(f"{where}: zdublowane id '{m['id']}'")
                ids.add(m["id"])
                if m.get("box", "any") not in ("any", "required"):
                    err.append(f"{where}.box: dozwolone 'any' lub 'required'")
                if m.get("vram_gb") is not None and (not isinstance(m["vram_gb"], int) or m["vram_gb"] <= 0):
                    err.append(f"{where}.vram_gb: oczekiwano dodatniej liczby całkowitej")
                if not _num(m.get("max_price")) or (m.get("max_price") or 0) < 0:
                    err.append(f"{where}.max_price: oczekiwano liczby >= 0 lub null")
                    continue
                sc.models.append(ModelEntry(m["id"], str(m["name"]), m.get("vram_gb"), m.get("box", "any"), m.get("max_price")))
            if not sc.models:
                err.append(f"slots.{name}.models: lista nie może być pusta")
        else:
            spec = raw.get("spec")
            if not isinstance(spec, dict) or not spec:
                err.append(f"slots.{name}.spec: wymagany niepusty słownik")
            else:
                for k in spec:
                    if k not in SPEC_KEYS[name]:
                        err.append(f"slots.{name}.spec.{k}: nieznany klucz (dozwolone: {', '.join(sorted(SPEC_KEYS[name]))})")
                sc.spec = spec
                _check_spec(name, spec, err)
        slots[name] = sc
    for s in SLOTS:
        if s not in slots and not any(e.startswith(f"slots.{s}") for e in err):
            err.append(f"slots.{s}: brak definicji slotu")

    psu = data.get("psu_by_gpu") or {}
    for gid, w in psu.items():
        if not isinstance(w, int) or w < 300 or w > 2000:
            err.append(f"psu_by_gpu.{gid}: moc zasilacza musi być liczbą całkowitą 300-2000 W (jest: {w!r})")
    margin = data.get("psu_margin_w", 0)
    if not isinstance(margin, int) or margin < 0:
        err.append("psu_margin_w musi być liczbą całkowitą >= 0")

    builds: list[Build] = []
    gpu_ids = {m.id for m in slots["gpu"].models} if "gpu" in slots else set()
    cpu_ids = {m.id for m in slots["cpu"].models} if "cpu" in slots else set()
    seen: set[str] = set()
    for i, b in enumerate(data.get("builds") or []):
        where = f"builds[{i}]"
        if not isinstance(b, dict) or not all(b.get(k) for k in ("id", "gpu", "cpu")):
            err.append(f"{where}: wymagane pola id, gpu, cpu")
            continue
        bid = str(b["id"])
        if bid in seen:
            err.append(f"{where}: zdublowany wariant '{bid}'")
        seen.add(bid)
        if b["gpu"] not in gpu_ids:
            err.append(f"{where}: nieznany model GPU '{b['gpu']}' (znane: {', '.join(sorted(gpu_ids))})")
        elif b["gpu"] not in psu:
            err.append(f"{where}: GPU '{b['gpu']}' nie ma wpisu w psu_by_gpu (potrzebny do doboru zasilacza)")
        if b["cpu"] not in cpu_ids:
            err.append(f"{where}: nieznany model CPU '{b['cpu']}' (znane: {', '.join(sorted(cpu_ids))})")
        builds.append(Build(bid, b["gpu"], b["cpu"]))

    cpu_tdp = data.get("cpu_tdp_w") or {}
    for cid, tdp in cpu_tdp.items():
        if not isinstance(tdp, int) or not 15 <= tdp <= 400:
            err.append(f"cpu_tdp_w.{cid}: TDP procesora musi być liczbą całkowitą 15-400 W (jest: {tdp!r})")
    margin_t = data.get("cooler_tdp_margin", 1.5)
    if not _num(margin_t, False) or not 1.0 <= margin_t <= 3.0:
        err.append("cooler_tdp_margin musi być liczbą 1.0-3.0")
    for b in builds:
        if b.cpu not in cpu_tdp:
            err.append(f"builds: CPU '{b.cpu}' nie ma wpisu w cpu_tdp_w (potrzebny do doboru chłodzenia)")

    priorities: dict[str, list[str]] = {}
    for slot, ids in ((s, (data.get("priorities") or {}).get(s)) for s in MODEL_SLOTS):
        if ids is None:
            continue
        known = {m.id for m in slots[slot].models} if slot in slots else set()
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            err.append(f"priorities.{slot}: oczekiwano listy id modeli (od najlepszego)")
        elif set(ids) - known or len(set(ids)) != len(ids):
            err.append(f"priorities.{slot}: nieznane lub zdublowane id {sorted((set(ids) - known) | {i for i in ids if ids.count(i) > 1})}")
        else:
            priorities[slot] = ids
    unknown_prio = set((data.get("priorities") or {})) - set(MODEL_SLOTS)
    if unknown_prio:
        err.append(f"priorities: dozwolone tylko {', '.join(MODEL_SLOTS)} (jest: {sorted(unknown_prio)})")

    if err:
        raise ConfigError([f"{source}: {e}" for e in err])
    return Watchlist(budget, settings, slots, {k: int(v) for k, v in psu.items()}, margin, builds, priorities,
                     {k: int(v) for k, v in cpu_tdp.items()}, float(margin_t) if _num(margin_t, False) else 1.5,
                     float(target) if _num(target, False) else float(budget))


def _check_spec(slot: str, spec: dict, err: list[str]) -> None:
    w = f"slots.{slot}.spec"
    if slot in ("psu", "cooler", "case"):
        tb = spec.get("trusted_brands", [])
        if not isinstance(tb, list) or not all(isinstance(b, str) and b.strip() for b in tb):
            err.append(f"{w}.trusted_brands: lista niepustych nazw marek (może być pusta)")
        if spec.get("brand_mode", "review") not in ("review", "reject"):
            err.append(f"{w}.brand_mode: dozwolone review (do weryfikacji) albo reject (odrzuć)")
    if slot == "mb":
        if spec.get("socket", "AM5") != "AM5":
            err.append(f"{w}.socket: obsługiwany tylko AM5")
        bad = [c for c in spec.get("chipsets", []) if c not in KNOWN_CHIPSETS]
        if bad or not spec.get("chipsets"):
            err.append(f"{w}.chipsets: nieznane/puste ({bad or 'brak'}); znane: {', '.join(sorted(KNOWN_CHIPSETS))}")
        bad = [f for f in spec.get("form_factors", []) if f not in KNOWN_FORMS]
        if bad or not spec.get("form_factors"):
            err.append(f"{w}.form_factors: nieznane/puste ({bad or 'brak'}); znane: {', '.join(sorted(KNOWN_FORMS))}")
    elif slot == "ram":
        if spec.get("type") not in ("DDR5",):
            err.append(f"{w}.type: obsługiwany tylko DDR5")
        for k in ("total_gb", "modules", "cl_min", "cl_max"):
            if not isinstance(spec.get(k), int) or spec[k] <= 0:
                err.append(f"{w}.{k}: oczekiwano dodatniej liczby całkowitej")
        if isinstance(spec.get("cl_min"), int) and isinstance(spec.get("cl_max"), int) and spec["cl_min"] > spec["cl_max"]:
            err.append(f"{w}: cl_min ({spec['cl_min']}) większe niż cl_max ({spec['cl_max']})")
        sp = spec.get("speeds_mts")
        if not isinstance(sp, list) or not sp or not all(isinstance(x, int) and 2000 <= x <= 12000 for x in sp):
            err.append(f"{w}.speeds_mts: oczekiwano listy liczb MT/s (2000-12000)")
        if spec.get("expo") not in (True, False, "required", "preferred"):
            err.append(f"{w}.expo: dozwolone required (true), preferred albo false")
    elif slot == "ssd":
        if not isinstance(spec.get("capacity_tb"), int) or spec["capacity_tb"] <= 0:
            err.append(f"{w}.capacity_tb: oczekiwano dodatniej liczby całkowitej (TB)")
        if spec.get("pcie_gen") not in (3, 4, 5):
            err.append(f"{w}.pcie_gen: dozwolone 3, 4, 5")
        if not isinstance(spec.get("min_read_mbs"), int) or spec["min_read_mbs"] <= 0:
            err.append(f"{w}.min_read_mbs: oczekiwano dodatniej liczby MB/s")
    elif slot == "psu":
        if spec.get("atx") not in ("3.0", "3.1"):
            err.append(f"{w}.atx: dozwolone \"3.0\" lub \"3.1\" (w cudzysłowie)")
        if spec.get("min_efficiency") not in ("bronze", "silver", "gold", "platinum", "titanium"):
            err.append(f"{w}.min_efficiency: dozwolone bronze/silver/gold/platinum/titanium")
        mod = spec.get("modular")
        if not isinstance(mod, list) or not mod or not set(mod) <= {"full", "semi"}:
            err.append(f"{w}.modular: lista z wartości full/semi")
        if not isinstance(spec.get("min_watts"), int) or not 300 <= spec["min_watts"] <= 2000:
            err.append(f"{w}.min_watts: liczba całkowita 300-2000")
        pw = spec.get("prefer_watts")
        if pw is not None and (not isinstance(pw, int) or not 300 <= pw <= 2000):
            err.append(f"{w}.prefer_watts: liczba całkowita 300-2000 lub brak")
        pp = spec.get("prefer_within_pct", 10)
        if not _num(pp, False) or not 0 <= pp <= 100:
            err.append(f"{w}.prefer_within_pct: liczba 0-100")
        tb = spec.get("trusted_brands", [])
        if not isinstance(tb, list) or not all(isinstance(b, str) and b.strip() for b in tb):
            err.append(f"{w}.trusted_brands: lista niepustych nazw marek (może być pusta)")
    elif slot == "cooler":
        if spec.get("type") != "air_tower":
            err.append(f"{w}.type: obsługiwany tylko air_tower")
        if spec.get("socket") != "AM5":
            err.append(f"{w}.socket: obsługiwany tylko AM5")
        fm = spec.get("fan_mm")
        if not isinstance(fm, list) or not fm or not all(isinstance(x, int) and 80 <= x <= 200 for x in fm):
            err.append(f"{w}.fan_mm: lista średnic wentylatora w mm (80-200)")
        if not isinstance(spec.get("min_tdp_w"), int) or spec["min_tdp_w"] <= 0:
            err.append(f"{w}.min_tdp_w: dodatnia liczba całkowita (W)")
    elif slot == "case":
        if spec.get("form") not in ("ATX", "mATX"):
            err.append(f"{w}.form: dozwolone ATX lub mATX")
        if spec.get("tower") != "mid":
            err.append(f"{w}.tower: obsługiwany tylko 'mid'")
        if not isinstance(spec.get("mesh_front"), bool):
            err.append(f"{w}.mesh_front: oczekiwano true/false")
        for k in ("min_fans", "min_gpu_length_mm"):
            if not isinstance(spec.get(k), int) or spec[k] <= 0:
                err.append(f"{w}.{k}: dodatnia liczba całkowita")


def parse_shops(data: dict, source: str = "shops.yml") -> Shops:
    err: list[str] = []
    ua = data.get("user_agent")
    if not isinstance(ua, str) or "gpu-price-bot" not in ua:
        err.append("user_agent: wymagany uczciwy opis bota (zawierający 'gpu-price-bot'); nie podszywamy się pod przeglądarkę")
    elif ua.lower().startswith("mozilla") or "chrome/" in ua.lower():
        err.append("user_agent: nie może udawać zwykłej przeglądarki")
    shops: dict[str, ShopConfig] = {}
    for name, raw in (data.get("shops") or {}).items():
        where = f"shops.{name}"
        if not isinstance(raw, dict):
            err.append(f"{where}: oczekiwano słownika")
            continue
        enabled = raw.get("enabled")
        if not isinstance(enabled, bool):
            err.append(f"{where}.enabled: oczekiwano true/false")
            continue
        engine = raw.get("engine", "http")
        if engine not in ("http", "browser"):
            err.append(f"{where}.engine: dozwolone http lub browser")
        delay = raw.get("delay_s", 4)
        if not _num(delay, False) or delay < 3:
            err.append(f"{where}.delay_s: minimum 3 s odstępu między zapytaniami")
        fs = raw.get("free_shipping_from")
        if not _num(fs) or (fs or 0) < 0:
            err.append(f"{where}.free_shipping_from: liczba >= 0 lub null")
        ds = raw.get("default_shipping")
        if not _num(ds) or (ds or 0) < 0:
            err.append(f"{where}.default_shipping: liczba >= 0 lub null")
        sp = raw.get("slot_pages") or {}
        if not isinstance(sp, dict) or any(k not in SLOTS or not isinstance(v, int) or not 1 <= v <= 12 for k, v in sp.items()):
            err.append(f"{where}.slot_pages: słownik slot -> liczba stron (1-12), sloty: {', '.join(SLOTS)}")
            sp = {}
        mp = raw.get("max_pages", 3)
        if not isinstance(mp, int) or not 1 <= mp <= 10:
            err.append(f"{where}.max_pages: liczba całkowita 1-10")
        cats = raw.get("categories") or {}
        host = None
        for slot, url in cats.items():
            if slot not in SLOTS:
                err.append(f"{where}.categories.{slot}: nieznany slot (dozwolone: {', '.join(SLOTS)})")
                continue
            u = urlsplit(str(url))
            if u.scheme != "https" or not u.netloc:
                err.append(f"{where}.categories.{slot}: adres musi być pełnym URL https")
                continue
            if host and u.netloc.removeprefix("www.") != host:
                err.append(f"{where}.categories.{slot}: inny host ({u.netloc}) niż pozostałe kategorie sklepu")
            host = host or u.netloc.removeprefix("www.")
        if enabled and not cats:
            err.append(f"{where}: sklep włączony, ale bez żadnej kategorii")
        if not enabled and not raw.get("reason"):
            err.append(f"{where}: wyłączony sklep wymaga pola reason (dlaczego pomijamy)")
        shops[name] = ShopConfig(name, enabled, engine, float(delay) if _num(delay, False) else 4.0, dict(cats),
                                 fs, raw.get("reason", ""), mp if isinstance(mp, int) else 3,
                                 ds if _num(ds) else None, dict(sp))
    feeds: list[FeedConfig] = []
    for i, raw in enumerate(data.get("feeds") or []):
        where = f"feeds[{i}]"
        if not isinstance(raw, dict) or not raw.get("name") or not raw.get("url_env"):
            err.append(f"{where}: wymagane pola name i url_env")
            continue
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(raw["url_env"])):
            err.append(f"{where}.url_env: nazwa zmiennej środowiskowej (np. EURO_FEED_URL); adresu feedu nie wpisujemy do pliku")
        if raw.get("format", "google") not in ("google", "ceneo"):
            err.append(f"{where}.format: dozwolone google lub ceneo")
        if not isinstance(raw.get("enabled", True), bool):
            err.append(f"{where}.enabled: true/false")
        feeds.append(FeedConfig(str(raw["name"]), str(raw["url_env"]), raw.get("format", "google"), bool(raw.get("enabled", True))))
    if not shops:
        err.append("shops: brak sklepów")
    if err:
        raise ConfigError([f"{source}: {e}" for e in err])
    sk = data.get("skapiec") or {}
    skapiec = {"enabled": bool(sk.get("enabled", False)), "max_comp_pages": sk.get("max_comp_pages", 40)}
    if not isinstance(sk.get("enabled", False), bool):
        err.append("skapiec.enabled: true/false")
    if not isinstance(skapiec["max_comp_pages"], int) or not 1 <= skapiec["max_comp_pages"] <= 120:
        err.append("skapiec.max_comp_pages: liczba całkowita 1-120")
    if err:
        raise ConfigError([f"{source}: {e}" for e in err])
    return Shops(ua, shops, feeds, skapiec)


def load_watchlist(path: str | Path = "watchlist.yml") -> Watchlist:
    return parse_watchlist(_load_yaml(Path(path)), str(path))


def load_shops(path: str | Path = "shops.yml") -> Shops:
    return parse_shops(_load_yaml(Path(path)), str(path))


def coverage(shops: Shops) -> dict[str, list[str]]:
    """slot -> lista włączonych sklepów, które go obsługują."""
    return {s: [sh.name for sh in shops.enabled() if s in sh.categories] for s in SLOTS}
