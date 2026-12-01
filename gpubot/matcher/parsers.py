"""Parsery parametrów z nazw/opisów (tekst znormalizowany przez common.norm)."""
from __future__ import annotations

import re

I = re.I
EFF_RANK = {"white": 0, "bronze": 1, "silver": 2, "gold": 3, "platinum": 4, "titanium": 5}


def parse_ram(t: str) -> dict:
    d: dict = {}
    m = re.search(r"\b(\d)\s?x\s?(\d{1,3})\s?gb\b", t, I)
    if m:
        d["modules"], d["total_gb"] = int(m[1]), int(m[1]) * int(m[2])
    else:
        m = re.search(r"\b(\d{1,3})\s?gb\b", t, I)
        if m:
            d["total_gb"] = int(m[1])
        k = re.search(r"\b([24])\s+(\d{1,2})\s?gb\b", t, I)          # zapis "32GB 2 16GB" (bez "x")
        if k and d.get("total_gb") == int(k[1]) * int(k[2]):
            d["modules"] = int(k[1])
        elif d.get("total_gb") and re.search(r"\bdc\b|dual[- ]?channel|dual[- ]?kit", t, I):
            d["modules"] = 2                                         # "DC" / dual channel = zestaw 2 modułów
    m = re.search(r"\bddr\s?-?([2-5])\b", t, I)
    if m:
        d["type"] = f"DDR{m[1]}"
    m = (re.search(r"\b(\d{4,5})\s?(?:mt/s|mhz|mt)\b", t, I) or re.search(r"\bddr5[- ](\d{4,5})\b", t, I)
         or re.search(r"\b([4-9]\d{3})\b(?=\W+(?:\w+\W+){0,2}cl\s?-?\d{2}\b)", t, I))   # np. "6000 CL30"
    if m:
        d["speed_mts"] = int(m[1])
    m = (re.search(r"\bcl\s?-?(\d{2})\b", t, I) or re.search(r"\b(\d{2})-\d{2}-\d{2}-\d{2,3}\b", t)
         or (re.search(r"\bc([2-5]\d)\b", t, I) if re.search(r"ddr5", t, I) else None))   # zapis G.Skill: "DDR5-6000 ... C36"
    if m:
        d["cl"] = int(m[1])
    d["expo"] = bool(re.search(r"\bexpo\b", t, I))
    d["xmp"] = bool(re.search(r"\bxmp\b", t, I))
    # ECC tylko gdy to faktycznie pamięć ECC: ignorujemy "ECC: Nie", "non-ECC", "bez ECC" i "On-Die ECC" (standard w DDR5)
    ecc_text = re.sub(r"(obs[lł]uga\s+)?ecc\s*:\s*nie|non[- ]?ecc|bez\s+ecc|on[- ]?die\s+ecc|odecc|korekcja\s*:\s*nie", " ", t, flags=I)
    d["sodimm"] = bool(re.search(r"so-?dimm|\becc\b|rdimm|registered|serwer", ecc_text, I))
    return d


def parse_ssd(t: str) -> dict:
    d: dict = {}
    m = re.search(r"\b(\d{1,2})\s?tb\b", t, I)
    if m:
        d["capacity_gb"] = int(m[1]) * 1000
    else:
        m = re.search(r"\b(\d{3,4})\s?gb\b", t, I)
        if m:
            d["capacity_gb"] = int(m[1])
    if d.get("capacity_gb") == 1024:
        d["capacity_gb"] = 1000
    d["nvme"] = bool(re.search(r"nvme", t, I))
    d["m2"] = bool(re.search(r"\bm\.?2\b", t, I))
    d["sata"] = bool(re.search(r"\bsata\b|2[.,]5\s?(?:\"|cala|in\b)", t, I))
    d["external"] = bool(re.search(r"zewnetrzn|przenosn|portable|\busb\b|thunderbolt", t, I))
    m = re.search(r"(?:pcie|pci-e|pci express)\s*(?:nvme\s*)?(?:gen\.?\s*)?([345])(?:\.0)?\b", t, I) or re.search(r"\bgen\.?\s?([345])\b", t, I)
    if m:
        d["gen"] = int(m[1])
    m = re.search(r"(?:odczyt\w*|read)[^0-9]{0,15}(\d{4,5})", t, I) or re.search(r"\b(\d{4,5})\s?(?:/\s?\d{4,5}\s?)?mb/?s\b", t, I)
    if m:
        d["read_mbs"] = int(m[1])
    if "gen" not in d and "read_mbs" in d:
        r = d["read_mbs"]
        if 4500 <= r <= 7600:
            d["gen"], d["gen_inferred"] = 4, True
        elif r > 8000:
            d["gen"], d["gen_inferred"] = 5, True
    d["qlc"] = bool(re.search(r"\bqlc\b", t, I))
    d["dramless"] = bool(re.search(r"dram-?\s?less|bez dram|\bhmb\b", t, I))
    d["dram"] = bool(re.search(r"\bdram\b", t, I)) and not d["dramless"]
    return d


