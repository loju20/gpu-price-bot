from pathlib import Path

import pytest

from gpubot import runner
from gpubot.config import ShopConfig
from gpubot.scrapers.fetch import Blocked, Fetcher, FetchError, RobotsDisallowed
from gpubot.scrapers.parse import Item, money_values, parse_cards, parse_itemlist, to_float
from gpubot.scrapers.product import parse_product_page
from gpubot.scrapers.profiles import PROFILES, page_url, parse_listing
from tests.helpers import WL, mk

FX = Path(__file__).parent / "fixtures"
BASES = {"x-kom": "https://www.x-kom.pl/", "al.to": "https://www.al.to/", "Neonet": "https://www.neonet.pl/",
         "Komputronik": "https://www.komputronik.pl/", "Proshop": "https://www.proshop.pl/",
         "Morele": "https://www.morele.net/", "Sferis": "https://www.sferis.pl/", "Media Markt": "https://mediamarkt.pl/"}
FILES = {"x-kom": "x_kom_ram.html", "al.to": "al_to_ram.html", "Neonet": "neonet_ram.html", "Komputronik": "komputronik_ram.html",
         "Proshop": "proshop_ram.html", "Morele": "morele_ram.html", "Sferis": "sferis_ram.html", "Media Markt": "media_markt_ram.html"}


def listing(shop):
    return parse_listing(PROFILES[shop], (FX / FILES[shop]).read_text(encoding="utf-8"), BASES[shop])


# --- parsery -------------------------------------------------------------------------------
@pytest.mark.parametrize("shop", list(FILES))
def test_every_shop_fixture_parses_titles_urls_prices(shop):
    items = listing(shop)
    assert len(items) >= 1
    for it in items:
        assert it.title and it.url.startswith("https://") and it.price > 100
        assert "?" not in it.url or shop in ("Morele", "Sferis", "Media Markt")


def test_xkom_card_price_marker_and_installments_ignored():
    first, second = listing("x-kom")[:2]
    assert first.price == 1421.2 and "Corsair" in first.title and first.shipping is None
    assert second.price == 2599.0 and second.shipping == 0.0          # "Darmowa dostawa" na karcie
    assert "2 599" in second.spec_text and "CL 30" in second.spec_text       # rata "x 10 rat" nie jest ceną


def test_proshop_normal_price_and_net_price_in_parentheses():
    html = ("<ul><li><a href='/RAM/Test-DDR5/123'><h2>Test DDR5 32GB</h2></a>Normalna cena|677,00 zł 529,00 zł (430,08 zł) Kup</li></ul>")
    it = parse_cards(html, "https://www.proshop.pl/", r"^/[^/]+/[^/]+/\d+$", "proshop")[0]
    assert it.price == 529.0 and it.price_before == 677.0      # (430,08 zł) to netto - pomijane
    assert listing("Proshop")[0].price == 1997.0


def test_komputronik_price_with_nbsp_thousands():
    assert listing("Komputronik")[0].price == 1469.0


def test_itemlist_sferis_has_stock_and_spec_properties():
    it = listing("Sferis")[0]
    assert it.in_stock is True and "DDR5" in it.spec_text and it.source == "jsonld"


def test_morele_itemlist_prices_float():
    assert listing("Morele")[0].price == 2993.9


def test_money_helpers():
    assert to_float("2 599,00") == 2599.0 and to_float("2993.90") == 2993.9 and to_float(None) is None
    vals = money_values("Cena: 2 599,00 zł|259,90 zł x 10 rat 0%|od 99 zł/mies.|129 zł")
    assert [v for v, *_ in vals] == [2599.0, 129.0]


def test_page_url_patterns():
    assert page_url(PROFILES["x-kom"], "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html", 2).endswith("?page=2")
    assert page_url(PROFILES["Proshop"], "https://www.proshop.pl/RAM", 3) == "https://www.proshop.pl/RAM?pn=3"
    assert page_url(PROFILES["Komputronik"], "https://x/category/437/pamiec-ram.html", 2).endswith("?p=2")
    assert page_url(PROFILES["Morele"], "https://www.morele.net/kategoria/pamieci-ram-38/", 2) == \
        "https://www.morele.net/kategoria/pamieci-ram-38/,,,,,,,,0,,,,/2/"
    assert page_url(PROFILES["Sferis"], "https://www.sferis.pl/pamieci-ram-2893", 2) == "https://www.sferis.pl/pamieci-ram-2893?p=2"
    assert page_url(PROFILES["Media Markt"], "https://mediamarkt.pl/e/x", 3) == "https://mediamarkt.pl/e/x?page=3"
    assert page_url(PROFILES["Sferis"], "https://www.sferis.pl/pamieci-ram-2893", 1).endswith("2893")


