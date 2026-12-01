"""Wczytywanie pliku .env (KLUCZ=wartość) do zmiennych środowiskowych. Istniejące zmienne mają pierwszeństwo."""
from __future__ import annotations

import os
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> list[str]:
    """Zwraca nazwy zmiennych, które ustawiono z pliku (bez wartości, żeby nie trafiły do logów)."""
    p = Path(path)
    if not p.is_file():
        return []
    loaded: list[str] = []
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded
