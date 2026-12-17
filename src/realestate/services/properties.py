"""Nieruchomości: wartości efektywne z nadpisaniami (DATA-02) i bieżąca cena (DATA-01)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from realestate.db.models import Property, PropertyOverride, PropertyStatus

# Pola wejściowe analizy, które użytkownik może nadpisać ręcznie.
OVERRIDABLE_FIELDS: frozenset[str] = frozenset(
    {
        "title",
        "street",
        "building_no",
        "district",
        "city",
        "lat",
        "lon",
        "area_m2",
        "rooms",
        "floor",
        "floors_total",
        "market",
        "renovation",
        "furnished",
        "heating",
        "share_pct",
        "auction",
        "broker",
        "broker_fee_pct",
        "monthly_admin_fee",
        "key_money",
        "utilities_desc",
        # wartości liczone, które także można nadpisać
        "price",
        "monthly_rent_estimate",
        "renovation_cost",  # CALC-10: kwota zamiast wyliczenia ze stawek
        "furnishing_cost",
        "split_potential",  # CALC-11: ręczna korekta oceny rzutu
        "split_adaptation_cost",  # CALC-12: koszt adaptacji do podziału
        # CALC-04, WEB-22: parametry kredytu tej nieruchomości (domyślnie loan.*)
        "loan_down_payment_pct",
        "loan_interest_pct",
        "loan_years",
        "loan_commission_pct",
    }
)

_MISSING = object()


def _check_field(field: str) -> None:
    if field not in OVERRIDABLE_FIELDS:
        raise ValueError(f"Pole {field!r} nie może być nadpisane")


def get_override(prop: Property, field: str) -> Any:
    for o in prop.overrides:
        if o.field == field:
            return o.value
    return _MISSING


def has_override(prop: Property, field: str) -> bool:
    return get_override(prop, field) is not _MISSING


def current_price(prop: Property) -> float | None:
    """Najniższa cena aktywnego ogłoszenia (DATA-01)."""
    prices = [lst.price for lst in prop.listings if lst.active and lst.price is not None]
    return min(prices) if prices else None


def effective_value(prop: Property, field: str) -> Any:
    """Nadpisanie ręczne, jeśli istnieje; w przeciwnym razie wartość ze skanu/LLM."""
    _check_field(field)
    ov = get_override(prop, field)
    if ov is not _MISSING:
        return ov
    if field == "price":
        return current_price(prop)
    return getattr(prop, field, None)


def set_override(session: Session, prop: Property, field: str, value: Any) -> None:
    _check_field(field)
    for o in prop.overrides:
        if o.field == field:
            o.value = value
            break
    else:
        prop.overrides.append(PropertyOverride(field=field, value=value))
    session.flush()


def clear_override(session: Session, prop: Property, field: str) -> None:
    _check_field(field)
    prop.overrides[:] = [o for o in prop.overrides if o.field != field]
    session.flush()


def has_location(prop: Property) -> bool:
    """Czy nieruchomość ma efektywne współrzędne (GEO-02)."""
    return effective_value(prop, "lat") is not None and effective_value(prop, "lon") is not None


def set_status(session: Session, prop: Property, status: PropertyStatus | str) -> None:
    """Status nadawany ręcznie (DATA-05); nie wpływa na analizę."""
    prop.status = PropertyStatus(status)
    session.flush()


def set_notes(session: Session, prop: Property, notes: str | None) -> None:
    prop.notes = (notes or "").strip() or None
    session.flush()
