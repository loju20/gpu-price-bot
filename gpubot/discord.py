"""Discord webhook: URL tylko ze zmiennej środowiskowej, nigdy w logach ani w repo."""
from __future__ import annotations

import os
import re
import time

import requests

ENV = "DISCORD_WEBHOOK_URL"
MAX_EMBEDS, MAX_CHARS = 10, 5500
WEBHOOK_RE = re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+")


SUPPRESS_NOTIFICATIONS = 1 << 12     # flaga wiadomości Discorda "@silent": bez powiadomień push i desktopowych
SILENT_ENV = "DISCORD_SILENT"


def is_silent() -> bool:
    """Domyślnie wiadomości są ciche (bez powiadomień push dla członków serwera). DISCORD_SILENT=0 wyłącza ten tryb."""
    return os.environ.get(SILENT_ENV, "1").strip().lower() not in ("0", "false", "nie", "no")


def mask(text: str) -> str:
    """Usuwa adres webhooka z dowolnego tekstu (logi, wyjątki)."""
    return WEBHOOK_RE.sub("https://discord.com/api/webhooks/***", str(text))


def webhook_url() -> str | None:
    """DISCORD_WEBHOOK_URL ze środowiska lub z pliku .env (bez wyświetlania)."""
    url = os.environ.get(ENV)
    if not url and os.path.exists(".env"):
        for line in open(".env", encoding="utf-8"):
            if line.strip().startswith(ENV + "="):
                url = line.split("=", 1)[1].strip().strip('"').strip("'")
    return url or None


def embed_size(e: dict) -> int:
    n = len(e.get("title", "")) + len(e.get("description", "")) + len(e.get("footer", {}).get("text", ""))
    for f in e.get("fields", []):
        n += len(f.get("name", "")) + len(f.get("value", ""))
    return n


def chunk(embeds: list[dict]) -> list[list[dict]]:
    """Dzieli embedy na wiadomości: <= 10 embedów i <= ~6000 znaków."""
    out: list[list[dict]] = []
    cur: list[dict] = []
    size = 0
    for e in embeds:
        s = embed_size(e)
        if cur and (len(cur) >= MAX_EMBEDS or size + s > MAX_CHARS):
            out.append(cur)
            cur, size = [], 0
        cur.append(e)
        size += s
    if cur:
        out.append(cur)
    return out


def send(embeds: list[dict], content: str = "", url: str | None = None, post=requests.post, sleep=time.sleep,
         dry_run: bool = False) -> int:
    """Wysyła embedy; zwraca liczbę wysłanych wiadomości. dry_run: nic nie wysyła."""
    messages = chunk(embeds) or ([[]] if content else [])
    if dry_run:
        return len(messages)
    url = url or webhook_url()
    if not url:
        raise RuntimeError(f"Brak {ENV} (ustaw zmienną środowiskową lub plik .env)")
    sent = 0
    for i, msg in enumerate(messages):
        payload = {"username": "gpu-price-bot", "embeds": msg, "allowed_mentions": {"parse": []}}   # nigdy nie pinguje nikogo
        if is_silent():
            payload["flags"] = SUPPRESS_NOTIFICATIONS
        if content and i == 0:
            payload["content"] = content
        for attempt in (1, 2, 3):
            try:
                r = post(url, json=payload, timeout=20)
            except requests.RequestException as e:
                raise RuntimeError(mask(f"Błąd wysyłki na Discord: {type(e).__name__}")) from None
            if r.status_code == 429 and attempt < 3:
                try:
                    wait = float(r.json().get("retry_after", 2))
                except Exception:  # noqa: BLE001
                    wait = 2.0
                sleep(min(wait, 30) + 0.5)
                continue
            if r.status_code >= 300:
                raise RuntimeError(mask(f"Discord odrzucił wiadomość: HTTP {r.status_code}"))
            break
        sent += 1
        sleep(0.5)
    return sent
