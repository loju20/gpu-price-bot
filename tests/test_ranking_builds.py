from gpubot.builds import cheapest_basket, evaluate_all, evaluate_build, psu_min_watts
from gpubot.config import ShopConfig
from gpubot.ranking import best, rank
from tests.helpers import WL, catalog, mk


def ram(price, cl, shop="x", **kw):
    return mk(shop, "ram", price, params={"type": "DDR5", "cl": cl}, url=f"https://{shop}/ram/{price}/{cl}", **kw)


def psu(price, watts, shop="x"):
    return mk(shop, "psu", price, params={"watts": watts}, url=f"https://{shop}/psu/{price}/{watts}")


# --- RAM: przy zbliżonej cenie niższe CL -------------------------------------------------
def test_ram_prefers_lower_cl_within_5_percent():
    offers = [ram(500, 36), ram(520, 30), ram(524, 32)]      # 520 = +4%, 524 = +4,8%
    r = rank(offers, WL, "ram")
    assert [(o.price_effective, o.params["cl"]) for o in r] == [(520, 30), (500, 36), (524, 32)]


def test_ram_cheapest_wins_when_lower_cl_costs_more_than_15_percent():
    offers = [ram(500, 36), ram(600, 30)]                     # +20%
    assert best(offers, WL, "ram").price_effective == 500
    assert best([ram(500, 36), ram(570, 30)], WL, "ram").params["cl"] == 30          # +14%: niższe CL zawsze lepsze


def test_ram_tie_on_cl_cheaper_wins():
    assert best([ram(510, 30), ram(500, 30, shop="y")], WL, "ram").price_effective == 500


# --- zasilacz: 750 W w zbliżonej cenie ----------------------------------------------------
def test_psu_prefers_750w_within_10_percent():
    offers = [psu(400, 650), psu(430, 750), psu(445, 850)]
    assert best(offers, WL, "psu").params["watts"] == 750     # najtańszy z >=750 W w limicie +10% (440)


def test_psu_keeps_cheapest_when_750w_too_expensive():
    offers = [psu(400, 650), psu(450, 750)]                   # +12,5%
    assert best(offers, WL, "psu").params["watts"] == 650


def test_psu_min_watts_filter_for_gpu():
    offers = [psu(400, 650), psu(470, 750)]
    assert best(offers, WL, "psu", min_watts=750).params["watts"] == 750
    assert best([psu(400, 650)], WL, "psu", min_watts=750) is None


# --- limity i dostępność ------------------------------------------------------------------
def test_slot_price_cap_and_stock_and_status():
    mb = lambda p, **k: mk("x", "mb", p, params={}, url=f"https://x/mb/{p}", **k)
    assert best([mb(950)], WL, "mb") is None                  # limit 900 zł
    assert best([mb(850)], WL, "mb").price_effective == 850
    assert best([mb(500, in_stock=False), mb(800)], WL, "mb").price_effective == 800
    assert best([mb(500, match_status="review"), mb(800)], WL, "mb").price_effective == 800


def test_model_filter():
    offers = [mk("x", "gpu", 2300, "rx-9070"), mk("x", "gpu", 2900, "rx-9070-xt")]
    assert best(offers, WL, "gpu", model_id="rx-9070-xt").price_effective == 2900


# --- zestawy ------------------------------------------------------------------------------
def test_build_total_budget_diff_and_complete():
    offers = catalog("x") + catalog("y", mult=1.1)
    res = {r.id: r for r in evaluate_all(offers, WL)}
    a = res["A"]
    assert a.complete and not a.errors
    assert a.total == 2400 + 850 + 600 + 500 + 350 + 450 + 150 + 300       # 5600 - wszystko z najtańszego sklepu
    assert a.budget_diff == WL.budget_pln - 5600 and a.within_budget is True


def test_build_picks_cheapest_per_slot_across_shops():
    offers = catalog("x") + [mk("y", "cpu", 800, "r5-9600x", url="https://y/cpu")]
    a = evaluate_all(offers, WL)[0]
    assert a.parts["cpu"].shop == "y" and a.parts["cpu"].price_effective == 800


def test_build_incomplete_when_slot_missing_and_no_budget_verdict():
    offers = [o for o in catalog("x") if o.slot != "case"]
    a = evaluate_all(offers, WL)[0]
    assert not a.complete and a.missing == ["case"] and a.budget_diff is None and a.within_budget is None
    assert a.basket is None


def test_build_over_budget_negative_diff():
    offers = [o for o in catalog("x", mult=1.4) if o.slot != "gpu"] + [mk("x", "gpu", 4200, "rx-9070")]
    a = evaluate_all(offers, WL)[0]
    assert a.total == 8680
    assert a.within_budget is False and a.budget_diff < 0


def test_build_variant_needs_other_gpu_cpu_and_psu_watts():
    offers = catalog("x")
    offers += [mk("x", "gpu", 2900, "rx-9070-xt"), mk("x", "cpu", 1500, "r7-7800x3d")]
    res = {r.id: r for r in evaluate_all(offers, WL)}
    assert res["B"].parts["gpu"].model_id == "rx-9070-xt" and res["B"].min_psu_watts == 750
    assert res["D"].parts["cpu"].model_id == "r7-7800x3d"
    assert not res["C"].complete and "gpu" in res["C"].missing      # brak RTX 5070 w ofertach


