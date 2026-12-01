from pathlib import Path

import pytest

from gpubot.config import load_watchlist
from gpubot.matcher import OK, REJECTED, REVIEW, evaluate

WL = load_watchlist(Path(__file__).resolve().parent.parent / "watchlist.yml")


def ev(slot, title, extra=""):
    return evaluate(slot, title, WL, extra)


def model_of(slot, title):
    r = ev(slot, title)
    return r.model_id if r.status == OK else (r.status, r.model_id)


# --- GPU: modele nie mogą się mieszać -------------------------------------------------
@pytest.mark.parametrize("title,expected", [
    ("Karta graficzna Sapphire Radeon RX 9070 PULSE 16GB GDDR6", "rx-9070"),
    ("Sapphire PULSE AMD Radeon RX 9070 XT 16GB GDDR6", "rx-9070-xt"),
    ("ASUS PRIME Radeon RX9070XT OC 16GB", "rx-9070-xt"),
    ("Gigabyte GeForce RTX 5070 WINDFORCE OC 12GB GDDR7", "rtx-5070"),
    ("MSI GeForce RTX 5070 Ti 16GB GAMING TRIO OC", "rtx-5070-ti"),
    ("MSI GeForce RTX 5070Ti 16GB VENTUS 3X", "rtx-5070-ti"),
    ("ASUS Dual GeForce RTX 5060 Ti 16GB GDDR7", "rtx-5060-ti-16"),
])
def test_gpu_models(title, expected):
    assert model_of("gpu", title) == expected


def test_rx9070_is_not_xt_and_5070_is_not_ti():
    assert ev("gpu", "Radeon RX 9070 XT 16GB").model_id == "rx-9070-xt"
    assert ev("gpu", "Radeon RX 9070 16GB").model_id == "rx-9070"
    assert ev("gpu", "Radeon RX 9070 GRE 12GB").status == REJECTED
    assert ev("gpu", "GeForce RTX 5070 Ti 16GB").model_id == "rtx-5070-ti"
    assert ev("gpu", "GeForce RTX 5070 SUPER 18GB").status == REJECTED


def test_5060ti_8gb_rejected_16gb_ok_unknown_review():
    r8 = ev("gpu", "MSI GeForce RTX 5060 Ti 8GB VENTUS 2X")
    assert r8.status == OK and r8.model_id == "rtx-5060-ti-8"                  # wariant 8 GB to osobny model
    r16 = ev("gpu", "MSI GeForce RTX 5060 Ti 16GB VENTUS 2X")
    assert r16.status == OK and r16.model_id == "rtx-5060-ti-16"
    assert ev("gpu", "MSI GeForce RTX 5060 Ti 12GB").status == REJECTED          # inna pamięć, bez modelu w watchliście
    r = ev("gpu", "MSI GeForce RTX 5060 Ti VENTUS 2X")
    assert r.status == REVIEW and r.missing == ["vram"]
    assert ev("gpu", "MSI GeForce RTX 5060 Ti VENTUS 2X", extra="Pamięć: 16 GB GDDR7").status == OK


def test_gpu_unknown_model_rejected():
    r = ev("gpu", "GeForce RTX 5080 16GB")
    assert r.status == REJECTED and r.reason == "poza watchlistą"


# --- CPU ----------------------------------------------------------------------------
@pytest.mark.parametrize("title,expected", [
    ("Procesor AMD Ryzen 5 9600X, 3.9 GHz, 32 MB, BOX", "r5-9600x"),
    ("AMD Ryzen 7 7800X3D, 4.2GHz, 96MB, BOX", "r7-7800x3d"),
    ("AMD Ryzen 7 9800X3D BOX", "r7-9800x3d"),
    ("AMD Ryzen 5 7500F, 3.7GHz, 32MB, BOX", "r5-7500f"),
])
def test_cpu_models(title, expected):
    assert model_of("cpu", title) == expected


def test_cpu_lookalikes_rejected():
    assert ev("cpu", "AMD Ryzen 5 9600 BOX").status == REJECTED
    assert ev("cpu", "AMD Ryzen 5 9600X3D BOX").status == REJECTED
    assert ev("cpu", "AMD Ryzen 7 7800X BOX").status == REJECTED
    assert ev("cpu", "AMD Ryzen 7 9800X3D BOX").model_id == "r7-9800x3d"


