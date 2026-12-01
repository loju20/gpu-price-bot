"""Polecenia CLI: run (przebieg), z trybem --dry-run."""
from __future__ import annotations

import argparse
import sys

from . import db, report, runner
from .builds import evaluate_all
from .config import ConfigError, load_shops, load_watchlist
from .scrapers.fetch import Fetcher


def make_fetcher(shops) -> Fetcher:
    delays = {}
    for s in shops.shops.values():
        for url in s.categories.values():
            delays[Fetcher.host(url)] = s.delay_s
    delays.setdefault("www.skapiec.pl", 5.0)
    return Fetcher(shops.user_agent, delays)


def cmd_run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="gpubot run")
    ap.add_argument("--dry-run", action="store_true", help="nic nie zapisuj do bazy i nie wysyłaj alertów")
    ap.add_argument("--shop", action="append", help="tylko wybrany sklep (można powtórzyć)")
    ap.add_argument("--slot", action="append", help="tylko wybrany slot (można powtórzyć)")
    ap.add_argument("--db", default="data/prices.db")
    ap.add_argument("--watchlist", default="watchlist.yml")
    ap.add_argument("--shops", default="shops.yml")
    ap.add_argument("--no-enrich", action="store_true", help="nie pobieraj stron produktów zwycięzców")
    ap.add_argument("--spec-enrich", type=int, default=10, help="ile najtańszych ofert 'do weryfikacji' na slot uzupełnić ze strony produktu (0 = wyłącz)")
    ap.add_argument("--no-alerts", action="store_true")
    ap.add_argument("--no-pepper", action="store_true", help="pomiń kody z Pepper.pl")
    ap.add_argument("--manual", default="manual_offers.yml", help="plik z ręcznymi ofertami (sklepy blokujące boty)")
    ap.add_argument("--no-manual", action="store_true", help="pomiń ręczne oferty")
    ap.add_argument("--no-feeds", action="store_true", help="pomiń feedy afiliacyjne (shops.yml: feeds)")
    ap.add_argument("--no-skapiec", action="store_true", help="pomiń ceny dużych sklepów pobierane przez Skąpiec")
    ap.add_argument("--no-allegro", action="store_true", help="pomiń Allegro (domyślnie włączone, gdy są klucze ALLEGRO_*)")
    ap.add_argument("--max-pages", type=int, help="nadpisz max_pages dla wszystkich sklepów")
    a = ap.parse_args(argv)
    try:
        wl, shops = load_watchlist(a.watchlist), load_shops(a.shops)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if a.max_pages:
        for s in shops.shops.values():
            s.max_pages = a.max_pages
    now, ts = runner.now_ts()
    fetcher = make_fetcher(shops)
    print(f"Start {ts}  (tryb: {'DRY-RUN' if a.dry_run else 'zapis do ' + a.db})")
    res = runner.scrape(wl, shops, fetcher, ts, a.shop, a.slot)
    if not a.no_manual:
        from . import manual

        try:
            man = manual.load_offers(wl, a.manual, ts)
        except manual.ManualError as e:
            print(e, file=sys.stderr)
            return 2
        if man:
            print(f"Ręczne oferty: {len(man)}")
            res.offers.extend(man)
    if not a.no_skapiec and shops.skapiec.get("enabled") and not a.shop:
        from . import skapiec

        direct = {s.shop for s in res.stats if s.status in ("ok", "partial")}
        sk_offers, sk_counts = skapiec.fetch_offers(fetcher, wl, ts, direct, shops.skapiec["max_comp_pages"])
        sk_offers = skapiec.sanity_filter(sk_offers, res.offers)
        res.offers.extend(sk_offers)
        for slot, n in sk_counts.items():
            res.stats.append(runner.RunStat("Skąpiec", slot, "ok", 0, n, n, 0))
    if not a.no_feeds and shops.feeds:
        from . import feeds

        res.offers.extend(feeds.load_feeds(shops.feeds, wl, ts, shops.user_agent))
    if not a.no_allegro:
        from . import allegro

        extra = allegro.fetch_offers(wl, ts)
        res.offers.extend(extra)
    if a.spec_enrich > 0 and not a.no_enrich:
        print(f"Uzupełnienie parametrów ze stron produktów: zmieniono status {runner.enrich_review(fetcher, res.offers, wl, a.spec_enrich)} ofert")
    if not a.no_enrich:
        print(f"Strony produktów (zwycięzcy): {runner.enrich(fetcher, res.offers, wl)}")
    coupons = []
    if not a.no_pepper:
        from . import pepper

        coupons = pepper.fetch_coupons(fetcher, wl)
        print(f"Pepper.pl: {len(coupons)} kodów (niezweryfikowane), dopasowano do ofert: {pepper.attach(res.offers, coupons)}")
    print("\n" + report.stats_table(res.stats))
    print("\nNajtańsze oferty:\n" + report.best_table(res.offers, wl))
    builds = evaluate_all(res.offers, wl, shops.shops)
    print("\nZestawy:\n" + report.builds_table(builds))
    print("\n" + report.review_list(res.offers))
    print(f"\nZapytań HTTP: {fetcher.requests_made}")
    if not a.dry_run:
        conn = db.connect(a.db)
        n = runner.save_run(conn, ts, res, wl)
        for b in builds:
            db.save_build(conn, ts, b)
        db.save_coupons(conn, ts, coupons)
        print(f"Zapisano {n} ofert do {a.db}")
        db.prune(conn, now)
        try:
            from . import export

            export.export(conn, wl, shops, now)
        except Exception as e:  # noqa: BLE001 - eksport nie może przerwać przebiegu
            print(f"Eksport dashboardu pominięty: {e}")
        if not a.no_alerts:
            try:
                from .alerting import process_alerts
            except ImportError:
                pass
            else:
                process_alerts(conn, wl, shops, now, ts, builds)
    return 0


