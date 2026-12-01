import io

import pytest
import yaml

from gpubot import feeds
from gpubot.config import ConfigError, FeedConfig, parse_shops
from tests.helpers import ROOT, WL

GOOGLE = """<?xml version="1.0"?><rss xmlns:g="http://base.google.com/ns/1.0" version="2.0"><channel>
<item><title>Pamięć RAM Patriot Viper Venom DDR5 32GB (2 x 16GB) 6000 CL36 Szary</title><link>https://www.euro.com.pl/p/1?pid=AFF</link>
 <g:price>2269.00 PLN</g:price><g:sale_price>2169.00 PLN</g:sale_price><g:availability>in stock</g:availability>
 <g:product_type>Komputery > Pamięci RAM</g:product_type><g:shipping><g:price>0 PLN</g:price></g:shipping></item>
<item><title>Karta graficzna Gigabyte Radeon RX 9070 XT GAMING OC 16GB</title><link>https://www.euro.com.pl/p/2</link>
 <g:price>4299,00 PLN</g:price><g:availability>out of stock</g:availability><g:product_type>Karty graficzne</g:product_type></item>
<item><title>Karta graficzna Radeon RX 9070 16GB</title><link>https://www.euro.com.pl/p/3</link><g:price>4199</g:price><g:product_type>Karty graficzne</g:product_type></item>
<item><title>Pralka Bosch</title><link>https://www.euro.com.pl/p/4</link><g:price>1999</g:price></item>
<item><title>Laptop ASUS RTX 5070 Ti</title><link>https://www.euro.com.pl/p/5</link><g:price>9999</g:price><g:product_type>Laptopy</g:product_type></item>
</channel></rss>"""

CENEO = """<?xml version="1.0"?><offers><o id="1" url="https://www.avans.pl/p/9" price="2599,00" avail="1">
<cat>Pamięci RAM</cat><name>Pamięć RAM Kingston FURY 32GB (2x16GB) DDR5 6000MT/s CL30 Beast</name><desc>Zestaw</desc>
<attrs><a name="Opóźnienia">CL30</a></attrs></o>
<o id="2" url="https://www.avans.pl/p/10" price="199" avail="99"><cat>AGD</cat><name>Czajnik</name></o></offers>"""

CFG = FeedConfig("RTV Euro AGD (feed)", "EURO_FEED_URL", "google")


def test_google_feed_parsed_through_matcher():
    out = feeds.parse_feed(io.BytesIO(GOOGLE.encode()), CFG, WL, "ts")
    by = {o.url: o for o in out}
    ram = by["https://www.euro.com.pl/p/1?pid=AFF"]
    assert ram.slot == "ram" and ram.params["cl"] == 36 and ram.price_list == 2169.0 and ram.shipping == 0.0     # cena promocyjna
    assert ram.source == "feed" and ram.match_status == "ok" and ram.shop == "RTV Euro AGD (feed)"
    xt = by["https://www.euro.com.pl/p/2"]
    assert xt.model_id == "rx-9070-xt" and xt.price_list == 4299.0 and xt.in_stock is False       # przecinek dziesiętny, brak w magazynie
    assert by["https://www.euro.com.pl/p/3"].model_id == "rx-9070"
    assert len(out) == 3                                                                         # pralka i laptop odrzucone


def test_ceneo_feed_parsed():
    out = feeds.parse_feed(io.BytesIO(CENEO.encode()), FeedConfig("Avans (feed)", "AVANS_FEED_URL", "ceneo"), WL, "ts")
    assert len(out) == 1 and out[0].slot == "ram" and out[0].price_list == 2599.0 and out[0].params["cl"] == 30


def test_price_formats():
    assert feeds._price("2 169,00 PLN") == 2169.0 and feeds._price("1.299,99") == 1299.99 and feeds._price("4299.00 PLN") == 4299.0
    assert feeds._price(None) is None and feeds._price("brak") is None


class Resp:
    def __init__(self, code, content=b""):
        self.status_code, self.content = code, content


def test_load_feeds_uses_env_and_never_logs_the_url(monkeypatch):
    secret = "https://feeds.example/x?token=SUPERSECRET"
    monkeypatch.setenv("EURO_FEED_URL", secret)
    logs = []
    out = feeds.load_feeds([CFG], WL, "ts", "gpu-price-bot/test", log=logs.append, get=lambda url, **k: Resp(200, GOOGLE.encode()))
    assert len(out) == 3 and not any("SUPERSECRET" in l for l in logs)
    bad = feeds.load_feeds([CFG], WL, "ts", "ua", log=logs.append, get=lambda url, **k: Resp(403))
    assert bad == [] and not any("SUPERSECRET" in l for l in logs)


def test_feed_without_env_or_disabled_or_broken_is_skipped(monkeypatch):
    monkeypatch.delenv("EURO_FEED_URL", raising=False)
    logs = []
    assert feeds.load_feeds([CFG], WL, "ts", "ua", log=logs.append, get=lambda *a, **k: 1 / 0) == []
    assert "brak zmiennej EURO_FEED_URL" in logs[0]
    monkeypatch.setenv("EURO_FEED_URL", "https://x/f")
    assert feeds.load_feeds([FeedConfig("X", "EURO_FEED_URL", "google", enabled=False)], WL, "ts", "ua", get=lambda *a, **k: 1 / 0) == []
    out = feeds.load_feeds([CFG], WL, "ts", "ua", log=logs.append, get=lambda *a, **k: Resp(200, b"<rss><nie xml"))
    assert out == [] and "niepoprawny XML" in logs[-1]


def test_shops_yml_feeds_validated_and_default_disabled():
    d = yaml.safe_load((ROOT / "shops.yml").read_text(encoding="utf-8"))
    sh = parse_shops(d)
    assert len(sh.feeds) == 2 and not any(f.enabled for f in sh.feeds)
    d["feeds"].append({"name": "Zły", "url_env": "https://feed.example/token", "format": "xyz"})
    with pytest.raises(ConfigError) as e:
        parse_shops(d)
    assert "url_env" in str(e.value) and "format" in str(e.value)
