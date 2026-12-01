from gpubot import allegro, compare
from tests.helpers import WL

# --- Allegro ---------------------------------------------------------------------------------
def item(name="MSI GeForce RTX 5070 Ti 16GB VENTUS", price="3399.00", company=True, fmt="BUY_NOW", free=False, avail=5, oid="1"):
    return {"id": oid, "name": name, "seller": {"id": "9", "company": company, "superSeller": False},
            "sellingMode": {"format": fmt, "price": {"amount": price, "currency": "PLN"}},
            "delivery": {"availableForFree": free, "lowestPrice": {"amount": "14.99", "currency": "PLN"}}, "stock": {"available": avail}}


def test_allegro_item_conversion_and_filters():
    o = allegro.item_to_offer(item(), "gpu", WL, "t")
    assert o.shop == "Allegro" and o.model_id == "rtx-5070-ti" and o.price_effective == 3399 + 14.99 and o.source == "api"
    assert allegro.item_to_offer(item(free=True), "gpu", WL, "t").price_effective == 3399
    assert allegro.item_to_offer(item(company=False), "gpu", WL, "t") is None            # sprzedawca prywatny
    assert allegro.item_to_offer(item(fmt="AUCTION"), "gpu", WL, "t") is None            # licytacja
    assert allegro.item_to_offer(item(name="MSI GeForce RTX 5070 16GB uszkodzona"), "gpu", WL, "t") is None
    assert allegro.item_to_offer(item(name="RTX 5070 Ti laptop"), "gpu", WL, "t") is None
    assert allegro.item_to_offer(item(avail=0), "gpu", WL, "t").in_stock is False


def test_allegro_disabled_without_keys_and_no_network(monkeypatch):
    monkeypatch.delenv("ALLEGRO_CLIENT_ID", raising=False)
    monkeypatch.delenv("ALLEGRO_CLIENT_SECRET", raising=False)
    assert allegro.credentials() is None
    assert allegro.fetch_offers(WL, "t", get=lambda *a, **k: 1 / 0, post=lambda *a, **k: 1 / 0) == []


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


def test_allegro_flow_with_fake_api(monkeypatch):
    monkeypatch.setenv("ALLEGRO_CLIENT_ID", "id")
    monkeypatch.setenv("ALLEGRO_CLIENT_SECRET", "secret")
    seen = {}

    def post(url, params=None, headers=None, timeout=None):
        seen["auth"] = headers["Authorization"]
        return Resp(200, {"access_token": "tok"})

    def get(url, params=None, headers=None, timeout=None):
        seen.setdefault("phrases", []).append(params["phrase"])
        assert headers["Authorization"] == "Bearer tok" and params["sellingMode.format"] == "BUY_NOW"
        if params["phrase"] == "RTX 5070 Ti":
            return Resp(200, {"items": {"regular": [item()], "promoted": []}})
        return Resp(200, {"items": {"regular": [], "promoted": []}})

    out = allegro.fetch_offers(WL, "t", log=lambda s: None, get=get, post=post, sleep=lambda s: None)
    assert [o.model_id for o in out] == ["rtx-5070-ti"] and seen["auth"].startswith("Basic ") and len(seen["phrases"]) == 12


def test_allegro_token_failure_is_reported_not_raised(monkeypatch):
    monkeypatch.setenv("ALLEGRO_CLIENT_ID", "id")
    monkeypatch.setenv("ALLEGRO_CLIENT_SECRET", "secret")
    logs = []
    out = allegro.fetch_offers(WL, "t", log=logs.append, post=lambda *a, **k: Resp(401, {}), sleep=lambda s: None)
    assert out == [] and "tokenu" in logs[0] and "secret" not in logs[0]


# --- Skąpiec ---------------------------------------------------------------------------------
CAT = '<a href="/site/cat/14/comp/111" title="ASUS Prime GeForce RTX 5070 Ti 16GB">x</a><a href="/site/cat/14/comp/222" title="Sapphire Radeon RX 9070 XT Pulse 16GB">x</a><a href="/site/cat/14/comp/333" title="Gigabyte Radeon RX 9070 GAMING OC 16GB">x</a><a href="/produkt/1">nie</a>'
COMP = ('<div class="row"><img alt="Amazon.pl"><span>2 092,65 zł</span></div><div class="row"><img alt="x-kom"><span>2 199,00 zł</span></div>'
        '<div class="row"><img alt="TanieKomputery.pl"><span>2 050,00 zł</span></div><div class="row"><img alt="Morele.net"><span>2 150,00 zł</span></div><img alt="logo">')


def test_skapiec_category_and_comparison_parsing():
    items = compare.parse_category(CAT, "https://www.skapiec.pl/cat/14-karty-graficzne.html")
    assert [u for _, u in items] == ["https://www.skapiec.pl/site/cat/14/comp/111", "https://www.skapiec.pl/site/cat/14/comp/222",
                                     "https://www.skapiec.pl/site/cat/14/comp/333"]
    offers = compare.parse_comparison(COMP)
    assert offers[0] == ("TanieKomputery.pl", 2050.0) and ("x-kom", 2199.0) in offers and all(n != "logo" for n, _ in offers)


def test_skapiec_known_vs_new_shops_and_model_matching():
    assert compare.known_shop("Morele.net") == "Morele" and compare.known_shop("x-kom") == "x-kom" and compare.known_shop("Amazon.pl") is None


class FakeFetcher:
    requests_made = 0

    def get(self, url):
        return CAT if url.endswith("karty-graficzne.html") else COMP


def test_skapiec_discover_distinguishes_9070_from_xt_and_reports_new_shops():
    pages = compare.discover(FakeFetcher(), WL, log=lambda s: None)
    by_model = {p.model_id: p for p in pages}
    assert by_model["rx-9070-xt"].title.startswith("Sapphire") and by_model["rx-9070"].title.startswith("Gigabyte")
    assert "rtx-5070-ti" in by_model
    text = compare.report(pages)
    assert "TanieKomputery.pl" in text and "poza naszą listą" in text and "Kandydaci na nowe sklepy" in text


def test_skapiec_price_split_across_elements_and_delivery_ignored():
    html = ('<div><img alt="Allegro"><span>2 220</span><span>,00 zł</span><span>Dostawa 0 zł</span></div>'
            '<div><img alt="Empik.com"><span>Dostawa od 12,99 zł</span><span>2 349</span><span>,99 zł</span></div>')
    assert dict(compare.parse_comparison(html)) == {"Allegro": 2220.0, "Empik.com": 2349.99}


def test_skapiec_discover_skips_8gb_5060ti_for_16gb_model():
    cat = ('<a href="/site/cat/14/comp/1" title="GIGABYTE GeForce RTX 5060 Ti GAMING OC 8G NVIDIA 8 GB GDDR7">x</a>'
           '<a href="/site/cat/14/comp/2" title="ASUS GeForce RTX 5060 Ti Dual 16GB GDDR7">x</a>')

    class F:
        requests_made = 0

        def get(self, url):
            return cat if url.endswith("karty-graficzne.html") else COMP

    pages = compare.discover(F(), WL, log=lambda s: None)
    assert [p.title for p in pages if p.model_id == "rtx-5060-ti-16"] == ["ASUS GeForce RTX 5060 Ti Dual 16GB GDDR7"]