# --- strona produktu ------------------------------------------------------------------------
PRODUCT_HTML = """<html><head><script type="application/ld+json">{"@type":"Product","name":"X","offers":{"@type":"Offer","price":"499.00",
"availability":"https://schema.org/InStock","shippingDetails":[{"shippingRate":{"value":"0"}},{"shippingRate":{"value":"14.99"}}]}}</script></head>
<body><p>Najniższa cena z 30 dni przed obniżką: 519,00 zł</p><p>Cena z kodem LATO25 469,00 zł, ważny do 15.12.2026, od 400 zł</p>
<p>Kod producenta: ABC123 399,00 zł</p></body></html>"""


def test_product_page_omnibus_shipping_stock_and_code():
    info = parse_product_page(PRODUCT_HTML)
    assert info.in_stock is True and info.shipping == 0.0
    assert info.lowest_30d == 519.0
    assert info.code == "LATO25" and info.price_with_code == 469.0 and info.code_valid_until == "2026-12-15"


def test_product_page_without_data_is_empty_not_error():
    info = parse_product_page("<html><body>nic</body></html>")
    assert info.in_stock is None and info.code is None and info.lowest_30d is None


def test_manufacturer_code_is_not_a_discount_code():
    assert parse_product_page("<body>Kod producenta: ABC123 399,00 zł</body>").code is None


# --- fetcher (bez sieci) --------------------------------------------------------------------------
class Resp:
    def __init__(self, status=200, text="ok"):
        self.status_code, self.content = status, text.encode()
        self.text = text


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(url)
        r = self.routes.get(url)
        if isinstance(r, list):
            return r.pop(0) if len(r) > 1 else r[0]
        return r or Resp(404, "")


def mkfetch(routes, **kw):
    clock = {"t": 0.0}
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        clock["t"] += s

    f = Fetcher("gpu-price-bot/test", session=FakeSession(routes), sleep=sleep, clock=lambda: clock["t"], **kw)
    return f, sleeps


ROBOTS = Resp(200, "User-agent: *\nDisallow: /zabronione")


def test_fetcher_respects_robots():
    f, _ = mkfetch({"https://s.pl/robots.txt": ROBOTS, "https://s.pl/ok": Resp(200, "<html>dane</html>")})
    assert f.get("https://s.pl/ok") == "<html>dane</html>"
    with pytest.raises(RobotsDisallowed):
        f.get("https://s.pl/zabronione")
    assert "https://s.pl/zabronione" not in f.session.calls


def test_fetcher_enforces_delay_between_requests_per_host():
    f, sleeps = mkfetch({"https://s.pl/robots.txt": ROBOTS, "https://s.pl/a": Resp(), "https://s.pl/b": Resp()}, default_delay=5)
    f.get("https://s.pl/a")
    f.get("https://s.pl/b")
    assert any(abs(s - 5) < 0.01 for s in sleeps)


def test_fetcher_429_backoff_then_success_and_double_429_blocked():
    f, sleeps = mkfetch({"https://s.pl/robots.txt": ROBOTS, "https://s.pl/a": [Resp(429, ""), Resp(200, "dane")]}, backoff_429=60)
    assert f.get("https://s.pl/a") == "dane" and 60 in sleeps
    f2, _ = mkfetch({"https://s.pl/robots.txt": ROBOTS, "https://s.pl/a": Resp(429, "")})
    with pytest.raises(Blocked):
        f2.get("https://s.pl/a")


@pytest.mark.parametrize("resp", [Resp(403, "nope"), Resp(200, "<title>Just a moment...</title>")])
def test_fetcher_never_works_around_blocks(resp):
    f, _ = mkfetch({"https://s.pl/robots.txt": ROBOTS, "https://s.pl/a": resp})
    with pytest.raises(Blocked):
        f.get("https://s.pl/a")
    assert f.session.calls.count("https://s.pl/a") == 1       # brak ponawiania/obchodzenia


def test_fetcher_other_http_errors():
    f, _ = mkfetch({"https://s.pl/robots.txt": ROBOTS, "https://s.pl/a": Resp(500, "")})
    with pytest.raises(FetchError):
        f.get("https://s.pl/a")


# --- scrape_shop_slot z atrapą fetchera ---------------------------------------------------------------
class FakeFetcher:
    def __init__(self, pages):
        self.pages, self.calls, self.requests_made = pages, [], 0

    def get(self, url):
        self.calls.append(url)
        v = self.pages.get(url)
        if isinstance(v, Exception):
            raise v
        if v is None:
            raise FetchError("404")
        return v


def shop_cfg(name, base, max_pages=3):
    return ShopConfig(name, True, "http", 4, {"ram": base}, None, "", max_pages)


