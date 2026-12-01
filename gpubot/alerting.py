"""Reguły alertów, embedy Discorda i podsumowanie dzienne (~7:00 czasu polskiego)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import db, discord
from .builds import BuildResult, cost, recommend, sort_builds, target_of, top_builds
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
    score: float = 0.0          # siła okazji (% poniżej poprzedniego minimum lub mediany) do sortowania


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
        score = max([(hist - p) / hist * 100 for _ in [0] if hist] + [(med - p) / med * 100 for _ in [0] if med] + [0.0])
        alerts.append(Alert(slot, key, label, o, reasons, hist, med, round(score, 1)))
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


SLOT_ICON = {"gpu": "🎮", "cpu": "🧠", "mb": "🧩", "ram": "💾", "psu": "🔌", "cooler": "❄️", "ssd": "💽", "case": "🖥️"}
MEDALS = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
GREEN, YELLOW, BLUE, GREY = 0x2ECC71, 0xF1C40F, 0x3498DB, 0x95A5A6


def _short(title: str, n: int = 62) -> str:
    t = title.replace("[", "(").replace("]", ")").strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def part_lines(r: BuildResult) -> str:
    """Każda część w dwóch linijkach: nazwa jako link do oferty, pod spodem sklep, parametry i cena."""
    out = []
    for slot in SLOTS:
        o = r.parts.get(slot)
        if not o:
            out.append(f"{SLOT_ICON[slot]} **{SLOT_PL[slot]}**: brak oferty")
            continue
        bits = [o.shop]
        if o.params.get("cl"):
            bits.append(f"CL{o.params['cl']}")
        if o.params.get("watts"):
            bits.append(f"{o.params['watts']} W")
        if o.params.get("tdp_w"):
            bits.append(f"TDP {o.params['tdp_w']} W")
        if o.source == "manual":
            bits.append("oferta ręczna")
        out.append(f"{SLOT_ICON[slot]} **{SLOT_PL[slot]}** [{_short(o.title)}]({o.url})\n　{' · '.join(bits)} · **{zl(o.price_effective)}**")
    return "\n".join(out)


def build_notes(r: BuildResult) -> list[str]:
    """Krótkie, istotne uwagi (max 3): oferta ręczna, niepotwierdzone parametry, szacowana dostawa."""
    notes: list[str] = []
    for slot in SLOTS:
        o = r.parts.get(slot)
        if not o:
            continue
        if o.source == "skapiec":
            notes.append(f"{SLOT_PL[slot]}: cena z porównywarki Skąpiec (może być lekko nieaktualna), sprawdź w sklepie")
        elif o.source == "manual":
            notes.append(f"{SLOT_PL[slot]}: oferta wpisana ręcznie (sprawdzona {o.params.get('manual_checked', '?')}), zweryfikuj cenę w sklepie")
        elif o.params.get("unverified"):
            notes.append(f"{SLOT_PL[slot]}: niepotwierdzone: {', '.join(o.params['unverified'])}")
    est = [SLOT_PL[s] for s in SLOTS if r.parts.get(s) and r.parts[s].shipping_estimated]
    if est:
        notes.append(f"Koszt dostawy nieznany dla: {', '.join(est)} (przyjęto 0 zł)")
    return notes[:3]


def summary_embeds(conn, wl: Watchlist, offers: list[Offer], builds: list[BuildResult], now: datetime, ts: str,
                   problems: list[str] | None = None) -> list[dict]:
    """Podsumowanie dzienne: tylko KOMPLETNE zestawy w limicie budżetu, max 5, każda część z linkiem do oferty."""
    top = top_builds(builds, wl, 5)
    names = {m.id: m.label for s in ("gpu", "cpu") for m in wl.slots[s].models}
    target = target_of(wl)
    local = warsaw(now)
    if top:
        lines = []
        for i, r in enumerate(top):
            c = round(cost(r))
            state = f"✅ w celu, zostaje {zl(round(target - c))}" if c <= target else f"🟡 powyżej celu o {zl(c - target)}, w limicie"
            lines.append(f"{MEDALS[i]} **Wariant {r.id}**: {names.get(r.gpu, r.gpu)} + {names.get(r.cpu, r.cpu)}\n　**{zl(c)}** · {state}")
        head = (f"**Rekomendacja: wariant {top[0].id}**\nCel **{zl(target)}**, limit **{zl(wl.budget_pln)}**. Pokazuję tylko kompletne zestawy w limicie "
                f"(maks. 5, od najmocniejszej karty graficznej).\n\n" + "\n".join(lines))
        head_color = GREEN if cost(top[0]) <= target else YELLOW
    else:
        ok = [r for r in builds if r.complete and not r.errors]
        closest = min(ok, key=cost, default=None)
        head = f"Dziś **nie ma kompletnego zestawu w limicie {zl(wl.budget_pln)}**."
        if closest:
            head += f"\nNajtańszy kompletny to wariant {closest.id} za {zl(cost(closest))} (ponad limit o {zl(cost(closest) - wl.budget_pln)}), więc go nie proponuję."
        head_color = GREY
    embeds: list[dict] = [{"title": f"Dzienne podsumowanie: najlepsze zestawy ({local.strftime('%d.%m.%Y')})",
                           "description": head[:4000], "color": head_color}]
    for i, r in enumerate(top):
        c = round(cost(r))
        which = "koszyk w jednym sklepie" if r.basket and r.basket.total < r.total else "suma najtańszych części"
        desc = part_lines(r) + f"\n\n**Razem: {zl(c)}** ({which})"
        if r.basket:
            desc += f"\nWszystko w jednym sklepie ({r.basket.shop}): {zl(round(r.basket.total))}"
        notes = build_notes(r)
        if notes:
            desc += "\n⚠️ " + "\n⚠️ ".join(notes)
        embeds.append({"title": f"{MEDALS[i]} Wariant {r.id}: {names.get(r.gpu, r.gpu)} + {names.get(r.cpu, r.cpu)}",
                       "description": desc[:4000], "color": GREEN if c <= target else YELLOW,
                       "footer": {"text": f"Zasilacz min. {r.min_psu_watts} W · chłodzenie min. {r.min_cooler_tdp} W TDP"}})
    mv = sorted(movers(conn, wl, offers, now, ts), key=lambda x: x[3])
    down = [m for m in mv if m[3] <= -1][:3]
    up = [m for m in reversed(mv) if m[3] >= 1][:3]
    n_review = sum(1 for o in offers if o.match_status == "review")
    tail = []
    if down or up:
        fmt = lambda m: f"{m[0]}: **{zl(m[1])}** ({m[3]:+.1f}% vs mediana 7 dni)"
        if down:
            tail.append("📉 **Tanieją:**\n" + "\n".join(fmt(m) for m in down))
        if up:
            tail.append("📈 **Drożeją:**\n" + "\n".join(fmt(m) for m in up))
    foot = f"Do ręcznej weryfikacji: {n_review} ofert." + (f" Problemy ze sklepami: {'; '.join(problems)}" if problems else "")
    if tail:
        embeds.append({"title": "Największe ruchy cen", "description": "\n\n".join(tail)[:3500], "color": BLUE, "footer": {"text": foot[:1800]}})
    else:
        embeds[-1].setdefault("footer", {"text": ""})
        embeds[-1]["footer"]["text"] = (embeds[-1]["footer"]["text"] + " · " + foot)[:1800]
    return embeds


def latest_problems(conn, ts: str) -> list[str]:
    rows = conn.execute("SELECT shop, slot, status FROM runs WHERE ts = ? AND status NOT IN ('ok')", (ts,)).fetchall()
    return [f"{r['shop']}/{r['slot']}: {r['status']}" for r in rows][:12]


MAX_ALERTS_PER_RUN = 8
SUMMARY_CHANGE_PCT = 3.0


def summary_signature(builds: list[BuildResult], wl: Watchlist) -> list[list]:
    return [[r.id, round(cost(r))] for r in top_builds(builds, wl, 5)]


def summary_changed(conn, builds: list[BuildResult], wl: Watchlist) -> bool:
    """Czy najlepsze zestawy zmieniły się od ostatniego podsumowania: inna trójka na czele albo cena rekomendacji o >= 3%."""
    sig = summary_signature(builds, wl)
    raw = db.get_meta(conn, "summary_sig")
    prev = json.loads(raw) if raw else None
    if prev is None:
        return bool(sig)
    if [x[0] for x in prev[:3]] != [x[0] for x in sig[:3]]:
        return True
    return bool(sig and prev and abs(sig[0][1] - prev[0][1]) >= prev[0][1] * SUMMARY_CHANGE_PCT / 100)


def process_alerts(conn, wl: Watchlist, shops: Shops, now: datetime, ts: str, builds: list[BuildResult],
                   dry_run: bool = False, send=discord.send, log=print) -> dict:
    """Wysyła (cicho): podsumowanie zestawów (raz dziennie po 7:00 oraz gdy najlepsze zestawy się zmienią), potem alerty (max 8)."""
    offers = db.current_offers(conn, now, max_age_h=1)
    alerts = sorted(find_alerts(conn, wl, offers, now, ts), key=lambda a: -a.score)
    skipped = max(0, len(alerts) - MAX_ALERTS_PER_RUN)
    alerts = alerts[:MAX_ALERTS_PER_RUN]
    result = {"alerts": len(alerts), "skipped_alerts": skipped, "summary": False}
    live = bool(discord.webhook_url()) and not dry_run
    due, changed = summary_due(conn, now), summary_changed(conn, builds, wl)
    embeds: list[dict] = []
    if due or changed:
        embeds += summary_embeds(conn, wl, offers, builds, now, ts, latest_problems(conn, ts))
        log(f"Podsumowanie zestawów gotowe ({'termin dzienny' if due else 'zmiana najlepszych zestawów'}).")
    if alerts:
        log(f"Alerty: {len(alerts)}" + (f" (pominięto {skipped} słabszych)" if skipped else ""))
        embeds += [offer_embed(a) for a in alerts]
        if skipped:
            embeds[-1].setdefault("footer", {"text": ""})
            embeds[-1]["footer"]["text"] = (embeds[-1]["footer"]["text"] + f" Pominięto {skipped} słabszych alertów.").strip()
    if embeds:
        send(embeds, dry_run=not live)
    if live:
        if due or changed:
            db.set_meta(conn, "last_summary_date", warsaw(now).date().isoformat())
            db.set_meta(conn, "summary_sig", json.dumps(summary_signature(builds, wl)))
            result["summary"] = True
        for a in alerts:
            db.record_alert(conn, ts, a.slot, a.group_key, a.offer.shop, a.offer.url, a.offer.price_effective, "; ".join(a.reasons))
    elif embeds:
        log("  (brak DISCORD_WEBHOOK_URL albo dry-run: wiadomości tylko przygotowane, nie wysłane)")
        for a in alerts:
            log(f"  - {a.label} {a.offer.shop} {zl(a.offer.price_effective)}: {'; '.join(a.reasons)}")
    return result
