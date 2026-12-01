import json
from datetime import datetime

import pytest
import requests

from gpubot import alerting, db, discord
from gpubot.builds import evaluate_all
from tests.helpers import WL, catalog, mk

NOW = datetime(2026, 12, 1, 6, 0, 0)
TS = "2026-12-01T06:00:00Z"


def seed_history(conn, key="rx-9070", prices=(2600, 2500, 2450, 2400, 2500), slot="gpu", model=True):
    offers = []
    for i, p in enumerate(prices):
        d = f"2026-11-{24 + i:02d}"
        offers.append(mk("x", slot, p, key if model else None, url=f"https://x/{key}/{i}", ts=f"{d}T06:00:00Z"))
    db.save_offers(conn, offers)


def current(conn, offers):
    for o in offers:
        o.ts = TS
    db.save_offers(conn, offers)
    return db.current_offers(conn, NOW, max_age_h=1)


def test_no_alert_on_first_run_without_history_or_threshold():
    conn = db.connect(":memory:")
    offers = current(conn, [mk("x", "gpu", 2300, "rx-9070")])
    assert alerting.find_alerts(conn, WL, offers, NOW, TS) == []


def test_new_historic_minimum_alert():
    conn = db.connect(":memory:")
    seed_history(conn)                                             # minimum 2400
    offers = current(conn, [mk("x", "gpu", 2390, "rx-9070", url="https://x/new")])
    a = alerting.find_alerts(conn, WL, offers, NOW, TS)
    assert len(a) == 1 and "historyczne minimum" in a[0].reasons[0] and a[0].prev_min == 2400


def test_drop_5_percent_vs_median_of_7_days():
    conn = db.connect(":memory:")
    seed_history(conn, prices=(2600, 2600, 2600, 2600, 2600))      # mediana 2600
    offers = current(conn, [mk("x", "gpu", 2470, "rx-9070", url="https://x/n")])   # -5,0%
    reasons = alerting.find_alerts(conn, WL, offers, NOW, TS)[0].reasons
    assert any("spadek 5.0%" in r for r in reasons)
    conn2 = db.connect(":memory:")
    seed_history(conn2, prices=(2600, 2600, 2600, 2600, 2600))
    offers2 = current(conn2, [mk("x", "gpu", 2500, "rx-9070", url="https://x/m")])  # -3,8%, nie nowe minimum? 2500<2600 tak
    r2 = alerting.find_alerts(conn2, WL, offers2, NOW, TS)[0].reasons
    assert not any("spadek" in r for r in r2) and any("minimum" in r for r in r2)


def test_threshold_alert_for_model_and_spec_slot(monkeypatch):
    conn = db.connect(":memory:")
    monkeypatch.setattr(WL.slots["gpu"].models[0], "max_price", 2500)
    monkeypatch.setattr(WL.slots["ssd"], "alert_below", 400)
    offers = current(conn, [mk("x", "gpu", 2450, "rx-9070", url="https://x/a"), mk("x", "ssd", 390, None, url="https://x/s")])
    reasons = {a.slot: a.reasons for a in alerting.find_alerts(conn, WL, offers, NOW, TS)}
    assert "poniżej Twojego progu" in reasons["gpu"][0] and "poniżej" in reasons["ssd"][0]


def test_suspicious_promo_does_not_trigger_drop_or_minimum_alerts():
    conn = db.connect(":memory:")
    seed_history(conn)
    offers = current(conn, [mk("x", "gpu", 2000, "rx-9070", url="https://x/p", price_before=3000, lowest_30d=2400)])
    assert alerting.find_alerts(conn, WL, offers, NOW, TS) == []


def test_dedup_same_price_24h():
    conn = db.connect(":memory:")
    seed_history(conn)
    offers = current(conn, [mk("x", "gpu", 2390, "rx-9070", url="https://x/new")])
    a = alerting.find_alerts(conn, WL, offers, NOW, TS)[0]
    db.record_alert(conn, TS, a.slot, a.group_key, "x", "https://x/new", 2390, "min")
    assert alerting.find_alerts(conn, WL, offers, NOW, TS) == []