def test_cpu_tray_is_allowed_for_cpu_only():
    for t in ("AMD Ryzen 5 7500F, 3.7GHz, 32MB, TRAY", "AMD Ryzen 5 7500F MPK", "AMD Ryzen 5 7500F 3.7GHz 32MB", "AMD Ryzen 5 7500F BOX"):
        r = ev("cpu", t)
        assert r.status == OK and r.model_id == "r5-7500f", t
    assert ev("cpu", "AMD Ryzen 5 9600X TRAY").status == OK
    assert ev("ram", "Kingston FURY 32GB (2x16GB) DDR5 6000MT/s CL30 EXPO OEM").status == REJECTED       # inne części: nadal bez tray/OEM
    assert ev("ssd", "Dysk SSD Kingston NV3 1TB M.2 PCIe 4.0 NVMe 6000MB/s Bulk").status == REJECTED


def test_cpu_tray_can_be_forbidden_and_box_required(monkeypatch):
    monkeypatch.setitem(WL.settings, "allow_tray_cpu", False)
    assert ev("cpu", "AMD Ryzen 5 9600X TRAY").status == REJECTED
    monkeypatch.setattr(WL.slots["cpu"].models[0], "box", "required")
    r = ev("cpu", "AMD Ryzen 5 7500F 3.7GHz 32MB")
    assert r.status == REVIEW and r.missing == ["box"]
    assert ev("cpu", "AMD Ryzen 5 7500F BOX").status == OK


def test_allow_oem_tray_flag_for_all_slots(monkeypatch):
    monkeypatch.setitem(WL.settings, "allow_oem_tray", True)
    assert ev("ram", "Kingston FURY 32GB (2x16GB) DDR5 6000MT/s CL30 EXPO OEM").status == OK


# --- wspólne odrzucenia -----------------------------------------------------------------
@pytest.mark.parametrize("slot,title", [
    ("gpu", "Laptop ASUS ROG Strix G16 RTX 5070 Ti 32GB"),
    ("gpu", "Komputer gamingowy MSI Codex Ryzen 7 RTX 5070"),
    ("gpu", "Zestaw komputerowy Ryzen 5 9600X + RX 9070"),
    ("gpu", "Gigabyte RX 9070 XT GAMING OC - OUTLET uszkodzone opakowanie"),
    ("gpu", "Karta graficzna RTX 5070 używana"),
    ("gpu", "Karta graficzna RTX 5070 powystawowa"),
    ("cpu", "AMD Ryzen 5 9600X + płyta główna ASUS B650"),
    ("gpu", "Wspornik karty graficznej do RTX 5070"),
])
def test_common_rejects(slot, title):
    assert ev(slot, title).status == REJECTED


# --- RAM -------------------------------------------------------------------------------
GOOD_RAM = "Kingston FURY Beast 32GB (2x16GB) DDR5 6000MT/s CL{cl} EXPO"


@pytest.mark.parametrize("cl", [30, 32, 34, 36])
def test_ram_cl_accepted(cl):
    r = ev("ram", GOOD_RAM.format(cl=cl))
    assert r.status == OK and r.params["cl"] == cl


@pytest.mark.parametrize("cl", [37, 38, 40])
def test_ram_cl_rejected(cl):
    r = ev("ram", GOOD_RAM.format(cl=cl))
    assert r.status == REJECTED and f"CL{cl}" in r.reason


@pytest.mark.parametrize("title", [
    "Corsair Vengeance 32GB (1x32GB) DDR5 6000MT/s CL30 EXPO",
    "G.Skill Trident Z5 32GB (2x16GB) DDR4 3600MT/s CL16",
    "Kingston FURY 16GB (2x8GB) DDR5 6000MT/s CL30 EXPO",
    "Kingston FURY 64GB (2x32GB) DDR5 6000MT/s CL30 EXPO",
    "Kingston FURY 64GB (4x16GB) DDR5 6000MT/s CL30 EXPO",
    "Kingston FURY Impact 32GB (2x16GB) DDR5 5600MT/s CL30 SO-DIMM",
    "Kingston FURY 32GB (2x16GB) DDR5 6400MT/s CL32 EXPO",
])
def test_ram_wrong_variants_rejected(title):
    assert ev("ram", title).status == REJECTED