def test_xt_build_rejects_650w_psu_incompatible():
    offers = catalog("x", psu_watts=650) + [mk("x", "gpu", 2900, "rx-9070-xt")]
    b = {r.id: r for r in evaluate_all(offers, WL)}["B"]
    assert not b.complete and "psu" in b.missing               # 650 W < 750 W wymagane dla 9070 XT
    assert psu_min_watts(WL, "rx-9070-xt") == 750 and psu_min_watts(WL, "rtx-5060-ti-16") == 650   # podłoga slotu 650


def test_compat_errors_reported():
    offers = catalog("x")
    for o in offers:
        if o.slot == "mb":
            o.params["socket"] = "AM4"
        if o.slot == "ram":
            o.params["type"] = "DDR4"
    a = evaluate_all(offers, WL)[0]
    # RAM DDR4 i płyta AM4 przechodzą ranking (matcher by je odrzucił), ale zgodność je wyłapuje
    assert any("AM4" in e for e in a.errors) and any("DDR4" in e for e in a.errors)


def test_warnings_for_inferred_params_and_estimated_shipping():
    offers = catalog("x")
    for o in offers:
        if o.slot == "ssd":
            o.params["gen_inferred"] = True
        if o.slot == "cooler":
            o.shipping_estimated = True
    a = evaluate_all(offers, WL)[0]
    assert any("ssd" in w and "wywnioskowany" in w for w in a.warnings)
    assert any("cooler" in w and "dostawy" in w for w in a.warnings)


# --- koszyk w jednym sklepie ----------------------------------------------------------------
def test_basket_single_shop_ships_once_and_picks_cheapest_shop():
    x = catalog("x", shipping=15)
    y = catalog("y", mult=1.02, shipping=15)
    a = evaluate_build(WL.builds[0], x + y, WL)
    assert a.basket.shop == "x"
    assert a.basket.items_total == 5600 and a.basket.shipping == 15 and a.basket.total == 5615
    assert a.total == 5600 + 8 * 15                                  # suma per część liczy dostawę 8 razy
    assert a.basket_diff == WL.budget_pln - 5615


def test_basket_free_shipping_threshold_and_pickup():
    shops = {"x": ShopConfig("x", True, "http", 4, {}, free_shipping_from=1000)}
    x = catalog("x", shipping=15)
    assert evaluate_build(WL.builds[0], x, WL, shops).basket.shipping == 0
    assert evaluate_build(WL.builds[0], catalog("x", shipping=0), WL).basket.shipping == 0   # odbiór osobisty


def test_basket_requires_all_parts_in_one_shop():
    offers = [o for o in catalog("x") if o.slot != "case"] + [o for o in catalog("y") if o.slot == "case"]
    a = evaluate_build(WL.builds[0], offers, WL)
    assert a.complete and a.basket is None       # komplet jest rozproszony po sklepach


def test_basket_uses_psu_watts_per_shop():
    x = catalog("x", psu_watts=650) + [mk("x", "gpu", 2900, "rx-9070-xt")]
    y = catalog("y", mult=1.05) + [mk("y", "gpu", 3000, "rx-9070-xt")]
    b = evaluate_build(WL.builds[1], x + y, WL)
    assert b.basket.shop == "y"                   # sklep x ma tylko zasilacz 650 W, za słaby dla RX 9070 XT


# --- priorytety i rekomendacja: dobre GPU > CPU > reszta ------------------------------------------------------
def full_market():
    offers = catalog("x")
    offers += [mk("x", "gpu", 2900, "rx-9070-xt"), mk("x", "gpu", 5200, "rtx-5070-ti"),
               mk("x", "cpu", 1300, "r7-7800x3d"), mk("x", "cpu", 1700, "r7-9800x3d")]
    return offers


def test_builds_sorted_gpu_first_then_cpu():
    from gpubot.builds import sort_builds
    res = evaluate_all(full_market(), WL)
    order = [r.id for r in sort_builds(res, WL)]
    assert order[:2] == ["F", "E"]                  # RTX 5070 Ti ma pierwszeństwo, w obrębie GPU lepszy CPU (9800X3D)
    assert order.index("B") < order.index("A") < order.index("C")      # 9070 XT > 9070 > 5070


def test_recommend_picks_strongest_gpu_that_fits_budget(monkeypatch):
    from gpubot.builds import recommend
    offers = full_market()
    monkeypatch.setattr(WL, "budget_pln", 9000)
    res = evaluate_all(offers, WL)
    rec = recommend(res, WL)
    assert rec["in_budget"] in ("E", "F")           # 5070 Ti mieści się w 9000 zł
    monkeypatch.setattr(WL, "budget_pln", 6500)
    rec2 = recommend(evaluate_all(offers, WL), WL)
    assert rec2["in_budget"] == "B"                 # 5070 Ti poza budżetem -> najlepsze GPU, które się mieści (9070 XT + 9600X)


