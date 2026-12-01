"""SQLite: historia ofert, alerty, przebiegi, zestawy."""
from __future__ import annotations

import json
import sqlite3
import statistics
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from .models import Offer

SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  shop TEXT NOT NULL,
  slot TEXT NOT NULL,
  group_key TEXT NOT NULL,
  model_id TEXT,
  title TEXT NOT NULL,
  url TEXT NOT NULL,
  ean TEXT,
  in_stock INTEGER NOT NULL,
  match_status TEXT NOT NULL,
  reject_reason TEXT,
  params_json TEXT,
  price_list REAL NOT NULL,
  price_with_code REAL,
  code TEXT,
  code_conditions TEXT,
  code_valid_until TEXT,
  code_source TEXT,
  lowest_30d REAL,
  price_before REAL,
  shipping REAL,
  shipping_estimated INTEGER NOT NULL DEFAULT 0,
  price_best REAL,
  price_effective REAL,
  suspicious_promo INTEGER NOT NULL DEFAULT 0,
  source TEXT
);
CREATE INDEX IF NOT EXISTS ix_offers_shop_url_ts ON offers(shop, url, ts);
CREATE INDEX IF NOT EXISTS ix_offers_group_ts ON offers(group_key, ts);

CREATE TABLE IF NOT EXISTS alerts_sent (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  slot TEXT NOT NULL,
  group_key TEXT NOT NULL,
  shop TEXT NOT NULL,
  url TEXT NOT NULL,
  price_effective REAL NOT NULL,
  reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_alerts_url_ts ON alerts_sent(url, ts);

CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  shop TEXT NOT NULL,
  slot TEXT NOT NULL,
  status TEXT NOT NULL,          -- ok | blocked | robots | error | partial
  n_offers INTEGER NOT NULL DEFAULT 0,
  seconds REAL,
  note TEXT
);

