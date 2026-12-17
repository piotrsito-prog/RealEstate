"""Formatowanie liczb i etykiet w szablonach (polskie separatory)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from realestate.numfmt import NBSP, money, num, pct
from realestate.services.listing_query import Criteria

__all__ = ["NBSP", "money", "num", "pct"]

FLAG_LABELS = {
    "new": "nowa",
    "opportunity": "okazja",
    "price_drop": "obniżka",
    "low_data": "mało danych",
    "assumption": "założenie",
    "no_location": "brak lokalizacji",
    "pending": "oczekuje na analizę",
    "queued": "w kolejce LLM",
    "share": "udział",
    "auction": "licytacja",
    "merge": "kandydat do scalenia",
    "split": "podział?",
}
STATUS_LABELS = {"new": "nowa", "watched": "obserwowana", "contact": "kontakt",
                 "rejected": "odrzucona"}  # fmt: skip
SOURCE_LABELS = {"offers": "oferty", "rcn": "RCN"}
RENTAL_STATE_LABELS = {"compared": "w porównaniu", "excluded": "wykluczona",
                       "fits": "pasuje", "other": "nie pasuje"}  # fmt: skip  # WEB-12


def dt(v: datetime | None) -> str:
    return "—" if v is None else v.strftime("%Y-%m-%d")


def criteria_query(c: Criteria, **changes: Any) -> str:
    """Kryteria → parametry adresu listy (tylko różne od domyślnych)."""
    d = c.model_dump(mode="json")
    d.update(changes)
    defaults = Criteria().model_dump(mode="json")
    out = {k: v for k, v in d.items() if v != defaults.get(k) and v not in (None, [], "")}
    if d.get("active") is None and defaults["active"] is not None:
        out["active"] = ""  # jawnie „wszystkie”
    return urlencode(out, doseq=True)


def size(v: Any) -> str:
    """Bajty → czytelny rozmiar."""
    if v is None:
        return "—"
    for unit in ("B", "kB", "MB", "GB"):
        if v < 1024 or unit == "GB":
            return f"{num(v, 0 if unit == 'B' else 1)}{NBSP}{unit}"
        v /= 1024
    return str(v)


def ts(v: str | None) -> str:
    """Czas ISO → „RRRR-MM-DD GG:MM”."""
    return "—" if not v else v.replace("T", " ")[:16]


FILTERS = {"money": money, "num": num, "pct": pct, "dt": dt, "size": size, "ts": ts}
