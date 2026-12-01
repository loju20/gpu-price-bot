import copy
from pathlib import Path

import pytest
import yaml

from gpubot.config import ConfigError, coverage, load_shops, load_watchlist, parse_shops, parse_watchlist

ROOT = Path(__file__).resolve().parent.parent


def raw_watch():
    return yaml.safe_load((ROOT / "watchlist.yml").read_text(encoding="utf-8"))


def raw_shops():
    return yaml.safe_load((ROOT / "shops.yml").read_text(encoding="utf-8"))


def errors_of(fn, data):
    with pytest.raises(ConfigError) as e:
        fn(data)
    return "\n".join(e.value.errors)


def test_real_configs_load():
    wl = load_watchlist(ROOT / "watchlist.yml")
    assert wl.budget_pln == 8500
    assert [b.id for b in wl.builds] == list("ABCDEFGHIJK")
    assert wl.slots["mb"].max_price == 900
    assert wl.psu_by_gpu["rx-9070-xt"] == 750
    sh = load_shops(ROOT / "shops.yml")
    assert len(sh.enabled()) == 8
    assert not sh.shops["Media Expert"].enabled and sh.shops["Media Expert"].reason


def test_coverage_matches_probe():
    cov = coverage(load_shops(ROOT / "shops.yml"))
    assert "Media Markt" not in cov["cpu"] and "Media Markt" in cov["ram"]
    assert len(cov["gpu"]) == 8


def test_unknown_build_gpu_and_missing_psu_entry():
    d = raw_watch()
    d["builds"].append({"id": "E", "gpu": "rx-9999", "cpu": "r5-9600x"})
    assert "nieznany model GPU 'rx-9999'" in errors_of(parse_watchlist, d)
    d = raw_watch()
    del d["psu_by_gpu"]["rx-9070"]
    assert "nie ma wpisu w psu_by_gpu" in errors_of(parse_watchlist, d)


def test_negative_price_and_budget_rejected():
    d = raw_watch()
    d["slots"]["mb"]["max_price"] = -5
    d["budget_pln"] = 0
    msg = errors_of(parse_watchlist, d)
    assert "slots.mb.max_price" in msg and "budget_pln" in msg


def test_ram_cl_range_and_unknown_spec_key():
    d = raw_watch()
    d["slots"]["ram"]["spec"]["cl_min"] = 40
    d["slots"]["ram"]["spec"]["foo"] = 1
    msg = errors_of(parse_watchlist, d)
    assert "cl_min (40) większe niż cl_max" in msg and "spec.foo" in msg


def test_wrong_mode_and_unknown_slot_and_chipset():
    d = raw_watch()
    d["slots"]["gpu"]["mode"] = "spec"
    d["slots"]["monitor"] = {"mode": "spec", "spec": {"a": 1}}
    d["slots"]["mb"]["spec"]["chipsets"] = ["B999"]
    msg = errors_of(parse_watchlist, d)
    assert "wymagany tryb 'model'" in msg and "nieznany slot" in msg and "B999" in msg


def test_duplicate_model_id_and_build():
    d = raw_watch()
    d["slots"]["gpu"]["models"].append(copy.deepcopy(d["slots"]["gpu"]["models"][0]))
    d["builds"].append(copy.deepcopy(d["builds"][0]))
    msg = errors_of(parse_watchlist, d)
    assert "zdublowane id" in msg and "zdublowany wariant" in msg


def test_shops_ua_must_be_honest_and_delay_minimum():
    d = raw_shops()
    d["user_agent"] = "Mozilla/5.0 (Windows NT 10.0) Chrome/131 gpu-price-bot"
    d["shops"]["x-kom"]["delay_s"] = 1
    msg = errors_of(parse_shops, d)
    assert "nie może udawać zwykłej przeglądarki" in msg and "minimum 3 s" in msg


def test_shops_disabled_needs_reason_and_enabled_needs_categories_and_same_host():
    d = raw_shops()
    d["shops"]["Media Expert"].pop("reason")
    d["shops"]["Neonet"]["categories"] = {}
    d["shops"]["Morele"]["categories"]["cpu"] = "https://www.evil.example/procesory"
    d["shops"]["Sferis"]["categories"]["gpu"] = "http://www.sferis.pl/karty"
    d["shops"]["Proshop"]["categories"]["laptop"] = "https://www.proshop.pl/x"
    msg = errors_of(parse_shops, d)
    assert "wymaga pola reason" in msg
    assert "bez żadnej kategorii" in msg
    assert "inny host" in msg
    assert "pełnym URL https" in msg
    assert "categories.laptop: nieznany slot" in msg


def test_missing_file_message():
    with pytest.raises(ConfigError) as e:
        load_watchlist(ROOT / "nie-ma.yml")
    assert "Brak pliku" in e.value.errors[0]


def test_psu_preference_config_validated():
    wl = load_watchlist(ROOT / "watchlist.yml")
    spec = wl.slots["psu"].spec
    assert spec["prefer_watts"] == 750 and spec["prefer_within_pct"] == 10 and "Corsair" in spec["trusted_brands"]
    d = raw_watch()
    d["slots"]["psu"]["spec"]["prefer_within_pct"] = 150
    d["slots"]["psu"]["spec"]["trusted_brands"] = "Corsair"
    msg = errors_of(parse_watchlist, d)
    assert "prefer_within_pct" in msg and "trusted_brands" in msg


def test_priorities_validated():
    d = raw_watch()
    d["priorities"]["gpu"] = ["rtx-5070-ti", "rx-9999"]
    d["priorities"]["cpu"] = ["r5-9600x", "r5-9600x"]
    d["priorities"]["ram"] = ["x"]
    msg = errors_of(parse_watchlist, d)
    assert "priorities.gpu" in msg and "priorities.cpu" in msg and "priorities: dozwolone tylko" in msg
    wl = load_watchlist(ROOT / "watchlist.yml")
    assert wl.priorities["gpu"][0] == "rtx-5070-ti" and wl.priorities["cpu"][0] == "r7-9800x3d"


def test_cpu_tdp_and_brand_mode_validated():
    d = raw_watch()
    del d["cpu_tdp_w"]["r5-9600x"]
    d["slots"]["case"]["spec"]["brand_mode"] = "nope"
    d["slots"]["cooler"]["spec"]["trusted_brands"] = "Endorfy"
    d["cooler_tdp_margin"] = 9
    msg = errors_of(parse_watchlist, d)
    assert "nie ma wpisu w cpu_tdp_w" in msg and "brand_mode" in msg and "trusted_brands" in msg and "cooler_tdp_margin" in msg
    wl = load_watchlist(ROOT / "watchlist.yml")
    assert wl.slots["case"].spec["brand_mode"] == "reject" and "Endorfy" in wl.slots["cooler"].spec["trusted_brands"]


def test_slot_pages_validated():
    from gpubot.config import ConfigError, parse_shops
    d = yaml.safe_load((ROOT / "shops.yml").read_text(encoding="utf-8"))
    sh = parse_shops(d)
    assert sh.shops["Morele"].slot_pages == {"ram": 6}
    d["shops"]["Morele"]["slot_pages"] = {"monitor": 3, "ram": 99}
    with pytest.raises(ConfigError) as e:
        parse_shops(d)
    assert "slot_pages" in str(e.value)