def test_ram_missing_cl_goes_to_review_not_ranking():
    r = ev("ram", "Pamięć RAM Lexar THOR 32GB (2x16GB) DDR5 6000MT/s EXPO")
    assert r.status == REVIEW and "CL" in r.missing
    assert ev("ram", "Pamięć RAM Lexar THOR 32GB (2x16GB) DDR5 6000MT/s EXPO", extra="Opóźnienia: CL30").status == OK


def test_ram_timing_notation_and_polish_title():
    r = ev("ram", "Pamięć DDR5 G.Skill Flare X5 32GB (2x16GB) 6000MHz 30-38-38-96 EXPO")
    assert r.status == OK and r.params["cl"] == 30
    assert ev("ram", "Pamięć DDR5 32GB (2 x 16GB) 6000 MT/s CL36 AMD EXPO").status == OK


# --- SSD -------------------------------------------------------------------------------
def test_ssd_ok_and_rejects():
    assert ev("ssd", "Dysk SSD Samsung 990 EVO Plus 1TB M.2 PCIe Gen4 NVMe 7150/6300 MB/s").status == OK
    assert ev("ssd", "Dysk SSD Kingston NV3 1TB M.2 PCIe 4.0 NVMe 6000MB/s").status == OK
    assert ev("ssd", "Dysk SSD WD Black SN850X 1TB M.2 PCIe Gen4 NVMe 7300MB/s").params["gen"] == 4
    assert ev("ssd", "Dysk SSD Kingston NV2 1TB M.2 PCIe 3.0 NVMe 3500MB/s").status == REJECTED
    assert ev("ssd", "Dysk SSD Crucial T705 1TB M.2 PCIe Gen5 NVMe 13600MB/s").status == REJECTED
    assert ev("ssd", "Dysk SSD Crucial MX500 1TB SATA 2.5\"").status == REJECTED
    assert ev("ssd", "Dysk SSD Samsung 990 EVO Plus 2TB M.2 PCIe Gen4 NVMe 7250MB/s").status == REJECTED
    assert ev("ssd", "Dysk SSD Samsung 990 EVO Plus 500GB M.2 PCIe Gen4 NVMe 7000MB/s").status == REJECTED
    assert ev("ssd", "Dysk SSD Samsung T7 1TB USB-C zewnętrzny").status == REJECTED
    assert ev("ssd", "Dysk SSD Crucial P3 Plus 1TB M.2 PCIe Gen4 NVMe 5000MB/s QLC").status == REJECTED
    assert ev("ssd", "Dysk SSD Lexar NM790 1TB M.2 PCIe Gen4 NVMe 7400MB/s bez DRAM").status == REJECTED


def test_ssd_read_below_5000_and_missing_data():
    assert ev("ssd", "Dysk SSD XYZ 1TB M.2 PCIe Gen4 NVMe 4800MB/s").status == REJECTED
    r = ev("ssd", "Dysk SSD Lexar NM790 1TB M.2 NVMe")
    assert r.status == REVIEW and "PCIe" in r.missing and "odczyt" in r.missing


def test_ssd_gen_inferred_from_read_speed():
    r = ev("ssd", "Dysk SSD Kingston KC3000 1TB M.2 NVMe 7000MB/s")
    assert r.status == OK and r.params["gen_inferred"] is True


# --- Zasilacz --------------------------------------------------------------------------
def test_psu_ok_and_rejects():
    ok = "Zasilacz MSI MAG A750GL PCIE5 750W 80 PLUS Gold ATX 3.1 modularny"
    r = ev("psu", ok)
    assert r.status == OK and r.params["watts"] == 750
    assert ev("psu", "Zasilacz Corsair RM850e 850W 80 PLUS Gold ATX 3.1 Full Modular").status == OK
    assert ev("psu", "Zasilacz be quiet! Pure Power 12 M 750W 80 PLUS Gold ATX 3.1 semi-modular").status == OK
    assert ev("psu", "Zasilacz Seasonic Focus 750W 80 PLUS Platinum ATX 3.1 modularny").status == OK
    assert ev("psu", "Zasilacz 750W 80 PLUS Gold ATX 3.0 modularny").status == REJECTED
    assert ev("psu", "Zasilacz 750W 80 PLUS Bronze ATX 3.1 modularny").status == REJECTED
    assert ev("psu", "Zasilacz 750W 80 PLUS Gold ATX 3.1 niemodularny").status == REJECTED
    assert ev("psu", "Zasilacz 550W 80 PLUS Gold ATX 3.1 modularny").status == REJECTED
    assert ev("psu", "Zasilacz awaryjny UPS 850W").status == REJECTED
    assert ev("psu", "Zasilacz do laptopa 65W").status == REJECTED