def test_embed_content_unverified_code_and_omnibus():
    conn = db.connect(":memory:")
    o = mk("x-kom", "ram", 1500, params={"cl": 30, "speed_mts": 6000}, lowest_30d=1600, code="PEP5", code_source="pepper_unverified",
           price_with_code=1425, code_conditions="min. zamówienie 1000 zł", code_valid_until="2026-12-15", shipping=0.0)
    e = alerting.offer_embed(alerting.Alert("ram", "ram", "RAM", o, ["test"]))
    flat = " ".join(f["name"] + f["value"] for f in e["fields"])
    assert "CL30" in flat and "niezweryfikowany" in flat and "Omnibus" in flat and "2026-12-15" in flat
    assert e["url"] == o.url and "RAM" in e["title"]


def summary_setup(extra=()):
    conn = db.connect(":memory:")
    seed_history(conn, prices=(2600, 2600, 2600, 2600, 2600))
    offers = [o for o in catalog("x") if o.slot != "gpu"] + [mk("x", "gpu", 2300, "rx-9070", url="https://x/g")] + list(extra)
    builds = evaluate_all(offers, WL)
    for o in offers:
        o.ts = TS
    db.save_offers(conn, offers)
    return conn, db.current_offers(conn, NOW, 1), builds


def all_text(emb):
    return " ".join(e.get("title", "") + " " + e.get("description", "") + " " + e.get("footer", {}).get("text", "") for e in emb)


def test_summary_shows_only_complete_variants_within_limit_with_links():
    conn, offers, builds = summary_setup()
    emb = alerting.summary_embeds(conn, WL, offers, builds, NOW, TS, ["Komputronik/ssd: blocked"])
    text = all_text(emb)
    assert "Wariant A" in text and "niekompletny" not in text and "brak oferty" not in text        # B-K niekompletne: nie pokazujemy
    assert "Wariant B" not in text and "Wariant F" not in text
    variant = next(e for e in emb if e["title"].startswith("🥇"))
    assert "](https://x/g)" in variant["description"] and variant["description"].count("](https://") == 8      # link do każdej z 8 części
    assert "GPU" in variant["description"] and "Razem" in variant["description"] and variant["color"] == alerting.GREEN
    assert any("Tanieją" in e.get("description", "") for e in emb) and "Komputronik/ssd: blocked" in emb[-1]["footer"]["text"]


def test_summary_never_proposes_over_limit_and_caps_at_five(monkeypatch):
    conn, offers, builds = summary_setup()
    monkeypatch.setattr(WL, "budget_pln", 5000)                   # wszystko jest teraz ponad limit
    monkeypatch.setattr(WL, "budget_target_pln", 4500)
    emb = alerting.summary_embeds(conn, WL, offers, builds, NOW, TS)
    assert not any("Wariant" in e["title"] and e["title"][0] != "D" for e in emb[1:]) and "nie ma kompletnego zestawu" in emb[0]["description"] and "go nie proponuję" in emb[0]["description"]
    from gpubot.builds import top_builds
    monkeypatch.setattr(WL, "budget_pln", 8500)
    monkeypatch.setattr(WL, "budget_target_pln", 8000)
    assert len(top_builds(builds * 3, WL, 5)) <= 5


def test_summary_marks_manual_offer_and_estimated_shipping():
    man = mk("RTV Euro AGD (ręcznie)", "ram", 400, params={"type": "DDR5", "cl": 36, "manual_checked": "2026-12-01"}, url="https://euro/ram", shipping=None)
    man.source = "manual"
    conn, offers, builds = summary_setup([man])
    emb = alerting.summary_embeds(conn, WL, offers, builds, NOW, TS)
    desc = next(e for e in emb if e["title"].startswith("🥇"))["description"]
    assert "oferta ręczna" in desc and "sprawdzona 2026-12-01" in desc and "Koszt dostawy nieznany" in desc


