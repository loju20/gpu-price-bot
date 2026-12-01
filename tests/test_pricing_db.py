from datetime import datetime, timedelta

import pytest

from gpubot import db
from gpubot.pricing import best_price, finalize, is_suspicious_promo
from tests.helpers import mk

NOW = datetime(2026, 12, 1, 12, 0, 0)


# --- pricing ---------------------------------------------------------------------------
def test_price_effective_adds_cheapest_shipping_and_pickup_zero():
    assert mk("s", "ram", 500, shipping=0.0).price_effective == 500          # odbiór osobisty 0 zł
    assert mk("s", "ram", 500, shipping=14.99).price_effective == 514.99


def test_unknown_shipping_flagged_not_hidden():
    o = mk("s", "ram", 500, shipping=None)
    assert o.shipping_estimated and o.price_effective == 500


def test_shop_code_lowers_price_pepper_code_does_not():
    shop = mk("s", "ram", 500, price_with_code=470, code="ABC", code_source="shop")
    assert shop.price_best == 470 and shop.price_effective == 470
    pep = mk("s", "ram", 500, price_with_code=450, code="XYZ", code_source="pepper_unverified")
    assert pep.price_best == 500 and pep.price_effective == 500


def test_expired_code_ignored():
    o = mk("s", "ram", 500, price_with_code=470, code="ABC", code_source="shop", code_valid_until="2026-11-30")
    assert o.price_best == 500
    ok = mk("s", "ram", 500, price_with_code=470, code="ABC", code_source="shop", code_valid_until="2026-12-01")
    assert ok.price_best == 470


def test_code_higher_than_list_is_ignored():
    o = mk("s", "ram", 500, price_with_code=520, code="ABC", code_source="shop")
    assert best_price(o, "2026-12-01") == 500


def test_suspicious_promo_rule():
    assert is_suspicious_promo(price_before=1200, lowest_30d=1000, pct=10)       # 20% ponad Omnibus
    assert not is_suspicious_promo(price_before=1100, lowest_30d=1000, pct=10)   # dokładnie 10%
    assert not is_suspicious_promo(price_before=None, lowest_30d=1000)
    assert not is_suspicious_promo(price_before=1200, lowest_30d=None)
    o = mk("s", "ram", 900, price_before=1300, lowest_30d=950)
    assert o.suspicious_promo


# --- db --------------------------------------------------------------------------------
def test_save_only_topk_ok_and_all_review_never_rejected():
    conn = db.connect(":memory:")
    offers = [mk("x", "ram", 500 + i, url=f"https://x/{i}") for i in range(8)]
    offers.append(mk("x", "ram", 400, url="https://x/review", match_status="review"))
    offers.append(mk("x", "ram", 100, url="https://x/rej", match_status="rejected"))
    n = db.save_offers(conn, offers, k=5)
    assert n == 6
    rows = conn.execute("SELECT url, match_status, price_effective FROM offers ORDER BY price_effective").fetchall()
    assert [r["price_effective"] for r in rows if r["match_status"] == "ok"] == [500, 501, 502, 503, 504]
    assert "https://x/rej" not in {r["url"] for r in rows}


def test_topk_per_shop_and_model():
    conn = db.connect(":memory:")
    offers = [mk("x", "gpu", 2400 + i, "rx-9070", url=f"https://x/a{i}") for i in range(3)]
    offers += [mk("x", "gpu", 3000 + i, "rx-9070-xt", url=f"https://x/b{i}") for i in range(3)]
    assert db.save_offers(conn, offers, k=1) == 2


def test_current_offers_latest_row_and_age():
    conn = db.connect(":memory:")
    old = mk("x", "ram", 600, url="https://x/1", ts="2026-12-01T02:00:00Z")
    new = mk("x", "ram", 550, url="https://x/1", ts="2026-12-01T10:00:00Z")
    stale = mk("y", "ram", 400, url="https://y/1", ts="2026-11-29T10:00:00Z")
    db.save_offers(conn, [old, new, stale])
    cur = db.current_offers(conn, NOW)
    assert [(o.shop, o.price_effective) for o in cur] == [("x", 550)]


def test_historic_min_ignores_suspicious_and_out_of_stock():
    conn = db.connect(":memory:")
    db.save_offers(conn, [
        mk("x", "gpu", 2500, "rx-9070", url="https://x/1", ts="2026-11-20T10:00:00Z"),
        mk("x", "gpu", 1800, "rx-9070", url="https://x/2", ts="2026-11-21T10:00:00Z", price_before=3000, lowest_30d=2400),
        mk("x", "gpu", 1700, "rx-9070", url="https://x/3", ts="2026-11-22T10:00:00Z", in_stock=False),
        mk("x", "gpu", 2300, "rx-9070", url="https://x/4", ts="2026-11-25T10:00:00Z"),
    ])
    assert db.historic_min(conn, "rx-9070") == 2300
    assert db.historic_min(conn, "rx-9070", before_ts="2026-11-25T00:00:00Z") == 2500
    assert db.historic_min(conn, "rx-9070-xt") is None


def test_median_of_daily_minimums_7_days():
    conn = db.connect(":memory:")
    prices = {"2026-11-24": 2600, "2026-11-26": 2500, "2026-11-28": 2400, "2026-11-30": 2300, "2026-12-01": 2200}
    offers = []
    for d, p in prices.items():
        offers.append(mk("x", "gpu", p + 100, "rx-9070", url=f"https://x/{d}a", ts=f"{d}T06:00:00Z"))
        offers.append(mk("y", "gpu", p, "rx-9070", url=f"https://y/{d}", ts=f"{d}T10:00:00Z"))
    db.save_offers(conn, offers)
    # okno 7 dni od 2026-11-24 12:00: dzień 11-24 ma wiersze 06:00 (poza oknem) i 10:00 (poza oknem) -> wypada
    assert sorted(db.daily_mins(conn, "rx-9070", NOW)) == [2200, 2300, 2400, 2500]
    assert db.median_7d(conn, "rx-9070", NOW) == 2350
    assert db.median_7d(conn, "nic", NOW) is None


def test_alert_dedup_24h():
    conn = db.connect(":memory:")
    db.record_alert(conn, "2026-12-01T05:00:00Z", "gpu", "rx-9070", "x", "https://x/1", 2300, "min")
    assert db.alert_sent_recently(conn, "https://x/1", 2300, NOW)
    assert not db.alert_sent_recently(conn, "https://x/1", 2250, NOW)           # inna cena = nowy alert
    assert not db.alert_sent_recently(conn, "https://x/1", 2300, NOW + timedelta(hours=30))


def test_roundtrip_params_and_flags():
    conn = db.connect(":memory:")
    o = mk("x", "ram", 500, params={"cl": 30}, price_with_code=480, code="K", code_source="shop")
    db.save_offers(conn, [o])
    back = db.current_offers(conn, NOW)[0]
    assert back.params == {"cl": 30} and back.price_best == 480 and back.code_source == "shop"


def test_prune_removes_old_rows_only():
    conn = db.connect(":memory:")
    db.save_offers(conn, [mk("x", "ram", 500, url="https://x/old", ts="2026-05-01T00:00:00Z"), mk("x", "ram", 500, url="https://x/new", ts="2026-11-30T00:00:00Z")])
    db.record_run(conn, "2026-05-01T00:00:00Z", "x", "ram", "ok")
    assert db.prune(conn, NOW, days=180) == 2
    assert [r["url"] for r in conn.execute("SELECT url FROM offers")] == ["https://x/new"]
