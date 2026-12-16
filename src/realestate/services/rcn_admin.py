"""Ręczne zmiany próby RCN i dane sekcji RCN na szczegółach (RCN-04, RCN-05).

Wzór `rentals_admin.py`: wykluczenie / przywrócenie, dodanie transakcji spoza próby
automatycznej (ręczne), usunięcie z próby. Każda zmiana przelicza nieruchomość (CALC-08).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import Analysis, Property, PropertyRcn, RcnTransaction
from realestate.geo import haversine_m

from .properties import effective_value
from .rcn import is_new, last_sync_at
from .recalc import RecalcResult, recalc


class RcnAdminError(ValueError):
    pass


def _link(prop: Property, rcn_id: str) -> PropertyRcn:
    for link in prop.rcn_links:
        if link.rcn_id == rcn_id:
            return link
    raise RcnAdminError(f"Transakcja {rcn_id} nie jest w próbie nieruchomości {prop.id}")


def set_excluded(
    session: Session, cfg: AppConfig, prop: Property, rcn_id: str, excluded: bool,
    now: datetime | None = None,
) -> RecalcResult:  # fmt: skip
    """Wyklucz transakcję z próby / przywróć ją."""
    _link(prop, rcn_id).excluded = excluded
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)


def add(
    session: Session, cfg: AppConfig, prop: Property, rcn_ids: list[str],
    now: datetime | None = None,
) -> RecalcResult:  # fmt: skip
    """Dodaj transakcje do próby ręcznie (po ID albo z mapy); przywraca wykluczone."""
    plat, plon = effective_value(prop, "lat"), effective_value(prop, "lon")
    links = {link.rcn_id: link for link in prop.rcn_links}
    for rid in dict.fromkeys(x.strip() for x in rcn_ids if x and x.strip()):
        t = session.get(RcnTransaction, rid)
        if t is None:
            raise RcnAdminError(f"Brak transakcji RCN {rid}")
        if t.unit_price_m2 is None:
            raise RcnAdminError(f"Transakcja {rid} nie ma ustalonej ceny/m²")
        link = links.get(rid)
        if link is None:
            link = PropertyRcn(property_id=prop.id, rcn_id=rid, auto=False)
            prop.rcn_links.append(link)
            links[rid] = link
        link.manual, link.excluded = True, False
        if None not in (plat, plon, t.lat, t.lon):
            link.distance_m = haversine_m(float(plat), float(plon), t.lat, t.lon)
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)


def remove(
    session: Session, cfg: AppConfig, prop: Property, rcn_id: str, now: datetime | None = None
) -> RecalcResult:
    """Usuń z próby: dodana tylko ręcznie — powiązanie usuwane; automatyczna — wykluczona
    (inaczej wróciłaby przy następnym przeliczeniu)."""
    link = _link(prop, rcn_id)
    if link.manual and not link.auto:
        prop.rcn_links.remove(link)
    else:
        link.excluded, link.manual = True, False
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)


# --- prezentacja ----------------------------------------------------------------------


def address(t: RcnTransaction) -> str:
    street = " ".join(x for x in (t.street, t.building_no) if x)
    city = t.city if t.city and t.city.lower() != "warszawa" else None
    return ", ".join(x for x in (street, city) if x) or "—"


def link_state(link: PropertyRcn) -> str:
    if link.excluded:
        return "excluded"
    return "manual" if link.manual else "auto"


def transaction_dict(t: RcnTransaction, last_sync: datetime | None) -> dict[str, Any]:
    return {
        "rcn_id": t.id, "teryt": t.teryt,
        "deed_date": t.deed_date.isoformat() if t.deed_date else None,
        "address": address(t), "area_m2": t.area_m2, "rooms": t.rooms, "floor": t.floor,
        "price": t.unit_price_gross or t.price_gross, "unit_price_m2": t.unit_price_m2,
        "market": t.market.value if t.market else None, "share": t.share,
        "transaction_type": t.transaction_type, "lat": t.lat, "lon": t.lon,
        "precision": t.geo_precision.value if t.geo_precision else None,
        "is_new": is_new(t, last_sync),
        "first_fetched_at": t.first_fetched_at.isoformat() if t.first_fetched_at else None,
    }  # fmt: skip


STATE_ORDER = {"manual": 0, "auto": 0, "excluded": 1}


def sample_rows(session: Session, prop: Property) -> list[dict[str, Any]]:
    """Transakcje powiązane z nieruchomością (próba i wykluczone), najbliższe najpierw."""
    last = last_sync_at(session)
    rows = []
    for link in prop.rcn_links:
        d = transaction_dict(link.transaction, last)
        d.update(distance_m=link.distance_m, state=link_state(link), auto=link.auto,
                 manual=link.manual, excluded=link.excluded)  # fmt: skip
        rows.append(d)
    rows.sort(key=lambda r: (STATE_ORDER[r["state"]], r["distance_m"] is None,
                             r["distance_m"] or 0))  # fmt: skip
    return rows


def section(session: Session, cfg: AppConfig, prop: Property, a: Analysis | None) -> dict[str, Any]:
    """Sekcja RCN na szczegółach (RCN-04) — także w API szczegółów."""
    rows = sample_rows(session, prop)
    return {
        "median_m2": a.rcn_median_m2 if a else None,
        "discount_pct": a.discount_vs_rcn_pct if a else None,
        "radius_m": a.rcn_radius_m if a else None,
        "sample_size": a.rcn_sample_size if a else None,
        "is_opportunity": bool(a and a.is_opportunity_rcn),
        "min_samples": cfg.rcn.min_samples,
        "months": cfg.rcn.months,
        "radius_steps_m": cfg.rcn.radius_steps_m,
        "area_tolerance_pct": cfg.rcn.area_tolerance_pct,
        "last_sync_at": (last := last_sync_at(session)) and last.isoformat(),
        "transactions": rows,
        "new_count": sum(1 for r in rows if r["is_new"]),
    }
