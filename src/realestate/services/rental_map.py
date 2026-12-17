"""Mapa ofert najmu wokół nieruchomości (WEB-12).

Oferty liczące się do średniej (RENT-02) w promieniu `rental_match.map_radius_m` z
lokalizacją `building`/`street`; oferty zlokalizowane tylko do dzielnicy są pominięte
(ich pinezka to środek dzielnicy) i tylko policzone. Stan oferty względem nieruchomości:
`compared` (w porównaniu), `excluded` (wykluczona), `fits` (pasuje metrażem i pokojami,
poza porównaniem), `other` (nie pasuje).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Analysis, Property, Rental
from realestate.geo import haversine_m
from realestate.geo.distance import bbox

from .calc import fee_rate, rental_fee_view
from .matching import MATCHABLE_PRECISION, Variant, fits, links_of, target
from .properties import effective_value, has_override
from .scan import rentals_for_average

RINGS_M = (1000, 2000, 3000)
STATE_ORDER = {"compared": 0, "excluded": 1, "fits": 2, "other": 3}


class NoLocation(ValueError):
    pass


def property_point(prop: Property) -> dict[str, Any]:
    """Nieruchomość na mapie: współrzędne efektywne i adres (wspólne dla map)."""
    lat, lon = effective_value(prop, "lat"), effective_value(prop, "lon")
    if lat is None or lon is None:
        raise NoLocation("Nieruchomość nie ma lokalizacji — uzupełnij adres lub współrzędne")
    street, no = effective_value(prop, "street"), effective_value(prop, "building_no")
    return {
        "id": prop.id, "lat": float(lat), "lon": float(lon),
        "area_m2": effective_value(prop, "area_m2"), "rooms": effective_value(prop, "rooms"),
        "address": " ".join(x for x in (street, no) if x) or (prop.title or f"#{prop.id}"),
        "district": effective_value(prop, "district"),
        "precision": "manual" if _manual(prop) else (
            _plain(prop.geo_precision) if prop.geo_precision else None
        ),
    }  # fmt: skip


def _manual(prop: Property) -> bool:
    """Lokalizacja ręczna (GEO-02, GEO-03): nadpisane obie współrzędne."""
    return has_override(prop, "lat") and has_override(prop, "lon")


WARSAW_CENTER = (52.2297, 21.0122)


def area_map(cfg: AppConfig, prop: Property) -> dict[str, Any]:
    """Mapa okolicy (WEB-14): mieszkanie, okręgi 500 m i 1 km, punkty z Overpass w przeglądarce.

    GEO-03: także bez lokalizacji (znacznik w centrum Warszawy do przeciągnięcia), z danymi do
    zmiany lokalizacji (`location`)."""
    try:
        point, located = property_point(prop), True
    except NoLocation:
        street, no = effective_value(prop, "street"), effective_value(prop, "building_no")
        point = {
            "id": prop.id, "lat": WARSAW_CENTER[0], "lon": WARSAW_CENTER[1],
            "area_m2": effective_value(prop, "area_m2"), "rooms": effective_value(prop, "rooms"),
            "address": " ".join(x for x in (street, no) if x) or (prop.title or f"#{prop.id}"),
            "district": effective_value(prop, "district"), "precision": None,
        }  # fmt: skip
        located = False
    geocoded = (
        {"lat": prop.lat, "lon": prop.lon, "precision": _plain(prop.geo_precision)}
        if prop.lat is not None and prop.lon is not None
        else None
    )
    return {
        "property": point,
        "rings_m": [500, 1000] if located else [],
        "poi_radius_m": cfg.map.poi_radius_m if located else None,
        "location": {
            "located": located,
            "manual": _manual(prop),
            "geocoded": geocoded,  # współrzędne z geokodowania (po przywróceniu)
            "api": f"/api/v1/properties/{prop.id}/location",
        },
    }


def _plain(v: Any) -> Any:
    return getattr(v, "value", v)


def rental_map(
    session: Session, cfg: AppConfig, prop: Property, now: datetime | None = None,
    variant: Variant = "whole",
) -> dict[str, Any]:  # fmt: skip
    """`variant="split"` — próba „po podziale” (RENT-06): metraż ok. połowy, pokoje dowolne."""
    now = now or utcnow()
    point = property_point(prop)
    lat, lon = point["lat"], point["lon"]
    radius = cfg.rental_match.map_radius_m
    area, rooms = target(prop, variant)
    links = {link.rental_id: link for link in links_of(prop, variant)}
    lat0, lat1, lon0, lon1 = bbox(lat, lon, radius)
    q = select(Rental).where(
        rentals_for_average(cfg, now),
        Rental.lat.between(lat0, lat1),
        Rental.lon.between(lon0, lon1),
    )
    a = session.scalar(
        select(Analysis).where(Analysis.property_id == prop.id).order_by(Analysis.id.desc())
    )
    # RENT-04: stawka zł/m² czynszu szacowanego dla ofert bez czynszu
    rate = fee_rate(cfg, a.inputs if a is not None else None)
    rentals, district_only = [], 0
    for r in session.scalars(q):
        d = haversine_m(lat, lon, r.lat, r.lon)
        if d > radius:
            continue
        if r.geo_precision not in MATCHABLE_PRECISION:
            district_only += 1
            continue
        link = links.get(r.id)
        ok = fits(cfg, area, rooms, r)
        if link is not None and link.excluded:
            state = "excluded"
        elif link is not None:
            state = "compared"
        else:
            state = "fits" if ok else "other"
        rentals.append({
            "id": r.id, "portal_id": r.portal_id, "url": r.url, "title": r.title,
            "street": " ".join(x for x in (r.street, r.building_no) if x) or None,
            "district": r.district, "rent": r.rent, "admin_fee": r.admin_fee,
            "area_m2": r.area_m2, "rooms": r.rooms, "lat": r.lat, "lon": r.lon,
            "distance_m": round(d), "precision": _plain(r.geo_precision), "active": r.active,
            "state": state, "fits": ok, "manual": bool(link and link.manual),
        } | rental_fee_view(r.rent, r.admin_fee, r.area_m2, area, rate, cfg))  # fmt: skip
    rentals.sort(key=lambda x: (STATE_ORDER[x["state"]], x["distance_m"]))
    inputs = (a.inputs or {}) if a is not None else {}
    if variant == "split":
        used = (inputs.get("split") or {}).get("radius_m")
        summary = None if a is None else {
            "monthly_rent": a.rent_split, "rent_sample_size": a.split_sample_size,
            "roi_pct": a.roi_split, "low_data": (a.split_sample_size or 0)
            < cfg.rental_match.min_samples,
        }  # fmt: skip
    else:
        used = inputs.get("rent_radius_m")
        summary = None if a is None else {
            "monthly_rent": a.monthly_rent, "rent_sample_size": a.rent_sample_size,
            "roi_pct": a.roi_pct, "low_data": a.low_data,
        }  # fmt: skip
    return {
        "variant": variant,
        "target_area_m2": area,
        "property": point,
        "rings_m": [x for x in RINGS_M if x < radius],
        "max_radius_m": radius,
        "poi_radius_m": cfg.map.poi_radius_m,
        "match_radius_m": used or cfg.rental_match.radius_m,
        "rentals": rentals,
        "district_only": district_only,
        "counts": {s: sum(1 for x in rentals if x["state"] == s) for s in STATE_ORDER},
        "analysis": summary,
    }  # fmt: skip