def test_psu_missing_atx31_goes_to_review():
    r = ev("psu", "Zasilacz Corsair RM750e 750W 80 PLUS Gold modularny")
    assert r.status == REVIEW and r.missing == ["ATX 3.1"]


def test_psu_untrusted_brand_goes_to_review_and_extra_can_not_fix_it():
    r = ev("psu", "Zasilacz Silentium PC Supremo 750W 80 PLUS Gold ATX 3.1 modularny")
    assert r.status == REVIEW and r.missing == ["marka spoza listy zaufanych"]
    ok = ev("psu", "Zasilacz be quiet! Straight Power 12 750W 80 PLUS Platinum ATX 3.1 modularny")
    assert ok.status == OK and ok.params["brand"] == "be quiet!"
    assert ev("psu", "Zasilacz MSI MAG A850GL PCIE5 850W 80 PLUS Gold ATX 3.1 modularny").params["brand"] == "MSI"


def test_psu_brand_filter_off_when_list_empty(monkeypatch):
    monkeypatch.setitem(WL.slots["psu"].spec, "trusted_brands", [])
    assert ev("psu", "Zasilacz Silentium PC Supremo 750W 80 PLUS Gold ATX 3.1 modularny").status == OK


# --- Płyta główna ----------------------------------------------------------------------
def test_mb_ok_variants():
    assert ev("mb", "Płyta główna ASUS PRIME B650-PLUS WIFI (AM5, DDR5, ATX)").status == OK
    assert ev("mb", "MSI PRO B850-P WIFI (B850, AM5, ATX, DDR5)").status == OK
    assert ev("mb", "Gigabyte B650M K (AM5, mATX, DDR5)").status == OK
    assert ev("mb", "ASUS TUF GAMING B650M-PLUS AM5 DDR5").params["form"] == "mATX"
    assert ev("mb", "ASRock X870 Pro RS (AM5, ATX, DDR5)").status == OK


def test_mb_rejects():
    assert ev("mb", "ASUS TUF GAMING X870E-PLUS WIFI (AM5, ATX, DDR5)").status == REJECTED   # X870E poza limitem
    assert ev("mb", "MSI PRO B550-A (AM4, ATX, DDR4)").status == REJECTED
    assert ev("mb", "ASUS PRIME B760-PLUS (LGA1700, DDR5, ATX)").status == REJECTED
    assert ev("mb", "ASUS ROG STRIX B650E-I GAMING WIFI (AM5, Mini-ITX, DDR5)").status == REJECTED
    assert ev("mb", "ASUS PRIME A620M-A (AM5, mATX, DDR5)").status == REJECTED


def test_mb_missing_form_factor_is_review():
    r = ev("mb", "ASUS PRIME B650 WIFI")
    assert r.status == REVIEW and r.missing == ["format"]
    assert ev("mb", "ASUS PRIME B650 WIFI", extra="Format płyty: ATX").status == OK


# --- Chłodzenie CPU --------------------------------------------------------------------
def test_cooler_ok_and_rejects():
    r = ev("cooler", "Thermalright Peerless Assassin 120 SE AM5 TDP 260W 120mm")
    assert r.status == OK
    assert ev("cooler", "Chłodzenie wodne Arctic Liquid Freezer III 360 AM5").status == REJECTED
    assert ev("cooler", "Chłodzenie CPU DeepCool AK400 AM5 TDP 220W").status == OK
    assert ev("cooler", "Chłodzenie CPU low profile AM5 TDP 95W").status == REJECTED
    assert ev("cooler", "Chłodzenie CPU Noctua NH-U12S AM4 TDP 140W 120mm").status == REJECTED
    assert ev("cooler", "Chłodzenie CPU Cooler 92mm AM5 TDP 100W").status == REJECTED
    assert ev("cooler", "Wentylator 120mm ARGB do obudowy").status == REJECTED


def test_cooler_missing_am5_or_tdp_is_review():
    assert ev("cooler", "Chłodzenie CPU Scythe Fuma 3 120mm").status == REVIEW
    r = ev("cooler", "Chłodzenie CPU DeepCool AK620 AM5")
    assert r.status == REVIEW and r.missing == ["TDP"]


