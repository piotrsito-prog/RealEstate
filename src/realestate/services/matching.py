"""Dopasowanie ofert najmu do nieruchomości (RENT-03, GEO-02).

Oferty w promieniu stopniowanym (`rental_match.radius_steps_m`, na końcu `radius_m`): bierzemy
najmniejszy krok, w którym jest co najmniej `step_min_samples` pasujących, niewykluczonych
ofert — dalsze nie wchodzą do próby, gdy bliżej jest ich dość. Metraż ±`area_tolerance_pct`, pokoje
±`rooms_tolerance`, liczące się do średniej (RENT-02), nieignorowane, z lokalizacją
`building`/`street` (decyzja 0007). Powiązania `auto`, które przestały pasować, są usuwane;
wykluczone (`excluded`) i ręczne (`manual`) zostają (RENT-05).

Wariant „po podziale” (RENT-06): docelowy metraż = połowa, pokoje bez znaczenia, osobne
powiązania (`property_rental_split`) — wykluczenia i ręczne dodania niezależne od „całego”.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import GeoPrecision, Property, PropertyRental, PropertyRentalSplit, Rental
from realestate.geo import haversine_m
from realestate.geo.distance import bbox

from .properties import effective_value
from .scan import rentals_for_average

MATCHABLE_PRECISION = (GeoPrecision.BUILDING, GeoPrecision.STREET)

Variant = Literal["whole", "split"]
VARIANTS: tuple[str, ...] = ("whole", "split")


def link_class(variant: Variant) -> type[PropertyRental] | type[PropertyRentalSplit]:
    return PropertyRentalSplit if variant == "split" else PropertyRental


def links_of(prop: Property, variant: Variant) -> list:
    """Powiązania nieruchomości z ofertami najmu w wariancie (lista relacji ORM)."""
    return prop.split_rental_links if variant == "split" else prop.rental_links


def split_applies(cfg: AppConfig, prop: Property) -> bool:
    """RENT-06: wariant podziału dla mieszkań o metrażu > split.rent_min_area_m2."""
    area = effective_value(prop, "area_m2")
    return area is not None and float(area) > cfg.split.rent_min_area_m2


def target(prop: Property, variant: Variant) -> tuple[float | None, int | None]:
    """(metraż, pokoje) do dopasowania: „split” — połowa metrażu, pokoje dowolne."""
    area, rooms = effective_value(prop, "area_m2"), effective_value(prop, "rooms")
    if variant == "split":
        return (None if area is None else float(area) / 2), None
    return area, rooms


@dataclass
class MatchStats:
    added: int = 0
    removed: int = 0
    kept: int = 0
    radius_m: int | None = None  # użyty krok promienia (None — brak lokalizacji)


def radius_steps(cfg: AppConfig) -> list[int]:
    m = cfg.rental_match
    return [*sorted({s for s in m.radius_steps_m if s < m.radius_m}), m.radius_m]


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


def match_property(session: Session, cfg: AppConfig, prop: Property, now: datetime,
                   variant: Variant = "whole") -> MatchStats:  # fmt: skip
    stats = MatchStats()
    lat, lon = effective_value(prop, "lat"), effective_value(prop, "lon")
    matched: dict[int, float] = {}
    links = links_of(prop, variant)
    cls = link_class(variant)
    existing = {link.rental_id: link for link in links}
    applies = variant == "whole" or split_applies(cfg, prop)
    if lat is not None and lon is not None and applies:  # GEO-02: bez lokalizacji — bez dopasowań
        area, rooms = target(prop, variant)
        fitting = {
            r.id: d
            for r, d in candidates(session, cfg, float(lat), float(lon), now)
            if fits(cfg, area, rooms, r)
        }
        excluded = {rid for rid, link in existing.items() if link.excluded}
        need = cfg.rental_match.step_min_samples
        for step in radius_steps(cfg):
            stats.radius_m = step
            matched = {rid: d for rid, d in fitting.items() if d <= step}
            if sum(1 for rid in matched if rid not in excluded) >= need:
                break
    for rid, d in matched.items():
        link = existing.get(rid)
        if link is None:
            links.append(cls(rental_id=rid, distance_m=d, auto=True))
            stats.added += 1
        else:
            link.distance_m = d
            link.auto = True
            stats.kept += 1
    for rid, link in existing.items():
        if rid not in matched and link.auto and not link.manual and not link.excluded:
            links.remove(link)
            stats.removed += 1
        elif rid not in matched and link.auto:
            link.auto = False  # wykluczona/ręczna zostaje, ale już nie pasuje automatycznie
    session.flush()
    return stats


@dataclass(frozen=True)
class RentRow:
    """Oferta najmu w próbie: cena najmu, czynsz z ogłoszenia i metraż (CALC-02, RENT-04)."""

    rental_id: int
    rent: float
    admin_fee: float | None
    area_m2: float | None


def rent_rows(session: Session, cfg: AppConfig, prop: Property, now: datetime,
              variant: Variant = "whole") -> list[RentRow]:  # fmt: skip
    """Dopasowane, niewykluczone oferty najmu liczące się do średniej (z ceną najmu)."""
    cls = link_class(variant)
    q = (
        select(Rental.id, Rental.rent, Rental.admin_fee, Rental.area_m2)
        .join(cls, cls.rental_id == Rental.id)
        .where(
            cls.property_id == prop.id,
            cls.excluded.is_(False),
            rentals_for_average(cfg, now),
            Rental.rent.is_not(None),
        )
    )
    return [
        RentRow(rid, float(rent), _opt(fee), _opt(area))
        for rid, rent, fee, area in session.execute(q)
    ]


def _opt(x: float | None) -> float | None:
    return None if x is None else float(x)


def rent_sample(session: Session, cfg: AppConfig, prop: Property, now: datetime,
                variant: Variant = "whole") -> list[float]:  # fmt: skip
    """Ceny najmu (bez czynszu) dopasowanych, niewykluczonych ofert liczących się do średniej."""
    return [r.rent for r in rent_rows(session, cfg, prop, now, variant)]
