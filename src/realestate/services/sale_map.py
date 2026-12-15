"""Mapa próby rabatu (WEB-15, CALC-09): oferty sprzedaży wokół nieruchomości.

Aktywne nieruchomości z ceną, metrażem i lokalizacją w promieniu `rental_match.map_radius_m`
(wspólny promień map). Stan oferty względem próby bieżącej analizy:
`sample` (w próbie — automatycznie lub ręcznie), `excluded` (usunięta z próby),
`candidate` (ten sam rynek, poza próbą), `other` (inny rynek). Udziały (< 100 %) i oferty bez
ceny nie są pokazywane — nie mogą być w próbie (CALC-06, DATA-10).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from realestate.config import AppConfig
from realestate.db.models import Analysis, Property
from realestate.geo import haversine_m

from .properties import current_price, effective_value
from .recalc import _market_key, offer_price_m2
from .rental_map import RINGS_M, property_point

STATE_ORDER = {"sample": 0, "excluded": 1, "candidate": 2, "other": 3}


def _str(v: Any) -> str | None:
    return None if v is None else str(getattr(v, "value", v))


def sale_map(session: Session, cfg: AppConfig, prop: Property) -> dict[str, Any]:
    point = property_point(prop)
    lat, lon = point["lat"], point["lon"]
    radius = cfg.rental_match.map_radius_m
    a = session.scalar(
        select(Analysis).where(Analysis.property_id == prop.id).order_by(Analysis.id.desc())
    )
    sample = set((a.inputs or {}).get("offers_sample", [])) if a is not None else set()
    excluded = {c.other_property_id for c in prop.comparables if c.excluded}
    manual = {c.other_property_id for c in prop.comparables if c.manual and not c.excluded}
    market = _market_key(effective_value(prop, "market"))
    q = (
        select(Property)
        .where(Property.active.is_(True), Property.id != prop.id)
        .options(selectinload(Property.overrides), selectinload(Property.listings))
    )
    offers = []
    for p in session.scalars(q):
        plat, plon = effective_value(p, "lat"), effective_value(p, "lon")
        m2 = offer_price_m2(p)
        if plat is None or plon is None or m2 is None:
            continue
        d = haversine_m(lat, lon, float(plat), float(plon))
        if d > radius and p.id not in sample:
            continue
        p_market = _market_key(effective_value(p, "market"))
        if p.id in sample:
            state = "sample"
        elif p.id in excluded:
            state = "excluded"
        elif p_market == market:
            state = "candidate"
        else:
            state = "other"
        street, no = effective_value(p, "street"), effective_value(p, "building_no")
        lst = min((x for x in p.listings if x.active), key=lambda x: x.price or 0, default=None)
        offers.append({
            "id": p.id, "lat": float(plat), "lon": float(plon), "distance_m": round(d),
            "address": " ".join(x for x in (street, no) if x) or (p.title or f"#{p.id}"),
            "district": effective_value(p, "district"), "market": p_market,
            "area_m2": effective_value(p, "area_m2"), "price": current_price(p),
            "price_m2": m2, "state": state, "manual": p.id in manual,
            "url": lst.url if lst else None,
        })  # fmt: skip
    offers.sort(key=lambda x: (STATE_ORDER[x["state"]], x["distance_m"]))
    return {
        "property": point | {"market": market},
        "rings_m": [x for x in RINGS_M if x < radius],
        "max_radius_m": radius,
        "poi_radius_m": cfg.map.poi_radius_m,
        "offers": offers,
        "counts": {s: sum(1 for x in offers if x["state"] == s) for s in STATE_ORDER},
        "analysis": None
        if a is None
        else {
            "price_m2": a.price_m2,
            "offers_median_m2": (a.inputs or {}).get("offers_median_m2"),
            "offers_sample_size": a.offers_sample_size,
            "discount_vs_offers_pct": a.discount_vs_offers_pct,
            "is_opportunity": a.is_opportunity,
        },
    }