CREATE TABLE IF NOT EXISTS coupons (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  shop TEXT NOT NULL,
  slot TEXT,
  model_id TEXT,
  code TEXT NOT NULL,
  title TEXT,
  url TEXT,
  percent INTEGER,
  amount INTEGER,
  min_order INTEGER,
  valid_until TEXT,
  verified INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS builds (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  build_id TEXT NOT NULL,
  total REAL,
  complete INTEGER NOT NULL,
  budget_diff REAL,
  basket_shop TEXT,
  basket_total REAL,
  parts_json TEXT NOT NULL,
  warnings_json TEXT NOT NULL
);
"""

_OFFER_COLS = [
    "ts", "shop", "slot", "group_key", "model_id", "title", "url", "ean", "in_stock", "match_status", "reject_reason",
    "params_json", "price_list", "price_with_code", "code", "code_conditions", "code_valid_until", "code_source",
    "lowest_30d", "price_before", "shipping", "shipping_estimated", "price_best", "price_effective",
    "suspicious_promo", "source",
]


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: str | Path = "data/prices.db") -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _row(o: Offer) -> tuple:
    vals = {
        "ts": o.ts, "shop": o.shop, "slot": o.slot, "group_key": o.group_key, "model_id": o.model_id,
        "title": o.title, "url": o.url, "ean": o.ean, "in_stock": int(o.in_stock), "match_status": o.match_status,
        "reject_reason": o.reject_reason, "params_json": json.dumps(o.params, ensure_ascii=False),
        "price_list": o.price_list, "price_with_code": o.price_with_code, "code": o.code,
        "code_conditions": o.code_conditions, "code_valid_until": o.code_valid_until, "code_source": o.code_source,
        "lowest_30d": o.lowest_30d, "price_before": o.price_before, "shipping": o.shipping,
        "shipping_estimated": int(o.shipping_estimated), "price_best": o.price_best,
        "price_effective": o.price_effective, "suspicious_promo": int(o.suspicious_promo), "source": o.source,
    }
    return tuple(vals[c] for c in _OFFER_COLS)


def from_row(r: sqlite3.Row) -> Offer:
    return Offer(
        shop=r["shop"], slot=r["slot"], title=r["title"], url=r["url"], price_list=r["price_list"],
        in_stock=bool(r["in_stock"]), ts=r["ts"], model_id=r["model_id"], match_status=r["match_status"],
        reject_reason=r["reject_reason"] or "", params=json.loads(r["params_json"] or "{}"), ean=r["ean"],
        price_with_code=r["price_with_code"], code=r["code"], code_conditions=r["code_conditions"],
        code_valid_until=r["code_valid_until"], code_source=r["code_source"], lowest_30d=r["lowest_30d"],
        price_before=r["price_before"], shipping=r["shipping"], source=r["source"] or "jsonld",
        price_best=r["price_best"], price_effective=r["price_effective"],
        shipping_estimated=bool(r["shipping_estimated"]), suspicious_promo=bool(r["suspicious_promo"]),
    )


def select_to_store(offers: list[Offer], k: int) -> list[Offer]:
    """Do bazy: wszystkie 'review' + top-K najtańszych 'ok' na sklep x (model lub slot). 'rejected' nie zapisujemy."""
    groups: dict[tuple, list[Offer]] = defaultdict(list)
    keep: list[Offer] = []
    for o in offers:
        if o.match_status == "review":
            keep.append(o)
        elif o.match_status == "ok":
            groups[(o.shop, o.group_key)].append(o)
    for items in groups.values():
        items.sort(key=lambda x: (x.price_effective if x.price_effective is not None else x.price_list))
        keep.extend(items[:k])
    return keep


def save_offers(conn: sqlite3.Connection, offers: list[Offer], k: int = 5) -> int:
    rows = [_row(o) for o in select_to_store(offers, k)]
    conn.executemany(
        f"INSERT INTO offers ({','.join(_OFFER_COLS)}) VALUES ({','.join('?' * len(_OFFER_COLS))})", rows
    )
    conn.commit()
    return len(rows)


def record_run(conn, ts: str, shop: str, slot: str, status: str, n_offers: int = 0, seconds: float | None = None, note: str = "") -> None:
    conn.execute("INSERT INTO runs (ts, shop, slot, status, n_offers, seconds, note) VALUES (?,?,?,?,?,?,?)",
                 (ts, shop, slot, status, n_offers, seconds, note))
    conn.commit()


def current_offers(conn, now: datetime, max_age_h: float = 12, match_status: str | None = "ok") -> list[Offer]:
    """Najnowszy wiersz każdej oferty (sklep+url) nie starszy niż max_age_h."""
    cutoff = iso(now - timedelta(hours=max_age_h))
    q = ("SELECT * FROM offers o WHERE ts >= ? AND ts = "
         "(SELECT MAX(ts) FROM offers WHERE shop = o.shop AND url = o.url)")
    args: list = [cutoff]
    if match_status:
        q += " AND match_status = ?"
        args.append(match_status)
    return [from_row(r) for r in conn.execute(q, args)]


_VALID = "in_stock = 1 AND match_status = 'ok' AND price_effective IS NOT NULL AND suspicious_promo = 0"


def historic_min(conn, group_key: str, before_ts: str | None = None) -> float | None:
    q = f"SELECT MIN(price_effective) FROM offers WHERE group_key = ? AND {_VALID}"
    args: list = [group_key]
    if before_ts:
        q += " AND ts < ?"
        args.append(before_ts)
    return conn.execute(q, args).fetchone()[0]


def daily_mins(conn, group_key: str, now: datetime, days: int = 7, before_ts: str | None = None) -> list[float]:
    """Dzienne minima price_effective z ostatnich `days` dni (dla grupy); before_ts pomija bieżący przebieg."""
    since = iso(now - timedelta(days=days))
    q = f"SELECT substr(ts,1,10) d, MIN(price_effective) m FROM offers WHERE group_key = ? AND ts >= ? AND {_VALID}"
    args: list = [group_key, since]
    if before_ts:
        q += " AND ts < ?"
        args.append(before_ts)
    rows = conn.execute(q + " GROUP BY d", args).fetchall()
    return [r["m"] for r in rows]


def median_7d(conn, group_key: str, now: datetime, before_ts: str | None = None) -> float | None:
    mins = daily_mins(conn, group_key, now, 7, before_ts)
    return statistics.median(mins) if mins else None


def alert_sent_recently(conn, url: str, price_effective: float, now: datetime, hours: float = 24) -> bool:
    cutoff = iso(now - timedelta(hours=hours))
    return conn.execute("SELECT 1 FROM alerts_sent WHERE url = ? AND price_effective = ? AND ts >= ? LIMIT 1",
                        (url, price_effective, cutoff)).fetchone() is not None


def record_alert(conn, ts: str, slot: str, group_key: str, shop: str, url: str, price_effective: float, reason: str) -> None:
    conn.execute("INSERT INTO alerts_sent (ts, slot, group_key, shop, url, price_effective, reason) VALUES (?,?,?,?,?,?,?)",
                 (ts, slot, group_key, shop, url, price_effective, reason))
    conn.commit()


def save_build(conn, ts: str, result) -> None:
    parts = {s: (o.__dict__ if o else None) for s, o in result.parts.items()}
    conn.execute(
        "INSERT INTO builds (ts, build_id, total, complete, budget_diff, basket_shop, basket_total, parts_json, warnings_json) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (ts, result.id, result.total, int(result.complete), result.budget_diff,
         result.basket.shop if result.basket else None, result.basket.total if result.basket else None,
         json.dumps(parts, ensure_ascii=False, default=str), json.dumps(result.warnings + result.errors, ensure_ascii=False)),
    )
    conn.commit()


def save_coupons(conn, ts: str, coupons) -> int:
    conn.executemany(
        "INSERT INTO coupons (ts, shop, slot, model_id, code, title, url, percent, amount, min_order, valid_until, verified) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
        [(ts, c.shop, c.slot, c.model_id, c.code, c.title, c.url, c.percent, c.amount, c.min_order, c.valid_until) for c in coupons],
    )
    conn.commit()
    return len(coupons)


def get_meta(conn, key: str) -> str | None:
    r = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return r[0] if r else None


def set_meta(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    conn.commit()


def prune(conn, now: datetime, days: int = 180) -> int:
    """Usuwa wpisy starsze niż `days` dni (oferty, przebiegi, kody, alerty, zestawy), żeby baza nie puchła."""
    cutoff = iso(now - timedelta(days=days))
    n = 0
    for table in ("offers", "runs", "coupons", "alerts_sent", "builds"):
        n += conn.execute(f"DELETE FROM {table} WHERE ts < ?", (cutoff,)).rowcount
    conn.commit()
    return n
