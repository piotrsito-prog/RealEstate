"""Edycja nieruchomości jako nadpisania ręczne + przeliczenie (WEB-05, DATA-02, GEO-02, CALC-08).

Wartość z formularza → typ pola; pusta wartość usuwa nadpisanie (wraca wartość ze skanu/LLM).
Zmiana adresu → ponowne geokodowanie (chyba że współrzędne wpisano ręcznie); wpisanie
współrzędnych = lokalizacja ręczna. Na końcu przeliczenie analizy nieruchomości.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import (
    Analysis,
    Heating,
    Market,
    Property,
    Renovation,
    SplitPotential,
)
from realestate.geo import GeocodeBudgetExceeded, Geocoder, GeocodeUnavailable

from .analyze import geocode_property
from .properties import (
    OVERRIDABLE_FIELDS,
    clear_override,
    current_price,
    effective_value,
    set_override,
)
from .recalc import RecalcResult, recalc

log = logging.getLogger(__name__)

FIELD_TYPES: dict[str, Any] = {
    "title": str, "street": str, "building_no": str, "district": str, "city": str,
    "lat": float, "lon": float, "area_m2": float, "rooms": int, "floor": int,
    "floors_total": int, "market": Market, "renovation": Renovation, "furnished": bool,
    "heating": Heating, "share_pct": float, "auction": bool,
    "broker": bool, "broker_fee_pct": float, "monthly_admin_fee": float, "key_money": float,
    "utilities_desc": str, "price": float, "monthly_rent_estimate": float,
    "renovation_cost": float, "furnishing_cost": float, "split_potential": SplitPotential,
    "split_adaptation_cost": float,
    "loan_down_payment_pct": float, "loan_interest_pct": float, "loan_years": int,
    "loan_commission_pct": float,
}  # fmt: skip
assert set(FIELD_TYPES) == OVERRIDABLE_FIELDS
ADDRESS_FIELDS = {"street", "building_no", "district", "city"}
# CALC-10: kwoty kosztów — bez nadpisania wartość bieżąca pochodzi z wyliczenia (analysis)
COST_FIELDS = ("renovation_cost", "furnishing_cost", "split_adaptation_cost")
# CALC-04, WEB-22: parametry kredytu — bez nadpisania wartość domyślna `loan.*` z konfiguracji
LOAN_FIELDS = ("loan_down_payment_pct", "loan_interest_pct", "loan_years", "loan_commission_pct")
LOAN_LIMITS = {"loan_down_payment_pct": (0, 100), "loan_interest_pct": (0, 30),
               "loan_years": (1, 50), "loan_commission_pct": (0, 10)}  # fmt: skip


def loan_default(cfg: AppConfig, name: str) -> float | int:
    """Domyślna wartość parametru kredytu z konfiguracji (`loan_years` → `loan.years`)."""
    return getattr(cfg.loan, name.removeprefix("loan_"))


_TRUE = {"true", "1", "tak", "t", "yes", "y", "on"}
_FALSE = {"false", "0", "nie", "n", "no", "off"}


class EditError(ValueError):
    pass


def parse_value(name: str, raw: Any) -> Any:
    """Wartość z formularza/API → typ pola. None = usuń nadpisanie."""
    if name not in FIELD_TYPES:
        raise EditError(f"Pole {name!r} nie może być edytowane")
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    t = FIELD_TYPES[name]
    s = raw.strip() if isinstance(raw, str) else raw
    try:
        if t is str:
            return str(s)
        if t is bool:
            if isinstance(s, bool):
                return s
            low = str(s).lower()
            if low in _TRUE:
                return True
            if low in _FALSE:
                return False
            raise ValueError(s)
        if t in (float, int):
            if isinstance(s, str):
                s = s.replace(" ", "").replace(" ", "").replace(",", ".")
            v = float(s)
            if t is int:
                if not v.is_integer():
                    raise ValueError(s)
                return int(v)
            return v
        return t(str(s)).value  # enum → wartość tekstowa (JSON)
    except (TypeError, ValueError) as e:
        raise EditError(f"{name}: niepoprawna wartość {raw!r}") from e


def _validate(name: str, v: Any) -> None:
    if v is None:
        return
    if (name == "lat" and not -90 <= v <= 90) or (name == "lon" and not -180 <= v <= 180):
        raise EditError(f"{name}: poza zakresem")
    if name == "share_pct" and not 0 < v <= 100:
        raise EditError("share_pct: udział musi być w zakresie (0, 100]")
    if name in ("area_m2", "price", "monthly_rent_estimate") and v <= 0:
        raise EditError(f"{name}: musi być > 0")
    non_negative = ("broker_fee_pct", "monthly_admin_fee", "key_money", "rooms", *COST_FIELDS)
    if name in non_negative and v < 0:
        raise EditError(f"{name}: nie może być ujemne")
    if name in LOAN_LIMITS:
        lo, hi = LOAN_LIMITS[name]
        if not lo <= v <= hi:
            raise EditError(f"{name}: poza zakresem {lo}–{hi}")


def _validate_admin_fee(cfg: AppConfig, prop: Property, parsed: dict[str, Any]) -> None:
    """CALC-02: czynsz powyżej `income.admin_fee_max_per_m2` × metraż to pomyłka."""
    fee = parsed.get("monthly_admin_fee")
    area = parsed.get("area_m2") or effective_value(prop, "area_m2")
    if fee and area and fee / float(area) > cfg.income.admin_fee_max_per_m2:
        limit = cfg.income.admin_fee_max_per_m2 * float(area)
        raise EditError(
            f"monthly_admin_fee: {fee:g} zł to ponad {cfg.income.admin_fee_max_per_m2:g} zł/m² "
            f"(maks. {limit:.0f} zł dla {float(area):g} m²)"
        )


@dataclass
class EditResult:
    changed: list[str] = field(default_factory=list)
    geocoded: bool = False
    warnings: list[str] = field(default_factory=list)
    recalc: RecalcResult | None = None


def apply_edits(
    session: Session,
    cfg: AppConfig,
    prop: Property,
    values: dict[str, Any],
    geocoder: Geocoder | None = None,
    now: datetime | None = None,
) -> EditResult:
    """Zapisz nadpisania (tylko zmienione pola), zlokalizuj, przelicz. Błąd → nic nie zapisane."""
    now = now or utcnow()
    parsed = {name: parse_value(name, raw) for name, raw in values.items()}
    for name, v in parsed.items():
        _validate(name, v)
    _validate_admin_fee(cfg, prop, parsed)
    res = EditResult()
    for name, v in parsed.items():
        # formularz jest wypełniony wartościami bieżącymi (WEB-05): niezmienione pole = bez zmian
        if v is None:
            if _has(prop, name):
                clear_override(session, prop, name)
                res.changed.append(name)
        elif v == _plain(effective_value(prop, name)):
            continue
        elif name in LOAN_FIELDS and v == loan_default(cfg, name):
            if _has(prop, name):  # wpisano wartość domyślną — wraca konfiguracja
                clear_override(session, prop, name)
                res.changed.append(name)
        elif (
            name in COST_FIELDS
            and not _has(prop, name)
            and _same_amount(v, computed_cost(session, prop, name))
        ):
            continue  # formularz z wyliczoną kwotą wysłany bez zmian
        elif _has(prop, name) and v == _plain(source_value(prop, name)):
            clear_override(session, prop, name)  # wpisano wartość ze skanu/LLM — wraca automat
            res.changed.append(name)
        else:
            set_override(session, prop, name, v)
            res.changed.append(name)
    changed = set(res.changed)
    manual_coords = _has(prop, "lat") and _has(prop, "lon")
    if changed & {"lat", "lon"} and manual_coords:
        prop.geocoded_at = now  # GEO-02: lokalizacja wpisana ręcznie
    elif changed & (ADDRESS_FIELDS | {"lat", "lon"}):
        prop.geocoded_at = None  # do ponownego geokodowania
        if geocoder is not None:
            try:
                geocode_property(session, geocoder, prop, now)
                res.geocoded = True
            except (GeocodeBudgetExceeded, GeocodeUnavailable) as e:
                res.warnings.append(f"geokodowanie: {e} — zostanie powtórzone w analyze")
    session.flush()
    if res.changed:
        log.info("edycja nieruchomości %s: %s", prop.id, ", ".join(res.changed))
    session.commit()
    res.recalc = recalc(session, cfg, [prop.id], now, any_state=True)
    return res


def _plain(v: Any) -> Any:
    return getattr(v, "value", v)


def source_value(prop: Property, name: str) -> Any:
    """Wartość ze skanu/LLM (bez nadpisania); dla ceny — najniższa cena aktywnego ogłoszenia."""
    if name == "price":
        return current_price(prop)
    if name in ("monthly_rent_estimate", *COST_FIELDS, *LOAN_FIELDS):
        return None  # tylko ręcznie (koszty bez nadpisania — wyliczenie, CALC-10)
    return getattr(prop, name, None)


def computed_cost(session: Session, prop: Property, name: str) -> float | None:
    """Kwota kosztu z bieżącej analizy (wyliczenie albo nadpisanie)."""
    a = session.scalar(select(Analysis).where(Analysis.property_id == prop.id))
    return None if a is None else getattr(a, name)


def _same_amount(v: float, cur: float | None) -> bool:
    return cur is not None and abs(v - round(cur)) < 0.5


def input_value(prop: Property, name: str, session: Session | None = None,
                cfg: AppConfig | None = None) -> str:  # fmt: skip
    """Wartość startowa pola formularza: bieżąca, w postaci, która wraca bez zmian (WEB-05).

    Koszty bez nadpisania (CALC-10): wyliczona kwota z analizy, w pełnych złotych.
    Parametry kredytu bez nadpisania (WEB-22): domyślne z konfiguracji."""
    if name in COST_FIELDS and not _has(prop, name):
        cur = computed_cost(session, prop, name) if session is not None else None
        return "" if cur is None else str(round(cur))
    v = _plain(effective_value(prop, name))
    if v is None and name in LOAN_FIELDS and cfg is not None:
        v = loan_default(cfg, name)
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return str(v)


def _has(prop: Property, name: str) -> bool:
    return any(o.field == name for o in prop.overrides)
