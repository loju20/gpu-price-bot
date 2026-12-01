from gpubot import skapiec
from gpubot.config import load_shops
from tests.helpers import ROOT, WL

LISTING = ('<div class="p"><a href="/site/cat/14/comp/1" title="Gigabyte Radeon RX 9070 XT GAMING OC 16GB">x</a><span>od 4 299</span><span>,00 zł</span></div>'
           '<div class="p"><a href="/site/cat/14/comp/2" title="Sapphire Radeon RX 9070 XT Pulse 16GB">x</a><span>od 4 499,00 zł</span></div>'
           '<div class="p"><a href="/site/cat/14/comp/3" title="ASUS Radeon RX 9070 XT TUF 16GB">x</a><span>od 4 999,00 zł</span></div>'
           '<div class="p"><a href="/site/cat/14/comp/4" title="MSI GeForce RTX 5060 Ti 8GB Ventus">x</a><span>od 2 199,00 zł</span></div>'
           '<div class="p"><a href="/site/cat/14/comp/5" title="Laptop ASUS RTX 5070 Ti">x</a><span>od 9 999,00 zł</span></div>')
COMP = ('<div class="row"><img alt="RTV EURO AGD"><span>4 299</span><span>,00 zł</span><span>Dostawa 0 zł</span>'
        '<a href="https://www.skapiec.pl/site/red/1/1/1?rc=1&amp;badge=1">Idź do sklepu</a></div>'
        '<div class="row"><img alt="Mediaexpert.pl"><span>4 399,00 zł</span><a href="/site/red/2/1/1">Idź</a></div>'
        '<div class="row"><img alt="x-kom.pl"><span>4 349,00 zł</span><a href="/site/red/3/1/1">Idź</a></div>'
        '<div class="row"><img alt="Morele.net"><span>4 450,00 zł</span><a href="/site/red/4/1/1">Idź</a></div>'
        '<div class="row"><img alt="Malysklep.pl"><span>3 999,00 zł</span><a href="/site/red/5/1/1">Idź</a></div>')


def test_listing_parsing_with_split_prices():
    items = skapiec.parse_listing(LISTING, "https://www.skapiec.pl/cat/14-karty-graficzne.html")
    by = {i.url.rsplit("/", 1)[-1]: i for i in items}
    assert by["1"].price_from == 4299.0 and by["4"].price_from == 2199.0 and len(items) == 5


def test_offer_rows_with_redirect_links():
    rows = {n: (p, l) for n, p, l in skapiec.parse_offers(COMP)}
    assert rows["RTV EURO AGD"] == (4299.0, "https://www.skapiec.pl/site/red/1/1/1?rc=1&badge=1")
    assert rows["Mediaexpert.pl"][1] == "https://www.skapiec.pl/site/red/2/1/1"


def test_only_big_shops_are_recognised():
    assert skapiec.big_shop("Mediaexpert.pl") == "Media Expert" and skapiec.big_shop("RTV EURO AGD") == "RTV Euro AGD"
    assert skapiec.big_shop("x-kom.pl") == "x-kom" and skapiec.big_shop("Amazon.pl") == "Amazon.pl" and skapiec.big_shop("OleOle!") == "OleOle!"
    assert skapiec.big_shop("Malysklep.pl") is None and skapiec.big_shop("erli.pl") is None


def test_candidates_use_matcher_and_cheapest_per_model():
    items = skapiec.parse_listing(LISTING, "https://www.skapiec.pl/cat/14-karty-graficzne.html")
    picked = skapiec.pick_candidates("gpu", items, WL, per_model=2)
    ids = [(it.url.rsplit("/", 1)[-1], m.model_id) for it, m in picked]
    assert ids == [("4", "rtx-5060-ti-8"), ("1", "rx-9070-xt"), ("2", "rx-9070-xt")]      # laptop odrzucony, max 2 na model


class FakeFetcher:
    def __init__(self):
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        if "/comp/" in url:
            return COMP
        if url.endswith("14-karty-graficzne.html"):
            return LISTING
        return "<html></html>"