# --- czas i terminy podsumowania ---------------------------------------------------------------------
def test_warsaw_time_cet_and_cest():
    assert alerting.warsaw(datetime(2026, 12, 1, 6, 0)).hour == 7          # zima: UTC+1
    assert alerting.warsaw(datetime(2026, 7, 1, 5, 0)).hour == 7           # lato: UTC+2
    assert alerting.warsaw(datetime(2026, 3, 29, 0, 30)).hour == 1         # przed zmianą czasu (1:00 UTC)
    assert alerting.warsaw(datetime(2026, 3, 29, 1, 30)).hour == 3


def test_summary_due_once_per_day_after_7():
    conn = db.connect(":memory:")
    assert not alerting.summary_due(conn, datetime(2026, 12, 1, 5, 0))     # 6:00 w Polsce
    assert alerting.summary_due(conn, datetime(2026, 12, 1, 6, 0))         # 7:00
    db.set_meta(conn, "last_summary_date", "2026-12-01")
    assert not alerting.summary_due(conn, datetime(2026, 12, 1, 10, 0))
    assert alerting.summary_due(conn, datetime(2026, 12, 2, 6, 0))


# --- Discord ------------------------------------------------------------------------------------------------
def test_chunking_by_count_and_size():
    small = [{"title": "t", "description": "x" * 10}] * 25
    assert [len(c) for c in discord.chunk(small)] == [10, 10, 5]
    big = [{"title": "t", "description": "x" * 3000}] * 4
    assert [len(c) for c in discord.chunk(big)] == [1, 1, 1, 1]


class R:
    def __init__(self, code=204, body=None):
        self.status_code, self._b = code, body or {}

    def json(self):
        return self._b


URL = "https://discord.com/api/webhooks/123456/abc-DEF_ghi"


def test_send_posts_each_chunk_and_never_leaks_url_on_error():
    calls = []
    n = discord.send([{"title": "a"}] * 12, url=URL, post=lambda u, json=None, timeout=None: calls.append(json) or R(), sleep=lambda s: None)
    assert n == 2 and len(calls[0]["embeds"]) == 10
    def boom(u, json=None, timeout=None):
        raise requests.ConnectionError(f"failed {u}")
    with pytest.raises(RuntimeError) as e:
        discord.send([{"title": "a"}], url=URL, post=boom, sleep=lambda s: None)
    assert "abc-DEF_ghi" not in str(e.value) and "123456" not in str(e.value)
    with pytest.raises(RuntimeError) as e2:
        discord.send([{"title": "a"}], url=URL, post=lambda *a, **k: R(400), sleep=lambda s: None)
    assert "abc-DEF_ghi" not in str(e2.value)


def test_send_retries_on_429_and_requires_webhook(monkeypatch):
    seq = [R(429, {"retry_after": 1}), R(204)]
    sleeps = []
    n = discord.send([{"title": "a"}], url=URL, post=lambda *a, **k: seq.pop(0), sleep=sleeps.append)
    assert n == 1 and any(s >= 1 for s in sleeps)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.chdir("/")
    with pytest.raises(RuntimeError):
        discord.send([{"title": "a"}])


def test_mask_removes_webhook():
    assert "abc-DEF_ghi" not in discord.mask(f"error calling {URL} now")


def test_dry_run_sends_nothing():
    assert discord.send([{"title": "a"}], dry_run=True, post=lambda *a, **k: 1 / 0) == 1


def test_process_alerts_dry_run_without_webhook(monkeypatch, capsys):
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.chdir("/")
    conn = db.connect(":memory:")
    seed_history(conn)
    current(conn, [mk("x", "gpu", 2390, "rx-9070", url="https://x/new")])
    sent = []
    res = alerting.process_alerts(conn, WL, None, NOW, TS, [], send=lambda *a, **k: sent.append(1) or 1)
    assert res["alerts"] == 1 and conn.execute("SELECT COUNT(*) FROM alerts_sent").fetchone()[0] == 0
    assert "brak DISCORD_WEBHOOK_URL" in capsys.readouterr().out


