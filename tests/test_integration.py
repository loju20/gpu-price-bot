"""Przebieg od końca do końca na fixtures: scrape -> baza -> alerty -> eksport (bez sieci)."""
import json
import os
from datetime import datetime
from pathlib import Path

from gpubot import alerting, db, export, runner
from gpubot.builds import evaluate_all
from gpubot.config import ShopConfig, Shops, load_shops
from gpubot.env import load_dotenv
from tests.helpers import ROOT, WL
from tests.test_scrapers import FX, FakeFetcher

NOW = datetime(2026, 12, 1, 6, 30, 0)
TS = "2026-12-01T06:30:00Z"
BASE = "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html"


def shops(**kw):
    cfg = ShopConfig("x-kom", True, "http", 4, {"ram": BASE}, None, "", 1, **kw)
    return Shops("gpu-price-bot/test", {"x-kom": cfg})


def test_full_pipeline_scrape_save_alert_export(tmp_path, monkeypatch):
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(WL.slots["ram"], "alert_below", 4000)
    ff = FakeFetcher({BASE: (FX / "x_kom_ram.html").read_text(encoding="utf-8")})
    res = runner.scrape(WL, shops(), ff, TS, log=lambda s: None)
    assert res.stats[0].status == "ok" and res.offers
    conn = db.connect(tmp_path / "p.db")
    assert runner.save_run(conn, TS, res, WL) > 0
    builds = evaluate_all(res.offers, WL)
    out = alerting.process_alerts(conn, WL, None, NOW, TS, builds, log=lambda s: None)
    assert out["alerts"] == 1                                    # cena RAM poniżej progu 4000 zł
    path = export.export(conn, WL, shops(), NOW, tmp_path / "d.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    ram = next(s for s in data["slots"] if s["slot"] == "ram")["groups"][0]
    assert ram["offers"] and ram["offers"][0]["price_effective"] == 3355
    assert data["status"][0]["status"] == "ok" and "webhooks" not in json.dumps(data)


def test_default_shipping_marks_offer_as_estimated():
    from gpubot.scrapers.parse import Item
    it = Item("Kingston FURY 32GB (2x16GB) 6000MT/s CL30 Beast Black EXPO", "https://x/p/1", 3355.0, True)
    o = runner.item_to_offer("x-kom", "ram", it, WL, TS, BASE, 14.99)
    assert o.shipping == 14.99 and o.shipping_estimated and o.price_effective == 3369.99
    free = runner.item_to_offer("x-kom", "ram", Item(it.title, it.url, 3355.0, True, None, 0.0), WL, TS, BASE, 14.99)
    assert free.shipping == 0.0 and not free.shipping_estimated and free.price_effective == 3355        # dostawa z karty ma pierwszeństwo
    unknown = runner.item_to_offer("x-kom", "ram", it, WL, TS, BASE, None)
    assert unknown.shipping_estimated and unknown.price_effective == 3355


def test_default_shipping_validated():
    import yaml
    from gpubot.config import ConfigError, parse_shops
    d = yaml.safe_load((ROOT / "shops.yml").read_text(encoding="utf-8"))
    d["shops"]["x-kom"]["default_shipping"] = -3
    try:
        parse_shops(d)
    except ConfigError as e:
        assert "default_shipping" in str(e)
    else:
        raise AssertionError("brak błędu walidacji")


def test_dotenv_loader_respects_existing_env_and_hides_values(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# komentarz\nALLEGRO_CLIENT_ID="abc"\nALLEGRO_CLIENT_SECRET=xyz\nDISCORD_WEBHOOK_URL=\nPUSTE\n', encoding="utf-8")
    monkeypatch.delenv("ALLEGRO_CLIENT_ID", raising=False)
    monkeypatch.delenv("ALLEGRO_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "z-env")
    loaded = load_dotenv(env)
    assert sorted(loaded) == ["ALLEGRO_CLIENT_ID", "ALLEGRO_CLIENT_SECRET"]       # tylko nazwy, bez wartości
    assert os.environ["ALLEGRO_CLIENT_ID"] == "abc" and os.environ["DISCORD_WEBHOOK_URL"] == "z-env"
    from gpubot import allegro
    assert allegro.credentials() == ("abc", "xyz")
    monkeypatch.delenv("ALLEGRO_CLIENT_ID")
    monkeypatch.delenv("ALLEGRO_CLIENT_SECRET")


def test_no_control_characters_in_sources():
    """Zabezpieczenie przed zepsutymi regexami (\b zapisane jako znak sterujący)."""
    bad = []
    for p in list((ROOT / "gpubot").rglob("*.py")) + list((ROOT / "tests").glob("*.py")) + [ROOT / "watchlist.yml", ROOT / "shops.yml"]:
        text = p.read_text(encoding="utf-8")
        if any(ord(c) < 32 and c not in "\n\r\t" for c in text) or chr(0xfffd) in text:
            bad.append(p.name)
    assert not bad, bad


def test_cmd_run_end_to_end_with_fake_network(tmp_path, monkeypatch, capsys):
    """Całe polecenie `gpubot run` (scrape, Pepper, baza, alerty, eksport) na atrapie sieci."""
    from gpubot import cli
    from gpubot.scrapers.fetch import FetchError

    xkom = "https://www.x-kom.pl/g-5/c/3402-pamieci-ram-ddr5.html"
    feed = ('<?xml version="1.0"?><rss xmlns:pepper="http://www.pepper.com/rss" version="2.0"><channel><item><pepper:merchant name="x-kom"/>'
            '<title><![CDATA[Pamięć RAM DDR5 kod RAMTEST5 -5%]]></title><description>kod RAMTEST5</description>'
            "<link>https://www.pepper.pl/promocje/1</link></item></channel></rss>")
    pages = {xkom: (FX / "x_kom_ram.html").read_text(encoding="utf-8")}
    pages.update({u: feed for u in ("https://www.pepper.pl/rss/nowe", "https://www.pepper.pl/rss/kupony")})

    class Net(FakeFetcher):
        def get(self, url):
            if url not in self.pages:
                raise FetchError("brak w atrapie")
            self.calls.append(url)
            return self.pages[url]

    monkeypatch.setattr(cli, "make_fetcher", lambda shops: Net(pages))
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("ALLEGRO_CLIENT_ID", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "site").mkdir()
    for f in ("watchlist.yml", "shops.yml"):
        (tmp_path / f).write_text((ROOT / f).read_text(encoding="utf-8"), encoding="utf-8")
    rc = cli.cmd_run(["--db", str(tmp_path / "p.db"), "--shop", "x-kom", "--slot", "ram", "--spec-enrich", "0", "--no-allegro"])
    out = capsys.readouterr().out
    assert rc == 0 and "Pepper.pl: 1 kodów" in out and "Zapisano" in out and "Błąd" not in out
    conn = db.connect(tmp_path / "p.db")
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] > 0
    assert conn.execute("SELECT COUNT(*) FROM coupons WHERE verified = 0").fetchone()[0] == 1
    assert (tmp_path / "site" / "data" / "data.json").exists()
    rc2 = cli.cmd_run(["--dry-run", "--shop", "x-kom", "--slot", "ram", "--no-allegro", "--no-pepper", "--no-enrich"])
    assert rc2 == 0