def parse_psu(t: str) -> dict:
    d: dict = {}
    m = re.search(r"\b(\d{3,4})\s?w\b", t, I)
    if m:
        d["watts"] = int(m[1])
    m = re.search(r"80\s?(?:plus|\+)\s*(white|bronze|silver|gold|platinum|titanium)", t, I) or re.search(r"\b(bronze|silver|gold|platinum|titanium)\b", t, I)
    if m:
        d["efficiency"] = m[1].lower()
    m = re.search(r"atx\s?(?:ver\.?\s?)?(3\.[01]|2\.\d+|3)\b", t, I)
    if m:
        d["atx"] = "3.0" if m[1] == "3" else m[1]
    if re.search(r"(nie|non|bez)[- ]?modular", t, I):
        d["modular"] = "none"
    elif re.search(r"semi[- ]?modular|polmodular", t, I):
        d["modular"] = "semi"
    elif re.search(r"full[- ]?modular|fully[- ]?modular|(pelnie|pelny|pelno)\s?modular|modular", t, I):
        d["modular"] = "full"
    d["not_pc"] = bool(re.search(r"\bups\b|awaryjn|do laptop|\bled\b|sieciow|impulsow|do konsol|do drukark|do routera|\bpoe\b", t, I))
    return d


def parse_mb(t: str) -> dict:
    d: dict = {}
    up = t.upper()
    m = re.search(r"(?<![A-Z0-9])([ABHXZQW]\d{3}E?)(M?)(?![0-9])", up)
    if m:
        d["chipset"] = m[1]
        if m[2] == "M":
            d["form_hint"] = "mATX"
    if re.search(r"\bAM5\b", up):
        d["socket"] = "AM5"
    elif re.search(r"\bAM4\b", up):
        d["socket"] = "AM4"
    elif re.search(r"\bLGA\s?-?\d{3,4}\b", up):
        d["socket"] = "Intel"
    m = re.search(r"\bDDR([345])\b", up)
    if m:
        d["memory"] = f"DDR{m[1]}"
    if re.search(r"\bE-?ATX\b|\bSSI\b", up):
        d["form"] = "EATX"
    elif re.search(r"MINI[- ]?ITX|\bM?ITX\b", up):
        d["form"] = "ITX"
    elif re.search(r"MICRO[- ]?ATX|\bM-?ATX\b", up):
        d["form"] = "mATX"
    elif re.search(r"\bATX\b", up):
        d["form"] = "ATX"
    elif d.get("form_hint"):
        d["form"] = d["form_hint"]
    return d


def parse_cooler(t: str) -> dict:
    d: dict = {}
    d["aio"] = bool(re.search(r"\baio\b|wodne|liquid|water|cieczow|glacier", t, I))
    d["low_profile"] = bool(re.search(r"low[- ]?profile|\blp\b|slim|\bsff\b|pasywn|\bmini\b", t, I))
    d["not_cooler"] = bool(re.search(r"^\W*(wentylator|pasta|podkladka|mocowanie|zestaw montazowy)\b|pasta termo|secure frame|contact frame|bracket|backplate|ramka|uchwyt", t, I))
    d["am5"] = bool(re.search(r"\bam5\b", t, I))
    d["socket_other_only"] = bool(re.search(r"\b(am4|lga\s?\d{3,4}|1700|1851)\b", t, I)) and not d["am5"]
    m = re.search(r"\b(80|92|120|140|200)\s?mm\b", t, I)
    if m:
        d["fan_mm"] = int(m[1])
    m = re.search(r"\btdp[^0-9]{0,40}(\d{3})\s?w?\b|\b(\d{3})\s?w\s?tdp\b", t, I)
    if m:
        d["tdp_w"] = int(next(g for g in m.groups() if g))
    return d


def parse_case(t: str) -> dict:
    d: dict = {}
    d["not_case"] = bool(re.search(r"podwodn|do dysk|na dysk|dysku|kieszen|enclosure|\bnas\b|do telefon|do laptop|do konsol", t, I))
    if re.search(r"\b(mid|midi|middle)[- ]?tower\b|srednia wieza|\bmidi\b", t, I):
        d["tower"] = "mid"        # np. "Typ obudowy: Middle Tower" (nawet gdy obsługuje płyty Mini-ITX)
    elif re.search(r"mini[- ]?tower|micro[- ]?tower|\bitx\b|\bsff\b|\bcube\b|full[- ]?tower|big[- ]?tower|\bhtpc\b", t, I):
        d["tower"] = "other"
    stripped = re.sub(r"micro[- ]?atx|\bm-?atx\b|\be-?atx\b", "", t, flags=I)
    d["atx"] = bool(re.search(r"\batx\b", stripped, I))
    d["small_only"] = (bool(re.search(r"micro[- ]?atx|\bm-?atx\b|mini[- ]?itx|\bm-?itx\b", t, I)) and not d["atx"]
                       and d.get("tower") != "mid")
    d["mesh"] = bool(re.search(r"mesh|siatk|airflow|perforowan|\bflow\b", t, I))
    m = (re.search(r"zainstalowan\w+\s+wentylator\w*\W{0,3}(\d)\b", t, I) or re.search(r"\b(\d)\s?x\s?(?:wentylator\w*|fan\w*)", t, I)
         or re.search(r"\b(\d)\s?(?:wentylator\w*|fans?)\b", t, I))
    if m:
        d["fans"] = int(m[1])
    m = re.search(r"(?:gpu|vga|kart\w*\s*graficzn\w*)[^0-9]{0,40}(\d{3})\s?mm", t, I)
    if m:
        d["gpu_len_mm"] = int(m[1])
    return d
