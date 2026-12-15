"""Liczby po polsku (spacja tysięcy, przecinek dziesiętny) — wspólne dla WWW i API."""

from __future__ import annotations

from typing import Any

NBSP = "\u00a0"


def money(v: Any) -> str:
    if v is None:
        return "—"
    return f"{round(v):,}".replace(",", NBSP)


def num(v: Any, digits: int = 1) -> str:
    if v is None:
        return "—"
    s = f"{v:,.{digits}f}".replace(",", NBSP).replace(".", ",")
    return s.rstrip("0").rstrip(",") if digits and "," in s else s


def pct(v: Any) -> str:
    return "—" if v is None else f"{v:.2f}".replace(".", ",") + NBSP + "%"