def test_fetch_offers_skips_directly_scraped_shops_and_small_shops():
    ff = FakeFetcher()
    offers, counts = skapiec.fetch_offers(ff, WL, "ts", skip_shops={"Morele"}, max_comp_pages=10, log=lambda s: None)
    shops = {o.shop for o in offers}
    assert shops == {"RTV Euro AGD (Skąpiec)", "Media Expert (Skąpiec)", "x-kom (Skąpiec)"}     # Morele pobrane bezpośrednio, mały sklep pominięty
    o = next(x for x in offers if x.shop.startswith("RTV") and x.model_id == "rx-9070-xt" and x.url.endswith("badge=1"))
    assert o.source == "skapiec" and o.shipping_estimated and o.price_effective == 4299.0 and o.params["compare_url"].endswith("/comp/1")
    assert counts["gpu"] == len([x for x in offers if x.slot == "gpu"])
    assert all("/site/red/" not in c for c in ff.calls)                                       # przekierowań do sklepów bot nie otwiera


def test_comp_page_budget_respected():
    ff = FakeFetcher()
    skapiec.fetch_offers(ff, WL, "ts", skip_shops=set(), max_comp_pages=1, log=lambda s: None)
    assert sum("/comp/" in c for c in ff.calls) == 1


def test_shops_yml_enables_skapiec():
    sh = load_shops(ROOT / "shops.yml")
    assert sh.skapiec == {"enabled": True, "max_comp_pages": 60}


def test_page_urls():
    assert skapiec.page_url("https://www.skapiec.pl/cat/14-karty-graficzne.html", 2) == "https://www.skapiec.pl/cat/14-karty-graficzne/page/2"
    assert skapiec.page_url("https://www.skapiec.pl/cat/7-pamieci-ram/typ:ddr5", 1).endswith("typ:ddr5")


def test_suspiciously_low_price_vs_median_is_skipped():
    comp = ('<div class="row"><img alt="Amazon.pl"><span>751,62 zł</span><a href="/site/red/1/1/1">Idź do sklepu</a></div>'
            '<div class="row"><img alt="Mediaexpert.pl"><span>2 549,00 zł</span><a href="/site/red/2/1/1">Idź do sklepu</a></div>'
            '<div class="row"><img alt="x-kom.pl"><span>2 599,00 zł</span><a href="/site/red/3/1/1">Idź do sklepu</a></div>'
            '<div class="row"><img alt="Morele.net"><span>2 650,00 zł</span><a href="/site/red/4/1/1">Idź do sklepu</a></div>')

    class F:
        def get(self, url):
            return comp if "/comp/" in url else LISTING if url.endswith("karty-graficzne.html") else "<html></html>"

    offers, _ = skapiec.fetch_offers(F(), WL, "ts", set(), 2, log=lambda s: None)
    assert offers and not any(o.shop.startswith("Amazon") for o in offers)


def test_sanity_filter_drops_prices_far_below_direct_median():
    from tests.helpers import mk
    direct = [mk(s, "ram", p, params={"cl": 30}, url=f"https://{s}/ram") for s, p in (("al.to", 2600), ("Neonet", 2700), ("Morele", 2800), ("x", 2900))]
    bogus = mk("Amazon.pl (Skąpiec)", "ram", 752, url="https://sk/1")
    fine = mk("Media Expert (Skąpiec)", "ram", 2249, url="https://sk/2")
    bogus.source = fine.source = "skapiec"
    out = skapiec.sanity_filter([bogus, fine], direct, log=lambda s: None)
    assert out == [fine]
    # za mało własnych ofert w grupie: nie oceniamy (zostawiamy), bo nie ma punktu odniesienia
    assert skapiec.sanity_filter([bogus], direct[:2], log=lambda s: None) == [bogus]
    # oferty ze Skąpca nie liczą się do własnej mediany
    assert skapiec.sanity_filter([bogus], [fine, fine, fine], log=lambda s: None) == [bogus]
