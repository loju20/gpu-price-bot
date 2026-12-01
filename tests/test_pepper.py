from datetime import date

from gpubot import db, pepper
from gpubot.pepper import Coupon, attach, parse_feed
from tests.helpers import WL, mk

TODAY = date(2026, 12, 1)


def feed(*items):
    body = "".join(
        f'<item><pepper:merchant name="{m}"/><title><![CDATA[{t}]]></title><description><![CDATA[{d}]]></description>'
        f"<link>https://www.pepper.pl/promocje/{i}</link><pubDate>Tue, 01 Dec 2026 01:07:03 +0100</pubDate></item>"
        for i, (m, t, d) in enumerate(items))
    return ('<?xml version="1.0"?><rss xmlns:pepper="http://www.pepper.com/rss" version="2.0"><channel>' + body + "</channel></rss>")


def test_extracts_code_shop_model_percent_mwz_and_expiry():
    xml = feed(("x-kom", "Karta graficzna ASUS Radeon RX 9070 XT 16GB, kod PEPPER5 -5%",
                "<p>Z kodem <b>PEPPER5</b> dodatkowe -5% na RX 9070 XT, MWZ 1000 zł, kod ważny do 15.12.2026</p>"))
    c = parse_feed(xml, WL, TODAY)[0]
    assert (c.shop, c.slot, c.model_id, c.code) == ("x-kom", "gpu", "rx-9070-xt", "PEPPER5")
    assert c.percent == 5 and c.min_order == 1000 and c.valid_until == "2026-12-15" and c.verified is False


def test_rx9070_coupon_is_not_matched_to_xt_model():
    xml = feed(("Morele", "Radeon RX 9070 XT 16GB kod XT123 -3%", "kod XT123"))
    assert parse_feed(xml, WL, TODAY)[0].model_id == "rx-9070-xt"
    xml = feed(("Morele", "Radeon RX 9070 16GB kod BASE12 -3%", "kod BASE12"))
    assert parse_feed(xml, WL, TODAY)[0].model_id == "rx-9070"


def test_slot_keywords_and_shopwide_coupon():
    xml = feed(("Morele", "Zasilacze Corsair kod PSU10 -10%", "kod PSU10"), ("Neonet", "Neonet -8% na wszystko, kod NEO8", "kod NEO8"))
    a, b = parse_feed(xml, WL, TODAY)
    assert a.slot == "psu" and b.slot is None and b.shop == "Neonet"


def test_ignores_expired_unknown_shop_and_non_codes():
    xml = feed(("x-kom", "Pamięć RAM DDR5 kod RAM5", "kod RAM5 do 01.11.2026"),            # wygasły
               ("Empik", "Książki kod BOOK5", "kod BOOK5"),                                  # nie nasz sklep
               ("x-kom", "100 zł rabatu MWZ 500 zł", "kod MWZ"),                             # MWZ to skrót, nie kod
               ("x-kom", "Promocja na dyski SSD", "bez kodu"))
    assert parse_feed(xml, WL, TODAY) == []


def test_malformed_feed_is_empty():
    assert parse_feed("<rss><nie xml", WL, TODAY) == []


def test_unverified_code_never_lowers_price_effective():
    o = mk("x-kom", "gpu", 3000, "rx-9070-xt")
    c = Coupon("x-kom", "gpu", "rx-9070-xt", "PEPPER5", "t", "https://www.pepper.pl/promocje/1", percent=5)
    assert attach([o], [c]) == 1
    assert o.code == "PEPPER5" and o.code_source == "pepper_unverified" and o.price_with_code == 2850.0
    from gpubot.pricing import finalize
    finalize(o, today="2026-12-01")
    assert o.price_effective == 3000                      # niezweryfikowany kod NIE obniża ceny


def test_attach_respects_shop_model_min_order_and_shop_code_priority():
    c = Coupon("x-kom", "gpu", "rx-9070-xt", "A1B2", "t", "u", percent=5, min_order=5000)
    low = mk("x-kom", "gpu", 3000, "rx-9070-xt")
    other_shop = mk("Morele", "gpu", 3000, "rx-9070-xt")
    other_model = mk("x-kom", "gpu", 3000, "rx-9070")
    assert attach([low, other_shop, other_model], [c]) == 0           # za mała wartość, inny sklep, inny model
    verified = mk("x-kom", "gpu", 3000, "rx-9070-xt", price_with_code=2900, code="SHOP", code_source="shop")
    c2 = Coupon("x-kom", "gpu", "rx-9070-xt", "PEP", "t", "u", percent=10)
    assert attach([verified], [c2]) == 0 and verified.code == "SHOP"


def test_shopwide_coupon_attaches_to_any_slot():
    c = Coupon("Neonet", None, None, "NEO8", "t", "u", amount=50)
    o = mk("Neonet", "ssd", 400)
    assert attach([o], [c]) == 1 and o.price_with_code == 350


def test_coupons_saved_unverified():
    conn = db.connect(":memory:")
    c = Coupon("x-kom", "gpu", "rx-9070", "ABCD", "t", "u", percent=5)
    assert db.save_coupons(conn, "2026-12-01T06:00:00Z", [c]) == 1
    assert conn.execute("SELECT verified FROM coupons").fetchone()[0] == 0


def test_real_feed_fixture_parses_without_error():
    from pathlib import Path
    xml = (Path(__file__).parent / "fixtures" / "pepper_nowe.xml").read_text(encoding="utf-8")
    assert isinstance(pepper.parse_feed(xml, WL, TODAY), list)