# --- Obudowa ---------------------------------------------------------------------------
def test_case_ok_and_reject():
    t = "Obudowa Fractal Design Air 903 Max Mid Tower ATX mesh 4x wentylator, GPU do 400 mm"
    assert ev("case", t).status == OK
    assert ev("case", "Obudowa Fractal Design Pop Air Mid Tower ATX mesh 3 wentylatory GPU 405 mm").status == OK
    assert ev("case", "Obudowa Mini Tower mATX mesh 2x wentylator GPU 330 mm").status == REJECTED
    assert ev("case", "Obudowa Mid Tower ATX mesh 1x wentylator GPU 380 mm").status == REJECTED
    assert ev("case", "Obudowa Mid Tower ATX mesh 2x wentylator GPU 320 mm").status == REJECTED
    assert ev("case", "Obudowa dysku zewnętrznego M.2 NVMe").status == REJECTED
    assert ev("case", "Obudowa podwodna do aparatu").status == REJECTED


def test_case_no_data_goes_to_review():
    r = ev("case", "Obudowa MSI MAG FORGE 320R AIRFLOW")
    assert r.status == REVIEW
    assert r.missing == ["format ATX"]


def test_case_without_mesh_and_fan_data_is_ok_with_warning():
    spec = "Typ obudowy|Midi Tower|Standard płyty|ATX|Maksymalna długość karty graficznej|380 mm"
    r = ev("case", "Obudowa Endorfy Test Case", spec)
    assert r.status == OK and r.params["unverified"] == ["przód mesh/airflow", "liczba wentylatorów"]
    assert ev("case", "Obudowa Endorfy Test Case 1x wentylator", spec).status == REJECTED      # wprost sprzeczne z wymaganiem


# --- parametry ze stron produktów (tekst po nagłówku "Specyfikacja") --------------------------------------------
def test_case_from_real_spec_text_middle_tower_with_itx_support():
    spec = ("Specyfikacja|Typ obudowy|Middle Tower|Standard płyty głównej|ATX|m-ATX|Mini-ITX|"
            "Maksymalna długość karty graficznej|370 mm|Maksymalna liczba wentylatorów|8|"
            "Opcje montażu wentylatorów|1 x 120 mm (tył) - chłodnica|Liczba zainstalowanych wentylatorów|4")
    r = ev("case", "NZXT H5 FLOW RGB (2024) Black", spec)
    assert r.status == OK and r.params["fans"] == 4 and r.params["gpu_len_mm"] == 370 and r.params["tower"] == "mid"


def test_cooler_type_decided_by_title_not_by_page_noise():
    noise = "Inni oglądali|Chłodzenie wodne Arctic Liquid Freezer III 360|TDP 300 W AM5"
    r = ev("cooler", "Endorfy Spartan 5 120mm", noise)
    assert r.status == OK and r.params["tdp_w"] == 300
    assert ev("cooler", "Chłodzenie wodne Arctic Liquid Freezer III 360 AM5", "TDP 300 W").status == REJECTED


def test_cooler_tdp_with_words_between():
    assert ev("cooler", "DeepCool AK620 AM5", "Maksymalny TDP procesora: 260 W").params["tdp_w"] == 260


# --- obudowa: wymagany ATX, reszta jako ostrzeżenia ------------------------------------------------------------
def test_case_midi_tower_implies_atx_and_missing_details_are_warnings():
    r = ev("case", "Endorfy Volcano AQ500 ARGB Midi MC-A-AQ500-4FA-B")
    assert r.status == OK and r.params["atx_source"] == "mid tower"
    assert {"liczba wentylatorów", "max długość GPU"} <= set(r.params["unverified"])
    assert ev("case", "Obudowa MSI MAG FORGE 320R AIRFLOW").status == REVIEW            # ani ATX, ani klasa wieży


def test_case_explicit_atx_without_tower_class_is_ok():
    r = ev("case", "Obudowa Cougar MX600 ATX RGB")
    assert r.status == OK and "klasa wieży" in r.params["unverified"]


def test_case_matx_or_itx_only_rejected():
    assert ev("case", "Obudowa Cougar Mini mATX Tower").status == REJECTED
    assert ev("case", "Obudowa Hyte Mini-ITX").status == REJECTED
    assert ev("case", "Obudowa Fractal Design Pop Mini mATX").status == REJECTED


