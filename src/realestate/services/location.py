"""Lokalizacja poprawiana na mapie (GEO-03, WEB-16).

Współrzędne z mapy = nadpisania `lat` i `lon` (DATA-02) — lokalizacja ręczna (GEO-02), bez
ponownego geokodowania. Przywrócenie usuwa oba nadpisania: wracają współrzędne z geokodowania
(kolumny `property.lat/lon`). Po każdej zmianie przeliczenie nieruchomości (dopasowanie najmu,
RCN, analiza — CALC-08).
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Property

from .properties import clear_override, has_override, set_override
from .recalc import RecalcResult, recalc

log = logging.getLogger(__name__)

# Obszar akceptowanych współrzędnych: Warszawa ± 0,5° (ok. 55 km N-S, 35 km E-W) — chroni przed
# zamianą lat/lon i upuszczeniem znacznika w złym miejscu; powiaty ościenne mieszczą się.
CENTER = (52.2297, 21.0122)
MAX_DELTA_DEG = 0.5


class LocationError(ValueError):
    pass


def is_manual(prop: Property) -> bool:
    return has_override(prop, "lat") and has_override(prop, "lon")


def validate(lat: float, lon: float) -> None:
    if abs(lat - CENTER[0]) > MAX_DELTA_DEG or abs(lon - CENTER[1]) > MAX_DELTA_DEG:
        raise LocationError(
            f"Współrzędne {lat:.6f}, {lon:.6f} poza obszarem Warszawy i okolic "
            f"(±{MAX_DELTA_DEG}° od centrum)"
        )


def set_location(
    session: Session, cfg: AppConfig, prop: Property, lat: float, lon: float,
    now: datetime | None = None,
) -> RecalcResult:  # fmt: skip
    """Zapisz lokalizację ręczną i przelicz."""
    now = now or utcnow()
    lat, lon = round(float(lat), 6), round(float(lon), 6)
    validate(lat, lon)
    set_override(session, prop, "lat", lat)
    set_override(session, prop, "lon", lon)
    prop.geocoded_at = now  # GEO-02: lokalizacja ręczna — bez ponownego geokodowania
    session.commit()
    log.info("lokalizacja ręczna nieruchomości %s: %s, %s", prop.id, lat, lon)
    return recalc(session, cfg, [prop.id], now, any_state=True)


def restore_location(
    session: Session, cfg: AppConfig, prop: Property, now: datetime | None = None
) -> RecalcResult:
    """Usuń lokalizację ręczną (wracają współrzędne z geokodowania) i przelicz."""
    now = now or utcnow()
    clear_override(session, prop, "lat")
    clear_override(session, prop, "lon")
    session.commit()
    log.info("lokalizacja nieruchomości %s przywrócona z geokodowania", prop.id)
    return recalc(session, cfg, [prop.id], now, any_state=True)