def test_process_alerts_sends_and_records_when_webhook_set(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", URL)
    conn = db.connect(":memory:")
    seed_history(conn)
    current(conn, [mk("x", "gpu", 2390, "rx-9070", url="https://x/new")])
    sent = []
    res = alerting.process_alerts(conn, WL, None, NOW, TS, [], send=lambda e, **k: sent.append(e) or 1)
    assert res["alerts"] == 1 and sent and conn.execute("SELECT COUNT(*) FROM alerts_sent").fetchone()[0] == 1
    assert res["summary"] is True and db.get_meta(conn, "last_summary_date") == "2026-12-01"


def test_messages_are_silent_by_default_and_never_mention_anyone(monkeypatch):
    monkeypatch.delenv("DISCORD_SILENT", raising=False)
    calls = []
    discord.send([{"title": "a"}], url=URL, post=lambda u, json=None, timeout=None: calls.append(json) or R(), sleep=lambda s: None)
    p = calls[0]
    assert p["flags"] == discord.SUPPRESS_NOTIFICATIONS == 4096                  # @silent: bez push
    assert p["allowed_mentions"] == {"parse": []}                                # żadnych pingów (@everyone/@here/role)


def test_silent_mode_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("DISCORD_SILENT", "0")
    calls = []
    discord.send([{"title": "a"}], url=URL, post=lambda u, json=None, timeout=None: calls.append(json) or R(), sleep=lambda s: None)
    assert "flags" not in calls[0] and calls[0]["allowed_mentions"] == {"parse": []}


# --- podsumowanie przy zmianie zestawów i limit alertów ----------------------------------------------------------
def test_summary_sent_again_when_best_builds_change_not_when_stable():
    conn, offers, builds = summary_setup()
    assert alerting.summary_changed(conn, builds, WL)                    # pierwszy raz
    db.set_meta(conn, "summary_sig", json.dumps(alerting.summary_signature(builds, WL)))
    assert not alerting.summary_changed(conn, builds, WL)                # bez zmian
    sig = alerting.summary_signature(builds, WL)
    db.set_meta(conn, "summary_sig", json.dumps([[sig[0][0], round(sig[0][1] * 1.04)]]))
    assert alerting.summary_changed(conn, builds, WL)                    # cena rekomendacji zmieniła się o >= 3%
    db.set_meta(conn, "summary_sig", json.dumps([[sig[0][0], round(sig[0][1] * 1.01)]]))
    assert not alerting.summary_changed(conn, builds, WL)                # 1%: ignorujemy
    db.set_meta(conn, "summary_sig", json.dumps([["Z", sig[0][1]]]))
    assert alerting.summary_changed(conn, builds, WL)                    # inny wariant na czele


def test_process_alerts_summary_first_then_capped_alerts_and_records_only_sent(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", URL)
    conn, offers, builds = summary_setup()
    many = [alerting.Alert("gpu", f"g{i}", f"GPU {i}", mk("x", "gpu", 1000 + i, "rx-9070", url=f"https://x/a{i}"), ["test"], None, None, float(i)) for i in range(12)]
    monkeypatch.setattr(alerting, "find_alerts", lambda *a, **k: many)
    sent = []
    res = alerting.process_alerts(conn, WL, None, NOW, TS, builds, send=lambda e, **k: sent.append(e) or 1, log=lambda s: None)
    embeds = sent[0]
    assert res["alerts"] == 8 and res["skipped_alerts"] == 4 and res["summary"] is True
    assert embeds[0]["title"].startswith("Dzienne podsumowanie") and "Pominięto 4" in embeds[-1]["footer"]["text"]
    assert conn.execute("SELECT COUNT(*) FROM alerts_sent").fetchone()[0] == 8
    assert db.get_meta(conn, "summary_sig") and db.get_meta(conn, "last_summary_date")