def test_recommend_when_nothing_fits_reports_closest_and_overshoot(monkeypatch):
    from gpubot.builds import recommend
    monkeypatch.setattr(WL, "budget_pln", 1000)
    rec = recommend(evaluate_all(full_market(), WL), WL)
    assert rec["in_budget"] is None and rec["closest"] == "A" and rec["closest_over_by"] > 0


def test_recommend_ignores_incomplete_and_incompatible():
    from gpubot.builds import recommend
    rec = recommend(evaluate_all([o for o in catalog("x") if o.slot != "case"], WL), WL)
    assert rec["in_target"] is None and rec["in_budget"] is None and rec["closest"] is None and rec["pick"] is None


def test_min_price_floor_skips_suspiciously_cheap_offers(monkeypatch):
    monkeypatch.setattr(WL.slots["case"], "min_price", 200)
    cheap = mk("x", "case", 80, params={}, url="https://x/c/cheap")
    ok = mk("x", "case", 260, params={}, url="https://x/c/ok")
    assert best([cheap, ok], WL, "case").price_effective == 260
    assert best([cheap], WL, "case") is None


# --- chłodzenie dobrane do procesora w wariancie -------------------------------------------------------------------
def test_cooler_min_tdp_depends_on_cpu():
    from gpubot.builds import cooler_min_tdp
    assert cooler_min_tdp(WL, "r5-9600x") == 150            # 65 W x 1,3 = 85 W, więc obowiązuje próg slotu 150 W
    assert cooler_min_tdp(WL, "r7-7800x3d") == 156          # 120 W x 1,3
    assert cooler_min_tdp(WL, "r7-9800x3d") == 156


def test_weak_cooler_rejected_for_x3d_but_fine_for_9600x():
    def cooler(price, tdp):
        return mk("x", "cooler", price, params={"am5": True, "tdp_w": tdp}, url=f"https://x/cool/{price}")
    base = [o for o in catalog("x") if o.slot != "cooler"] + [mk("x", "cpu", 1300, "r7-7800x3d")]
    offers = base + [cooler(120, 150), cooler(260, 220)]
    res = {r.id: r for r in evaluate_all(offers + [mk("x", "gpu", 2900, "rx-9070-xt")], WL)}
    assert res["A"].parts["cooler"].price_effective == 120       # 9600X: wystarcza 150 W (próg slotu)
    assert res["D"].parts["cooler"].price_effective == 260       # 7800X3D: wymaga >= 156 W, tańszy 150 W odpada
    assert res["D"].min_cooler_tdp == 156 and not res["D"].errors


def test_cooler_without_known_tdp_never_enters_ranking():
    c = mk("x", "cooler", 99, params={"am5": True}, url="https://x/cool/unknown")
    assert best([c], WL, "cooler", min_tdp=150) is None


# --- cel 8000 zł, limit 8500 zł ----------------------------------------------------------------------------------------
def budget_market():
    """Rynek: 9070 + 9600X = 5600 zł (A), 9070 XT + 9600X = 8200 zł (B: ponad cel, w limicie), 9060 XT + 9600X = 5800 zł (J)."""
    return catalog("x") + [mk("x", "gpu", 5000, "rx-9070-xt"), mk("x", "gpu", 2600, "rx-9060-xt-16")]


def test_recommend_prefers_target_over_stronger_gpu_above_target():
    from gpubot.builds import recommend, target_of
    assert target_of(WL) == 8000 and WL.budget_pln == 8500
    res = {r.id: r for r in evaluate_all(budget_market(), WL)}
    assert res["A"].total == 5600 and res["B"].total == 8200 and res["J"].total == 5800
    rec = recommend(list(res.values()), WL)
    assert rec["in_target"] == "A"                  # w celu 8000: najlepsze GPU to RX 9070 (9060 XT słabsze)
    assert rec["in_budget"] == "B"                  # w limicie 8500: mocniejsze RX 9070 XT
    assert rec["pick"] == "A" and rec["target"] == 8000


def test_limit_used_when_nothing_fits_target(monkeypatch):
    from gpubot.builds import recommend
    monkeypatch.setattr(WL, "budget_target_pln", 5000)
    rec = recommend(evaluate_all(budget_market(), WL), WL)
    assert rec["in_target"] is None and rec["in_budget"] == "B" and rec["pick"] == "B"


def test_closest_when_nothing_fits_limit(monkeypatch):
    from gpubot.builds import recommend
    monkeypatch.setattr(WL, "budget_pln", 5000)
    monkeypatch.setattr(WL, "budget_target_pln", 4500)
    rec = recommend(evaluate_all(budget_market(), WL), WL)
    assert rec["in_budget"] is None and rec["pick"] == "A" and rec["closest_over_by"] == 600


def test_target_cannot_exceed_limit():
    import yaml
    from gpubot.config import ConfigError, parse_watchlist
    from tests.test_config import raw_watch
    d = raw_watch()
    d["budget_target_pln"] = 9000
    try:
        parse_watchlist(d)
    except ConfigError as e:
        assert "budget_target_pln" in str(e)
    else:
        raise AssertionError("brak błędu walidacji")
