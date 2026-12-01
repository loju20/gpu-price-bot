"""Reguły alertów, embedy Discorda i podsumowanie dzienne (~7:00 czasu polskiego)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import db, discord
from .builds import BuildResult, cost, recommend, sort_builds
from .config import SLOTS, Shops, Watchlist
from .models import Offer
from .ranking import best

SLOT_PL = {"gpu": "GPU", "cpu": "CPU", "mb": "Płyta główna", "ram": "RAM", "ssd": "SSD", "psu": "Zasilacz",
           "cooler": "Chłodzenie CPU", "case": "Obudowa"}


def zl(v: float | None) -> str:
    return "-" if v is None else f"{v:,.2f}".replace(",", " ").replace(".", ",").replace(",00", "") + " zł"


@dataclass
class Alert:
    slot: str
    group_key: str
    label: str
    offer: Offer
    reasons: list[str] = field(default_factory=list)
    prev_min: float | None = None
    median7: float | None = None


def candidates(offers: list[Offer], wl: Watchlist) -> list[tuple[str, str, str, Offer, float | None]]:
    """Najlepsza oferta na model (gpu/cpu) i na slot (reszta) + próg alertu z watchlisty."""
    out = []
    for slot in SLOTS:
        cfg = wl.slots[slot]
        if cfg.mode == "model":
            for m in cfg.models:
                o = best(offers, wl, slot, model_id=m.id)
                if o:
                    out.append((slot, m.id, m.label, o, m.max_price))
        else:
            o = best(offers, wl, slot)
            if o:
                out.append((slot, slot, SLOT_PL[slot], o, cfg.alert_below))
    return out


def find_alerts(conn, wl: Watchlist, offers: list[Offer], now: datetime, ts: str) -> list[Alert]:
    alerts: list[Alert] = []
    drop = wl.settings["drop_alert_pct"]
    for slot, key, label, o, threshold in candidates(offers, wl):
        p = o.price_effective
        reasons: list[str] = []
        hist = db.historic_min(conn, key, before_ts=ts)
        med = db.median_7d(conn, key, now, before_ts=ts)
        if not o.suspicious_promo:
            if hist is not None and p < hist - 0.5:
                reasons.append(f"nowe historyczne minimum (poprzednie {zl(hist)})")
            if med and (med - p) / med * 100 >= drop:
                reasons.append(f"spadek {round((med - p) / med * 100, 1)}% względem mediany 7 dni ({zl(med)})")
        if threshold is not None and p <= threshold:
            reasons.append(f"poniżej Twojego progu {zl(threshold)}")
        if not reasons or db.alert_sent_recently(conn, o.url, p, now):
            continue
        alerts.append(Alert(slot, key, label, o, reasons, hist, med))
    return alerts


def offer_embed(a: Alert) -> dict:
    o = a.offer
    fields = [
        {"name": "Sklep", "value": o.shop, "inline": True},
        {"name": "Cena efektywna", "value": f"**{zl(o.price_effective)}**" + (" (dostawa nieznana)" if o.shipping_estimated else ""), "inline": True},
        {"name": "Cena katalogowa", "value": zl(o.price_list), "inline": True},
    ]
    if o.code and o.price_with_code:
        if o.code_source == "shop":
            val = f"{zl(o.price_with_code)}, kod `{o.code}`"
        else:
            val = f"~{zl(o.price_with_code)}, kod `{o.code}` (niezweryfikowany, z Pepper.pl; nie wliczony w cenę)"
        if o.code_conditions:
            val += f"\nWarunki: {o.code_conditions}"
        if o.code_valid_until:
            val += f"\nWażny do: {o.code_valid_until}"
        fields.append({"name": "Cena z kodem", "value": val[:1000], "inline": False})
    if o.lowest_30d:
        fields.append({"name": "Najniższa z 30 dni (Omnibus)", "value": zl(o.lowest_30d), "inline": True})
    ship = "nieznana" if o.shipping is None else ("0 zł (odbiór/darmowa)" if o.shipping == 0 else zl(o.shipping))
    fields.append({"name": "Najtańsza dostawa", "value": ship, "inline": True})
    p = o.params
    extra = []
    if p.get("cl"):
        extra.append(f"CL{p['cl']}")
    if p.get("speed_mts"):
        extra.append(f"{p['speed_mts']} MT/s")
    if p.get("watts"):
        extra.append(f"{p['watts']} W")
    if extra:
        fields.append({"name": "Parametry", "value": ", ".join(extra), "inline": True})
    if o.suspicious_promo:
        fields.append({"name": "⚠ Podejrzana promocja", "value": f"cena „przed” {zl(o.price_before)} vs Omnibus {zl(o.lowest_30d)}", "inline": False})
    return {
        "title": f"{SLOT_PL[a.slot]} {a.label}: {zl(o.price_effective)}"[:250],
        "url": o.url,
        "description": (o.title + "\n" + "; ".join(a.reasons))[:1500],
        "color": 0xE67E22 if o.suspicious_promo else 0x2ECC71,
        "fields": fields,
    }


# --- podsumowanie dzienne ----------------------------------------------------------------------
def _last_sunday(year: int, month: int) -> datetime:
    d = datetime(year, month, 31 if month in (3, 10) else 30)
    while d.weekday() != 6:
        d -= timedelta(days=1)
    return d


def warsaw(now_utc: datetime) -> datetime:
    """Czas polski (CET/CEST) bez zależności od bazy stref czasowych."""
    start = _last_sunday(now_utc.year, 3).replace(hour=1)
    end = _last_sunday(now_utc.year, 10).replace(hour=1)
    return now_utc + timedelta(hours=2 if start <= now_utc < end else 1)


def summary_due(conn, now_utc: datetime, hour: int = 7) -> bool:
    local = warsaw(now_utc)
    return local.hour >= hour and db.get_meta(conn, "last_summary_date") != local.date().isoformat()


def movers(conn, wl: Watchlist, offers: list[Offer], now: datetime, ts: str) -> list[tuple[str, float, float, float]]:
    """(etykieta, cena teraz, mediana 7 dni, zmiana %) dla grup z historią."""
    out = []
    for slot, key, label, o, _ in candidates(offers, wl):
        med = db.median_7d(conn, key, now, before_ts=ts)
        if med:
            out.append((f"{SLOT_PL[slot]} {label}" if slot in ("gpu", "cpu") else label, o.price_effective, med,
                        round((o.price_effective - med) / med * 100, 1)))
    return out


def summary_embeds(conn, wl: Watchlist, offers: list[Offer], builds: list[BuildResult], now: datetime, ts: str,
                   problems: list[str] | None = None) -> list[dict]:
    rec = recommend(builds, wl)
    builds = sort_builds(builds, wl)
    lines = [f"{'Wariant':<8}{'Suma części':>12} {'Do ' + str(int(wl.budget_pln)):>11}  {'Koszyk 1 sklep':>16}"]
    for r in builds:
        if r.budget_diff is None:
            diff = "niekompletny"
        else:
            diff = ("+" if r.budget_diff >= 0 else "-") + zl(abs(r.budget_diff))
        basket = f"{zl(r.basket.total)} ({r.basket.shop})" if r.basket else "-"
        lines.append(f"{r.id:<8}{zl(r.total):>12} {diff:>11}  {basket:>16}")
    desc = "```\n" + "\n".join(lines) + "\n```"
    if rec["in_target"]:
        desc += f"\n**Rekomendacja: wariant {rec['in_target']}** (najmocniejsze GPU w celu {zl(rec['target'])})."
    elif rec["in_budget"]:
        desc += f"\n**Rekomendacja: wariant {rec['in_budget']}** (powyżej celu {zl(rec['target'])}, ale w limicie {zl(wl.budget_pln)})."
    elif rec["pick"]:
        desc += f"\n**Nic nie mieści się w limicie {zl(wl.budget_pln)}.** Najbliżej: wariant {rec['pick']}, brakuje {zl(rec['closest_over_by'])}."
    desc += f"\nCel: **{zl(rec['target'])}**, limit: **{zl(wl.budget_pln)}**. „+” = mieści się w limicie, „-” = brakuje. Suma części liczy dostawę przy każdej części; koszyk w jednym sklepie liczy ją raz."
    embeds = [{"title": "Podsumowanie dzienne: koszt zestawów", "description": desc[:3800], "color": 0x3498DB}]
    for r in builds:
        parts = []
        for slot in SLOTS:
            o = r.parts.get(slot)
            if o:
                extra = f" CL{o.params['cl']}" if o.params.get("cl") else (f" {o.params['watts']} W" if o.params.get("watts") else "")
                parts.append(f"{SLOT_PL[slot]}: {zl(o.price_effective)} {o.shop}{extra}")
            else:
                parts.append(f"{SLOT_PL[slot]}: brak oferty")
        note = ("\n⚠ " + "; ".join(r.errors)) if r.errors else ""
        embeds.append({"title": f"Wariant {r.id}: {r.gpu} + {r.cpu}", "description": "\n".join(parts) + note, "color": 0x95A5A6})
    mv = sorted(movers(conn, wl, offers, now, ts), key=lambda x: x[3])
    down = [m for m in mv if m[3] <= -1][:3]
    up = [m for m in reversed(mv) if m[3] >= 1][:3]
    if down or up:
        fmt = lambda m: f"{m[0]}: {zl(m[1])} ({m[3]:+.1f}% vs mediana 7 dni {zl(m[2])})"
        embeds.append({"title": "Największe ruchy cen", "color": 0x1ABC9C, "description":
                       ("**Tanieją:**\n" + "\n".join(fmt(m) for m in down) if down else "") +
                       ("\n\n**Drożeją:**\n" + "\n".join(fmt(m) for m in up) if up else "")})
    n_review = sum(1 for o in offers if o.match_status == "review")
    foot = f"Do ręcznej weryfikacji: {n_review} ofert." + (f" Problemy: {'; '.join(problems)}" if problems else "")
    embeds[-1]["footer"] = {"text": foot[:1800]}
    return embeds


def latest_problems(conn, ts: str) -> list[str]:
    rows = conn.execute("SELECT shop, slot, status FROM runs WHERE ts = ? AND status NOT IN ('ok')", (ts,)).fetchall()
    return [f"{r['shop']}/{r['slot']}: {r['status']}" for r in rows][:12]


def process_alerts(conn, wl: Watchlist, shops: Shops, now: datetime, ts: str, builds: list[BuildResult],
                   dry_run: bool = False, send=discord.send, log=print) -> dict:
    offers = db.current_offers(conn, now, max_age_h=1)
    alerts = find_alerts(conn, wl, offers, now, ts)
    result = {"alerts": len(alerts), "summary": False}
    if alerts:
        log(f"Alerty: {len(alerts)}")
        send([offer_embed(a) for a in alerts], dry_run=dry_run or discord.webhook_url() is None)
        if not dry_run and discord.webhook_url():
            for a in alerts:
                db.record_alert(conn, ts, a.slot, a.group_key, a.offer.shop, a.offer.url, a.offer.price_effective, "; ".join(a.reasons))
        elif not discord.webhook_url():
            log("  (brak DISCORD_WEBHOOK_URL - alerty tylko wypisane, nie wysłane)")
            for a in alerts:
                log(f"  - {a.label} {a.offer.shop} {zl(a.offer.price_effective)}: {'; '.join(a.reasons)}")
    if summary_due(conn, now):
        embeds = summary_embeds(conn, wl, offers, builds, now, ts, latest_problems(conn, ts))
        if discord.webhook_url() and not dry_run:
            send(embeds)
            db.set_meta(conn, "last_summary_date", warsaw(now).date().isoformat())
            result["summary"] = True
        else:
            log("Podsumowanie dzienne gotowe (brak webhooka lub dry-run - nie wysłano).")
    return result
