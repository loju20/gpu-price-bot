"""Minimalny parser robots.txt z obsługą wildcardów (* i $) w stylu Google.

urllib.robotparser nie rozumie '*' ani '$' w ścieżkach, a polskie sklepy ich używają.
Reguły: wybieramy grupę z najbardziej szczegółowym pasującym User-agent (inaczej '*'),
potem najdłuższa pasująca reguła wygrywa; remis => Allow.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class Rule:
    allow: bool
    pattern: str
    regex: re.Pattern = field(init=False, repr=False)

    def __post_init__(self) -> None:
        pat = re.escape(self.pattern).replace(r"\*", ".*")
        if pat.endswith(r"\$"):
            pat = pat[:-2] + "$"
        self.regex = re.compile(pat)

    def matches(self, path_query: str) -> bool:
        return bool(self.regex.match(path_query))


class Robots:
    def __init__(self, text: str | None, user_agent: str = "gpu-price-bot") -> None:
        self.rules: list[Rule] = []
        self.available = text is not None
        if text is None:
            return
        groups: list[tuple[list[str], list[Rule]]] = []
        agents: list[str] = []
        rules: list[Rule] = []
        in_rules = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (p.strip() for p in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:
                    groups.append((agents, rules))
                    agents, rules, in_rules = [], [], False
                agents.append(value.lower())
            elif key in ("allow", "disallow"):
                in_rules = True
                if value:  # puste Disallow = brak ograniczeń
                    rules.append(Rule(key == "allow", value))
        if agents:
            groups.append((agents, rules))

        ua = user_agent.lower()
        chosen: list[Rule] | None = None
        for ags, rs in groups:
            if any(a != "*" and a in ua for a in ags):
                chosen = rs
                break
        if chosen is None:
            star = [rs for ags, rs in groups if "*" in ags]
            chosen = [r for rs in star for r in rs]
        self.rules = chosen

    def allowed(self, url: str) -> bool:
        if not self.available:
            return True  # brak robots.txt => brak ograniczeń
        parts = urlsplit(url)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        best: Rule | None = None
        for r in self.rules:
            if r.matches(target):
                if best is None or len(r.pattern) > len(best.pattern) or (
                    len(r.pattern) == len(best.pattern) and r.allow
                ):
                    best = r
        return True if best is None else best.allow
