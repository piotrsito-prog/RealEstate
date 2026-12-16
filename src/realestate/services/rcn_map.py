"""Mapa transakcji RCN wokół nieruchomości — edycja próby (RCN-05, wzór `rental_map.py`).

Transakcje z ceną/m² i lokalizacją z okna `rcn.months` w promieniu największego kroku
`rcn.radius_steps_m` oraz wszystkie powiązane z nieruchomością. Stan: `sample` (w próbie),
`excluded` (wykluczona), `fits` (spełnia kryteria próby, poza nią — np. dalej niż użyty
promień), `other` (nie spełnia; powód w `reason`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Analysis, GeoPrecision, Property, RcnTransaction
from realestate.geo import haversine_m
from realestate.geo.distance import bbox

from .rcn import last_sync_at
from .rcn_admin import transaction_dict
from .rcn_match import RcnContext, build_context, property_market
from .rental_map import property_point

STATE_ORDER = {"sample": 0, "excluded": 1, "fits": 2, "other": 3}


def reason(
    cfg: AppConfig, ctx: RcnContext, market: str | None, area: float | None, t: RcnTransaction
) -> str | None:
    """Dlaczego transakcja nie pasuje do próby automatycznej (None = pasuje)."""
    if t.transaction_type not in cfg.rcn.transaction_types:
        return f"rodzaj: {t.transaction_type or 'nieznany'}"
    if t.share is not None and t.share < 0.999:
        return "udział"
    if t.geo_precision is not GeoPrecision.BUILDING:
        return "lokalizacja tylko do ulicy"
    if market and t.market is not None and t.market.value != market:
        return "inny rynek"
    if area and (
        t.area_m2 is None or abs(t.area_m2 - area) > area * cfg.rcn.area_tolerance_pct / 100
    ):
        return "metraż"
    if not ctx.in_bounds(t):
        return "cena odstająca"
    return None


def rcn_map(
    session: Session, cfg: AppConfig, prop: Property, now: datetime | None = None
) -> dict[str, Any]:
    now = now or utcnow()
    point = property_point(prop)
    lat, lon = point["lat"], point["lon"]
    radius = cfg.rcn.radius_steps_m[-1]
    ctx = build_context(session, cfg, now.date())
    market = property_market(prop)
    area = point["area_m2"]
    links = {link.rcn_id: link for link in prop.rcn_links}
    lat0, lat1, lon0, lon1 = bbox(lat, lon, radius)
    q = select(RcnTransaction).where(
        RcnTransaction.unit_price_m2.is_not(None),
        RcnTransaction.deed_date >= ctx.since,
        RcnTransaction.lat.between(lat0, lat1),
        RcnTransaction.lon.between(lon0, lon1),
    )
    found = {t.id: t for t in session.scalars(q)}
    for link in prop.rcn_links:  # także ręczne spoza promienia
        found.setdefault(link.rcn_id, link.transaction)
    last = last_sync_at(session)
    items = []
    for t in found.values():
        if t.lat is None or t.lon is None:
            continue
        d = haversine_m(lat, lon, t.lat, t.lon)
        link = links.get(t.id)
        if d > radius and link is None:
            continue
        why = reason(cfg, ctx, market, float(area) if area else None, t)
        if link is not None and link.excluded:
            state = "excluded"
        elif link is not None:
            state = "sample"
        else:
            state = "fits" if why is None else "other"
        x = transaction_dict(t, last)
        x.update(distance_m=round(d), state=state, reason=why,
                 manual=bool(link and link.manual))  # fmt: skip
        items.append(x)
    items.sort(key=lambda x: (STATE_ORDER[x["state"]], x["distance_m"]))
    a = session.scalar(
        select(Analysis).where(Analysis.property_id == prop.id).order_by(Analysis.id.desc())
    )
    return {
        "property": point,
        "rings_m": list(cfg.rcn.radius_steps_m[:-1]),
        "max_radius_m": radius,
        "poi_radius_m": cfg.map.poi_radius_m,
        "months": cfg.rcn.months,
        "min_samples": cfg.rcn.min_samples,
        "transactions": items,
        "counts": {s: sum(1 for x in items if x["state"] == s) for s in STATE_ORDER},
        "analysis": None
        if a is None
        else {
            "price_m2": a.price_m2,
            "rcn_median_m2": a.rcn_median_m2,
            "rcn_sample_size": a.rcn_sample_size,
            "rcn_radius_m": a.rcn_radius_m,
            "discount_vs_rcn_pct": a.discount_vs_rcn_pct,
            "is_opportunity_rcn": a.is_opportunity_rcn,
        },
    }
