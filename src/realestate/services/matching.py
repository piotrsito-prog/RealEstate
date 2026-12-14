"""Dopasowanie ofert najmu do nieruchomości (RENT-03, GEO-02).

Oferty w promieniu `rental_match.radius_m`, metraż ±`area_tolerance_pct`, pokoje
±`rooms_tolerance`, liczące się do średniej (RENT-02), nieignorowane, z lokalizacją
`building`/`street` (decyzja 0007). Powiązania `auto`, które przestały pasować, są usuwane;
wykluczone (`excluded`) i ręczne (`manual`) zostają (RENT-05).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import GeoPrecision, Property, PropertyRental, Rental
from realestate.geo import haversine_m
from realestate.geo.distance import bbox

from .properties import effective_value
from .scan import rentals_for_average

MATCHABLE_PRECISION = (GeoPrecision.BUILDING, GeoPrecision.STREET)


@dataclass
class MatchStats:
    added: int = 0
    removed: int = 0
    kept: int = 0


def candidates(
    session: Session, cfg: AppConfig, lat: float, lon: float, now: datetime
) -> list[tuple[Rental, float]]:
    """Oferty w promieniu (filtr prostokątem w SQL, potem haversine) z odległością."""
    radius = cfg.rental_match.radius_m
    lat0, lat1, lon0, lon1 = bbox(lat, lon, radius)
    q = select(Rental).where(
        rentals_for_average(cfg, now),
        Rental.geo_precision.in_(MATCHABLE_PRECISION),
        Rental.lat.between(lat0, lat1),
        Rental.lon.between(lon0, lon1),
    )
    out = []
    for r in session.scalars(q):
        d = haversine_m(lat, lon, r.lat, r.lon)
        if d <= radius:
            out.append((r, d))
    return out


def fits(cfg: AppConfig, area: float | None, rooms: int | None, r: Rental) -> bool:
    m = cfg.rental_match
    area_ok = area is None or (
        r.area_m2 is not None and abs(r.area_m2 - area) <= area * m.area_tolerance_pct / 100
    )
    rooms_ok = rooms is None or r.rooms is None or abs(r.rooms - rooms) <= m.rooms_tolerance
    return area_ok and rooms_ok


def match_property(session: Session, cfg: AppConfig, prop: Property, now: datetime) -> MatchStats:
    stats = MatchStats()
    lat, lon = effective_value(prop, "lat"), effective_value(prop, "lon")
    matched: dict[int, float] = {}
    if lat is not None and lon is not None:  # GEO-02: bez lokalizacji — bez dopasowań
        area = effective_value(prop, "area_m2")
        rooms = effective_value(prop, "rooms")
        for r, d in candidates(session, cfg, float(lat), float(lon), now):
            if fits(cfg, area, rooms, r):
                matched[r.id] = d
    existing = {link.rental_id: link for link in prop.rental_links}
    for rid, d in matched.items():
        link = existing.get(rid)
        if link is None:
            prop.rental_links.append(PropertyRental(rental_id=rid, distance_m=d, auto=True))
            stats.added += 1
        else:
            link.distance_m = d
            link.auto = True
            stats.kept += 1
    for rid, link in existing.items():
        if rid not in matched and link.auto and not link.manual and not link.excluded:
            prop.rental_links.remove(link)
            stats.removed += 1
        elif rid not in matched and link.auto:
            link.auto = False  # wykluczona/ręczna zostaje, ale już nie pasuje automatycznie
    session.flush()
    return stats


def rent_sample(session: Session, cfg: AppConfig, prop: Property, now: datetime) -> list[float]:
    """Ceny najmu (bez czynszu) dopasowanych, niewykluczonych ofert liczących się do średniej."""
    q = (
        select(Rental.rent)
        .join(PropertyRental, PropertyRental.rental_id == Rental.id)
        .where(
            PropertyRental.property_id == prop.id,
            PropertyRental.excluded.is_(False),
            rentals_for_average(cfg, now),
            Rental.rent.is_not(None),
        )
    )
    return [float(x) for x in session.scalars(q)]
