from datetime import date

import pytest

from gpubot import manual
from tests.helpers import WL

TODAY = date(2026, 12, 3)


def write(tmp_path, body):
    p = tmp_path / "m.yml"
    p.write_text(body, encoding="utf-8")
    return p


GOOD = """
max_age_days: 7
offers:
  - shop: "RTV Euro AGD (ręcznie)"
    slot: ram
    title: "Pamięć RAM Patriot Viper Venom DDR5 32GB (2 x 16GB) 6000 CL36 Szary"
    url: "https://www.euro.com.pl/x"
    price: 2169
    lowest_30d: 2269
    checked: "2026-12-01"
"""


def test_manual_offer_goes_through_matcher_and_pricing(tmp_path):
    out = manual.load_offers(WL, write(tmp_path, GOOD), "ts", TODAY, log=lambda s: None)
    assert len(out) == 1
    o = out[0]
    assert o.source == "manual" and o.slot == "ram" and o.match_status == "ok" and o.params["cl"] == 36
    assert o.price_effective == 2169 and o.lowest_30d == 2269 and o.params["manual_checked"] == "2026-12-01"
    assert o.shipping_estimated                          # dostawa nieznana, oznaczona jako szacowana


def test_stale_manual_offer_is_skipped(tmp_path):
    logs = []
    assert manual.load_offers(WL, write(tmp_path, GOOD), "ts", date(2026, 12, 20), log=logs.append) == []
    assert "pominięta" in logs[0]


def test_manual_offer_rejected_by_matcher_is_dropped(tmp_path):
    body = GOOD.replace("(2 x 16GB)", "(1 x 32GB)")
    logs = []
    assert manual.load_offers(WL, write(tmp_path, body), "ts", TODAY, log=logs.append) == []
    assert "odrzucona" in logs[0]


def test_manual_validation_errors_in_polish(tmp_path):
    body = """
offers:
  - {shop: X, slot: monitor, title: T, url: "http://x", price: -5, checked: "wczoraj"}
  - {shop: Y, slot: ram, title: T, url: "https://y", price: 100, checked: "2026-12-01", shipping: -1}
"""
    with pytest.raises(manual.ManualError) as e:
        manual.load_offers(WL, write(tmp_path, body), "ts", TODAY, log=lambda s: None)
    msg = str(e.value)
    assert "offers[0].checked" in msg and "offers[1].shipping" in msg


def test_missing_file_is_empty_and_repo_file_valid():
    assert manual.load_offers(WL, "nie-ma.yml") == []
    from tests.helpers import ROOT
    out = manual.load_offers(WL, ROOT / "manual_offers.yml", "ts", date(2026, 12, 2), log=lambda s: None)
    assert out == []                                  # bazowy plik jest pusty: bot sam szuka ofert, ręczne wpisy to wyjątki


def test_manual_offer_competes_in_ranking_and_cl_rule(tmp_path):
    from gpubot.ranking import best
    from tests.helpers import mk
    man = manual.load_offers(WL, write(tmp_path, GOOD), "ts", TODAY, log=lambda s: None)
    shop = mk("x-kom", "ram", 2599, params={"type": "DDR5", "cl": 30}, url="https://x/ram/30")
    assert best(man + [shop], WL, "ram").params["cl"] == 36                  # CL30 kosztuje +19,8% (> 15%): wygrywa tańsza oferta ręczna
    near = mk("x-kom", "ram", 2400, params={"type": "DDR5", "cl": 30}, url="https://x/ram/30b")
    assert best(man + [near], WL, "ram").params["cl"] == 30                   # CL30 za +10,6%: niższe CL zawsze lepsze
