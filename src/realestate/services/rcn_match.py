"""Porównanie transakcyjne z RCN (RCN-03, RCN-04) — wzór `matching.py`.

Próba automatyczna: transakcje z lokalizacją budynku, z ceną/m², z ostatnich `rcn.months`
miesięcy, rodzaju z `rcn.transaction_types`, całe lokale (udział = 1), tego samego rynku
(gdy znany), metraż ±`rcn.area_tolerance_pct`, cena/m² w granicach percentyli powiatu i rynku
(`rcn.outlier_pct`). Promień rośnie krokami `rcn.radius_steps_m`, aż próba (z poprawkami
ręcznymi) ma `rcn.min_samples`. Powiązania w `property_rcn`: automatyczne, które przestały
pasować, są usuwane; wykluczone i ręczne zostają.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import GeoPrecision, Market, Property, PropertyRcn, RcnTransaction
from realestate.geo import haversine_m
from realestate.geo.distance import bbox

from .properties import effective_value
from .rcn import months_ago

MIN_GROUP_FOR_OUTLIERS = 20  # mniejsza grupa (powiat, rynek) — bez odcinania odstających


def _market_key(market: Market | str | None) -> str:
    return str(getattr(market, "value", market)) if market else "unknown"


def percentile(sorted_vals: list[float], pct: float) -> float:
    """Percentyl z interpolacją liniową (jak numpy `linear`)."""
    if not sorted_vals:
        raise ValueError("pusta lista")
    k = (len(sorted_vals) - 1) * pct / 100
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


@dataclass
class RcnContext:
    """Wspólne dla przebiegu przeliczenia: okno dat i granice odstających."""

    since: date
    bounds: dict[tuple[str, str], tuple[float, float]] = field(default_factory=dict)

    def in_bounds(self, t: RcnTransaction) -> bool:
        b = self.bounds.get((t.teryt, _market_key(t.market)))
        return b is None or (t.unit_price_m2 is not None and b[0] <= t.unit_price_m2 <= b[1])


def eligible(cfg: AppConfig, since: date):
    """Warunek SQL: transakcja może trafić do próby automatycznej."""
    return (
        RcnTransaction.unit_price_m2.is_not(None),
        RcnTransaction.lat.is_not(None),
        RcnTransaction.lon.is_not(None),
        RcnTransaction.geo_precision == GeoPrecision.BUILDING,
        RcnTransaction.deed_date >= since,
        or_(RcnTransaction.share.is_(None), RcnTransaction.share >= 0.999),
        RcnTransaction.transaction_type.in_(cfg.rcn.transaction_types),
    )


def build_context(session: Session, cfg: AppConfig, today: date | None = None) -> RcnContext:
    since = months_ago(today or date.today(), cfg.rcn.months)
    ctx = RcnContext(since=since)
    pct = cfg.rcn.outlier_pct
    if pct <= 0:
        return ctx
    groups: dict[tuple[str, str], list[float]] = defaultdict(list)
    q = select(RcnTransaction.teryt, RcnTransaction.market, RcnTransaction.unit_price_m2).where(
        *eligible(cfg, since)
    )
    for teryt, market, price in session.execute(q):
        groups[(teryt, _market_key(market))].append(price)
    for key, vals in groups.items():
        if len(vals) >= MIN_GROUP_FOR_OUTLIERS:
            vals.sort()
            ctx.bounds[key] = (percentile(vals, pct), percentile(vals, 100 - pct))
    return ctx


def candidates(
    session: Session, cfg: AppConfig, ctx: RcnContext, lat: float, lon: float, radius: float
) -> list[tuple[RcnTransaction, float]]:
    """Transakcje spełniające warunki ogólne w promieniu (prostokąt w SQL, potem haversine)."""
    lat0, lat1, lon0, lon1 = bbox(lat, lon, radius)
    q = select(RcnTransaction).where(
        *eligible(cfg, ctx.since),
        RcnTransaction.lat.between(lat0, lat1),
        RcnTransaction.lon.between(lon0, lon1),
    )
    out = []
    for t in session.scalars(q):
        d = haversine_m(lat, lon, t.lat, t.lon)
        if d <= radius:
            out.append((t, d))
    return out


def fits(
    cfg: AppConfig, ctx: RcnContext, market: str | None, area: float | None, t: RcnTransaction
) -> bool:
    """Rynek (gdy znany po obu stronach), metraż ±tolerancja, cena/m² nieodstająca."""
    if market and t.market is not None and _market_key(t.market) != market:
        return False
    if area:
        tol = area * cfg.rcn.area_tolerance_pct / 100
        if t.area_m2 is None or abs(t.area_m2 - area) > tol:
            return False
    return ctx.in_bounds(t)


@dataclass
class RcnMatch:
    median_m2: float | None = None
    sample_size: int | None = None  # None = brak lokalizacji
    radius_m: int | None = None
    sample_ids: list[str] = field(default_factory=list)
    added: int = 0
    removed: int = 0


def property_market(prop: Property) -> str | None:
    m = effective_value(prop, "market")
    return _market_key(m) if m else None


def match_property(session: Session, cfg: AppConfig, ctx: RcnContext, prop: Property) -> RcnMatch:
    """Próba RCN nieruchomości: zapis powiązań i mediana ceny/m² (RCN-03)."""
    res = RcnMatch()
    links = {link.rcn_id: link for link in prop.rcn_links}
    excluded = {rid for rid, link in links.items() if link.excluded}
    manual = {rid for rid, link in links.items() if link.manual and not link.excluded}
    lat, lon = effective_value(prop, "lat"), effective_value(prop, "lon")
    auto: dict[str, float] = {}
    if lat is not None and lon is not None:
        steps = cfg.rcn.radius_steps_m
        market, area = property_market(prop), effective_value(prop, "area_m2")
        found = [
            (t, d)
            for t, d in candidates(session, cfg, ctx, float(lat), float(lon), steps[-1])
            if fits(cfg, ctx, market, float(area) if area else None, t)
        ]
        for step in steps:
            auto = {t.id: d for t, d in found if d <= step}
            res.radius_m = step
            if len((set(auto) | manual) - excluded) >= cfg.rcn.min_samples:
                break
    for rid, d in auto.items():
        link = links.get(rid)
        if link is None:
            prop.rcn_links.append(PropertyRcn(rcn_id=rid, distance_m=d, auto=True))
            res.added += 1
        else:
            link.distance_m = d
            link.auto = True
    for rid, link in links.items():
        if rid in auto:
            continue
        if link.auto and not link.manual and not link.excluded:
            prop.rcn_links.remove(link)
            res.removed += 1
        elif link.auto:
            link.auto = False  # wykluczona zostaje, ale już nie pasuje automatycznie
    session.flush()
    prices = {}
    for link in prop.rcn_links:
        t = link.transaction
        if not link.excluded and (link.auto or link.manual) and t.unit_price_m2 is not None:
            prices[link.rcn_id] = t.unit_price_m2
    if prices or lat is not None:
        res.sample_size = len(prices)
    res.sample_ids = sorted(prices)
    res.median_m2 = statistics.median(prices.values()) if prices else None
    return res