def test_scrape_paginates_and_stops_on_duplicate_page():
    html = (FX / "x_kom_ram.html").read_text(encoding="utf-8")
    base = "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html"
    ff = FakeFetcher({base: html, base + "?page=2": html})          # strona 2 = te same produkty -> koniec
    offers, st = runner.scrape_shop_slot(ff, shop_cfg("x-kom", base), "ram", WL, "2026-12-01T06:00:00Z")
    assert st.status == "ok" and st.pages == 1 and st.items == 4 and len(ff.calls) == 2
    assert all(o.slot == "ram" for o in offers)


def test_scrape_blocked_on_first_page_and_partial_on_later_page():
    base = "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html"
    _, st = runner.scrape_shop_slot(FakeFetcher({base: Blocked("HTTP 403")}), shop_cfg("x-kom", base), "ram", WL, "t")
    assert st.status == "blocked"
    html = (FX / "x_kom_ram.html").read_text(encoding="utf-8")
    _, st = runner.scrape_shop_slot(FakeFetcher({base: html, base + "?page=2": Blocked("HTTP 429")}), shop_cfg("x-kom", base), "ram", WL, "t")
    assert st.status == "partial" and st.pages == 1


def test_scrape_robots_and_empty_listing():
    base = "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html"
    _, st = runner.scrape_shop_slot(FakeFetcher({base: RobotsDisallowed(base)}), shop_cfg("x-kom", base), "ram", WL, "t")
    assert st.status == "robots"
    _, st = runner.scrape_shop_slot(FakeFetcher({base: "<html><body>pusto</body></html>"}), shop_cfg("x-kom", base), "ram", WL, "t")
    assert st.status == "error" and "pusty" in st.note


def test_item_to_offer_uses_card_spec_and_rejects_wrong_ram():
    items = {i.title: i for i in listing("x-kom")}
    nolabel = next(i for t, i in items.items() if "Patriot 32GB (2x16GB) 6000MT/s CL30" in t)
    r = runner.item_to_offer("x-kom", "ram", nolabel, WL, "t")
    assert r.params["cl"] == 30 and r.params["total_gb"] == 32 and r.match_status == "ok" and r.params["unverified"]   # brak EXPO w opisie: oferta ok z ostrzeżeniem
    good = next(i for t, i in items.items() if "Kingston FURY 32GB (2x16GB) 6000MT/s CL30" in t)
    o = runner.item_to_offer("x-kom", "ram", good, WL, "t")
    assert o.match_status == "ok" and o.price_effective == 3355.0 and o.shipping == 0.0
    small = next(i for t, i in items.items() if "Corsair 16GB" in t)
    assert runner.item_to_offer("x-kom", "ram", small, WL, "t") is None              # 16 GB odrzucone


def test_no_profile_shop_reports_error():
    cfg = shop_cfg("Nieznany", "https://x.pl/ram")
    _, st = runner.scrape_shop_slot(FakeFetcher({}), cfg, "ram", WL, "t")
    assert st.status == "error"


# --- poprawki po przebiegu na żywo -------------------------------------------------------------------
def test_ram_speed_without_unit_and_ddr5_from_category():
    from gpubot.matcher import evaluate
    r = evaluate("ram", "GOODRAM 32GB (2x16GB) 6000 CL30 Rival Charge EXPO", WL)
    assert r.params["speed_mts"] == 6000 and r.status == "ok" and r.params["type_inferred"]      # DDR5 wynika z prędkości 6000 MT/s
    it = Item("Kingston FURY 32GB (2x16GB) 6000MT/s CL30 Beast Black EXPO", "https://x/p/1", 3355.0, True)
    o = runner.item_to_offer("x-kom", "ram", it, WL, "t", "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html")
    assert o.match_status == "ok"
    o2 = runner.item_to_offer("Morele", "ram", it, WL, "t", "https://www.morele.net/kategoria/pamieci-ram-38/")
    assert o2.match_status == "ok"              # kategoria mieszana, ale 6000 MT/s to nie DDR4


def test_implausible_code_discount_is_ignored_in_enrich(monkeypatch):
    html = ('<script type="application/ld+json">{"@type":"Product","offers":{"price":"3000","availability":"InStock"}}</script>'
            "<body>Dostawa od 14,99 zł. Cena z kodem DOSTAWA 149,00 zł</body>")
    o = mk("x", "gpu", 3000, "rx-9070", url="https://x/p/1")
    o.match_status = "ok"
    runner.enrich(FakeFetcher({"https://x/p/1": html}), [o], WL, log=lambda s: None)
    assert o.code is None and o.price_effective == 3000