def cmd_test_alert(argv: list[str]) -> int:
    """Wysyła jedną wiadomość testową na webhook z DISCORD_WEBHOOK_URL (adres nigdy nie jest wypisywany)."""
    from . import discord

    if discord.webhook_url() is None:
        print(f"Brak {discord.ENV}. Ustaw go: $env:{discord.ENV} = 'https://discord.com/api/webhooks/...' albo wpisz do pliku .env")
        return 2
    try:
        n = discord.send([{"title": "gpu-price-bot: test", "description": "Webhook działa. To jest wiadomość testowa.", "color": 0x2ECC71}])
    except RuntimeError as e:
        print(discord.mask(str(e)))
        return 1
    print(f"Wysłano {n} wiadomość testową.")
    return 0


def cmd_summary(argv: list[str]) -> int:
    """Podsumowanie dzienne z bazy: wypisuje JSON embedów (--send wysyła na Discord)."""
    import json

    from . import alerting, discord

    ap = argparse.ArgumentParser(prog="gpubot summary")
    ap.add_argument("--db", default="data/prices.db")
    ap.add_argument("--send", action="store_true")
    a = ap.parse_args(argv)
    wl, shops = load_watchlist(), load_shops()
    conn = db.connect(a.db)
    now, ts = runner.now_ts()
    offers = db.current_offers(conn, now, max_age_h=12)
    builds = evaluate_all(offers, wl, shops.shops)
    embeds = alerting.summary_embeds(conn, wl, offers, builds, now, ts, [])
    if a.send:
        print(f"Wysłano {discord.send(embeds)} wiadomości.")
    else:
        print(json.dumps(embeds, ensure_ascii=False, indent=2))
    return 0


def cmd_export(argv: list[str]) -> int:
    from . import export

    ap = argparse.ArgumentParser(prog="gpubot export")
    ap.add_argument("--db", default="data/prices.db")
    ap.add_argument("--out", default="site/data/data.json")
    a = ap.parse_args(argv)
    wl, shops = load_watchlist(), load_shops()
    now, _ = runner.now_ts()
    path = export.export(db.connect(a.db), wl, shops, now, a.out)
    print(f"Zapisano {path} ({path.stat().st_size // 1024} KB)")
    return 0


def cmd_discover(argv: list[str]) -> int:
    """Ręcznie: które sklepy poza naszą listą oferują modele GPU (Skąpiec). Nie działa w cronie."""
    from . import compare

    wl, shops = load_watchlist(), load_shops()
    fetcher = make_fetcher(shops)
    fetcher.default_delay = 8.0
    pages = compare.discover(fetcher, wl)
    print(compare.report(pages))
    compare.save(pages)
    print(f"\nZapytań HTTP: {fetcher.requests_made}; zapisano data/discovery.json")
    return 0