def test_case_page_noise_does_not_make_it_not_a_case():
    noise = "Miejsca na dyski: 2 x 3,5 | na dysku SSD | Standard płyty ATX | Typ obudowy Midi Tower"
    assert ev("case", "NZXT S5 RGB (2026) Obudowa komputerowa Miditower Czarny", noise).status == OK
    assert ev("case", "Obudowa dysku zewnętrznego M.2").status == REJECTED


def test_case_too_few_fans_or_short_gpu_still_rejected():
    assert ev("case", "Obudowa Endorfy ATX Midi Tower 1 wentylator").status == REJECTED
    assert ev("case", "Obudowa Endorfy ATX Midi Tower", "Maksymalna długość karty graficznej 300 mm").status == REJECTED


def test_cooler_tdp_only_from_explicit_tdp_and_brackets_rejected():
    r = ev("cooler", "Endorfy Spartan 5 120mm AM5", "Polecane: zasilacz 750 W")
    assert r.status == REVIEW and r.missing == ["TDP"]                  # losowe waty ze strony nie są TDP
    assert ev("cooler", "Thermalright AM5 Secure Frame V2", "TDP 250 W").status == REJECTED   # ramka montażowa, nie chłodzenie


# --- RAM: EXPO preferowane, nie wymagane --------------------------------------------------------------------
def test_ram_without_expo_label_is_ok_with_warning_and_ddr5_inferred():
    r = ev("ram", "Patriot 32GB (2x16GB) 6000 CL36 Viper Venom")
    assert r.status == OK and r.params["type"] == "DDR5" and r.params["type_inferred"]
    assert r.params["unverified"] == ["profil EXPO niepotwierdzony"]
    x = ev("ram", "G.SKILL 32GB (2x16GB) 6000 CL36 Aegis 5 XMP")
    assert x.status == OK and "(XMP)" in x.params["unverified"][0]
    assert "unverified" not in ev("ram", "G.SKILL 32GB (2x16GB) 6000MHz CL36 Flare X5 AMD EXPO").params


def test_ram_still_requires_32gb_in_two_16gb_modules():
    assert ev("ram", "Corsair 32GB (1x32GB) 6000 CL36").status == REJECTED
    assert ev("ram", "Kingston 32GB 6000 CL36").status == REVIEW                        # brak liczby modułów
    assert ev("ram", "Kingston 32GB (4x8GB) 6000 CL36").status == REJECTED
    assert ev("ram", "Patriot 32GB (2x16GB) 6000 CL40 Viper").status == REJECTED


def test_ram_expo_required_mode(monkeypatch):
    monkeypatch.setitem(WL.slots["ram"].spec, "expo", "required")
    assert ev("ram", "G.SKILL 32GB (2x16GB) 6000 CL36 Aegis 5 XMP").status == REJECTED
    r = ev("ram", "Patriot 32GB (2x16GB) 6000 CL36 Viper Venom")
    assert r.status == REVIEW and "EXPO" in r.missing


# --- tylko znane marki obudów i chłodzeń ---------------------------------------------------------------------------
def test_case_and_cooler_only_from_trusted_brands():
    assert ev("case", "Obudowa Endorfy Ventum 200 Midi Tower ATX").status == OK
    assert ev("case", "Obudowa be quiet! Pure Base 500DX Midi Tower ATX").status == OK
    assert ev("case", "Obudowa Krux Astro ARGB Midi Tower ATX").status == OK
    r = ev("case", "Obudowa Rampage Nobody Midi Tower ATX")
    assert r.status == REJECTED and "marka spoza listy" in r.reason
    assert ev("cooler", "Thermalright Peerless Assassin 120 SE AM5 TDP 260W").status == OK
    assert ev("cooler", "Chłodzenie CPU Endorfy Fera 5 AM5 TDP 150W").status == OK
    r = ev("cooler", "Chłodzenie CPU Rampage CoolBlade AM5 TDP 250W")
    assert r.status == REJECTED and "marka spoza listy" in r.reason


def test_brand_is_judged_by_title_not_page_noise():
    noise = "Inni oglądali: Endorfy Ventum, be quiet! Pure Base"
    assert ev("case", "Obudowa Rampage Nobody Midi Tower ATX", noise).status == REJECTED
    assert ev("psu", "Zasilacz Silentium PC Supremo 750W 80 PLUS Gold ATX 3.1 modularny", "Corsair Seasonic").status == REVIEW