def test_enrich_review_fills_params_from_spec_table():
    o = mk("x", "mb", 700, None, url="https://x/mb/1", title="ASUS PRIME B650-PLUS WIFI", match_status="review")
    html = "<table><tr><th>Format płyty</th><td>ATX</td></tr><tr><th>Gniazdo procesora</th><td>AM5</td></tr></table>"
    offers = [o]
    changed = runner.enrich_review(FakeFetcher({"https://x/mb/1": html}), offers, WL, log=lambda s: None)
    assert changed == 1 and offers[0].match_status == "ok" and offers[0].params["form"] == "ATX"


def test_enrich_review_drops_offers_that_turn_out_wrong():
    o = mk("x", "case", 300, None, url="https://x/c/1", title="Obudowa Test", match_status="review")
    html = "<table><tr><th>Typ obudowy</th><td>Mini Tower</td></tr></table>"
    offers = [o]
    runner.enrich_review(FakeFetcher({"https://x/c/1": html}), offers, WL, log=lambda s: None)
    assert offers == []


def test_spec_text_extraction_tables_and_definition_lists():
    from gpubot.scrapers.product import parse_product_page
    info = parse_product_page("<table><tr><td>Chipset</td><td>B650</td></tr></table><dl><dt>Format</dt><dd>mATX</dd></dl>")
    assert "Chipset: B650" in info.spec_text and "Format: mATX" in info.spec_text


def test_enrich_review_keeps_going_until_it_finds_matches():
    bad = "<table><tr><th>Typ obudowy</th><td>Mini Tower</td></tr></table>"
    good = ("<table><tr><th>Typ obudowy</th><td>Middle Tower</td></tr><tr><th>Standard płyty</th><td>ATX</td></tr>"
            "<tr><th>Front</th><td>Mesh</td></tr><tr><th>Maksymalna długość karty graficznej</th><td>380 mm</td></tr>"
            "<tr><th>Liczba zainstalowanych wentylatorów</th><td>3</td></tr></table>")
    offers, pages = [], {}
    for i in range(9):                       # 8 tanich, odrzuconych po sprawdzeniu + 1 droga, pasująca
        u = f"https://x/c/{i}"
        offers.append(mk("x", "case", 200 + i, None, url=u, title=f"Obudowa Endorfy {i}", match_status="review"))
        pages[u] = bad if i < 8 else good
    ff = FakeFetcher(pages)
    runner.enrich_review(ff, offers, WL, per_slot=6, log=lambda s: None)
    assert [o.url for o in offers] == ["https://x/c/8"] and offers[0].match_status == "ok"
    assert len(ff.calls) == 9                # nie zatrzymało się na pierwszych 6


def test_media_markt_unavailable_suffix_in_title_marks_out_of_stock():
    html = ('<script type="application/ld+json">{"@type":"ItemList","itemListElement":[{"item":{"name":"Pamięć RAM X 32 GB DDR5 niedostępny",'
            '"url":"https://mediamarkt.pl/p/1","offers":{"price":999}}},{"item":{"name":"Pamięć RAM Y 32 GB DDR5","url":"https://mediamarkt.pl/p/2","offers":{"price":1999}}}]}</script>')
    a, b = parse_itemlist(html, "https://mediamarkt.pl/")
    assert a.in_stock is False and b.in_stock is None


def test_access_probe_reports_status_and_headers_without_bypassing():
    from gpubot import access

    class R:
        status_code, content = 403, b"x"
        text = "<html><title>Attention Required! | Cloudflare</title></html>"
        headers = {"Server": "cloudflare", "CF-Ray": "abc", "Set-Cookie": "secret=1"}

    class S:
        def get(self, url, headers=None, timeout=None):
            assert "gpu-price-bot" in headers["User-Agent"] and "Mozilla" not in headers["User-Agent"]
            return R()

    row = access.probe_shop(S(), "gpu-price-bot/test", "x-kom", "https://x/")
    assert row["status"] == 403 and row["challenge"] is True and row["headers"]["Server"] == "cloudflare"
    assert "Set-Cookie" not in row["headers"]                      # ciasteczek nie zapisujemy


def test_slot_pages_overrides_max_pages_for_that_slot():
    html = (FX / "x_kom_ram.html").read_text(encoding="utf-8")
    base = "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html"
    pages = {base: html}
    for n in (2, 3, 4):
        pages[f"{base}?page={n}"] = html.replace("/p/", f"/p/{n}00") if False else "<html><body>pusto</body></html>"
    cfg = shop_cfg("x-kom", base, max_pages=1)
    ff = FakeFetcher(dict(pages))
    runner.scrape_shop_slot(ff, cfg, "ram", WL, "t")
    assert len(ff.calls) == 1                                       # tylko max_pages=1
    cfg.slot_pages = {"ram": 3}
    ff2 = FakeFetcher(dict(pages))
    runner.scrape_shop_slot(ff2, cfg, "ram", WL, "t")
    assert len(ff2.calls) == 2                                      # strona 2 pusta, więc kończy, ale próbowało głębiej niż max_pages