def test_5060ti_8gb_and_16gb_are_separate_models_with_labels():
    from gpubot.builds import cooler_min_tdp, psu_min_watts
    ids = {m.id: m.label for m in WL.slots["gpu"].models}
    assert ids["rtx-5060-ti-8"] == "RTX 5060 Ti 8GB" and ids["rtx-5060-ti-16"] == "RTX 5060 Ti 16GB" and ids["rx-9070-xt"] == "RX 9070 XT"
    assert WL.priorities["gpu"][-1] == "rtx-5060-ti-8"                           # 8 GB na końcu priorytetów
    assert psu_min_watts(WL, "rtx-5060-ti-8") == 650
    r = ev("gpu", "ASUS Dual GeForce RTX 5060 Ti", extra="Pamięć: 8 GB GDDR7")
    assert r.status == OK and r.model_id == "rtx-5060-ti-8"


# --- obudowa: sensowna, nie "Solid", preferencja siatki ---------------------------------------------------------
def test_case_solid_front_rejected_but_air_variant_ok():
    assert ev("case", "Obudowa Endorfy Ventum 200 Solid Midi Tower ATX").status == REJECTED
    assert ev("case", "Obudowa Endorfy Ventum 200 Air Midi Tower ATX mesh").status == OK


def test_case_min_price_100_and_mesh_preferred_in_ranking():
    from gpubot.ranking import best
    from tests.helpers import mk
    assert WL.slots["case"].min_price == 100
    cheap_junk = mk("x", "case", 80, params={"mesh": False}, url="https://x/c/80")
    plain = mk("x", "case", 150, params={"mesh": False}, url="https://x/c/150")
    airflow = mk("x", "case", 190, params={"mesh": True}, url="https://x/c/190")
    far = mk("x", "case", 400, params={"mesh": True}, url="https://x/c/400")
    assert best([cheap_junk, plain, airflow], WL, "case").price_effective == 190          # <100 zł pomijamy; siatka w +30% wygrywa
    assert best([plain, far], WL, "case").price_effective == 150                           # siatka za drogo (> +30%): tańsza


def test_unrelated_items_in_category_are_rejected_not_reviewed():
    for slot, title in (("ram", "Qoltec Certyfikowany bezprzewodowy Czujnik tlenku węgla"), ("ram", "DELL X7K8W panel drive bay"),
                        ("psu", "Kabel HDMI 2m"), ("ssd", "Etui na telefon")):
        r = ev(slot, title)
        assert r.status == REJECTED, (slot, title)
    assert ev("ram", "Kingston FURY 32GB DDR5").status == REVIEW          # są cechy RAM, brak szczegółów: nadal do weryfikacji


def test_ram_cl_written_as_c36_gskill_style():
    r = ev("ram", "G.Skill Trident Z5 DDR5-6000 BK C36 DC - 32GB (2x16GB) F5-6000J3636F16GX2-TZ5K")
    assert r.params["cl"] == 36 and r.status == OK
    assert "cl" not in ev("ram", "Kingston 32GB (2x16GB) DDR4 3200 C3").params      # bez DDR5 nie zgadujemy


def test_ram_module_count_from_dc_and_space_notation():
    r = ev("ram", "G.Skill Trident Z5 DDR5-6000 BK C36 DC - 32GB F5-6000J3636F16GX2-TZ5K")
    assert r.params["modules"] == 2 and r.params["total_gb"] == 32 and r.status == OK
    r2 = ev("ram", "Kingston DDR5 Fury Beast Black 32GB 2 16GB 6000 CL36")
    assert r2.params["modules"] == 2 and r2.status == OK
    assert ev("ram", "Kingston DDR5 Fury Beast 32GB 6000 CL36").status == REVIEW        # bez informacji o modułach: weryfikacja


def test_ram_spec_with_ecc_no_is_not_server_memory():
    spec = "Rodzaj pamięci: DDR5 | Liczba pamięci w zestawie: 2 | CAS Latency: CL36 | Obsługa ECC: Nie | On-Die ECC"
    r = ev("ram", "G.Skill Trident Z5 DDR5-6000 BK C36 DC - 32GB", spec)
    assert r.status == OK and r.params["cl"] == 36
    assert ev("ram", "Kingston Server Premier 32GB (2x16GB) DDR5 6000 CL36 ECC RDIMM").status == REJECTED
