"""Przeliczanie analizy opłacalności (CALC-06, CALC-08, RENT-03, RENT-04, DATA-03).

Dla każdej nieruchomości: dopasowanie ofert najmu → mediana najmu → `compute` → rabat
względem mediany ceny/m² aktywnych ofert w dzielnicy → flaga okazji. Wynik zastępuje
poprzedni wiersz `analysis` (jedna bieżąca analiza na nieruchomość; wejścia w `inputs`).
Przeliczane są nieruchomości przeanalizowane przez LLM (`done`/`failed`); `pending` czekają.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Analysis, AnalysisState, Listing, Property
from realestate.portals.base import fold

from . import calc
from .jobs import checkpoint
from .matching import match_property, rent_sample
from .properties import current_price, effective_value, has_location

log = logging.getLogger(__name__)

RECALC_STATES = (AnalysisState.DONE, AnalysisState.FAILED)

OfferKey = tuple[str, str]  # (dzielnica bez polskich znaków, rynek)


@dataclass
class RecalcResult:
    computed: int = 0
    skipped: int = 0  # brak ceny lub metrażu
    opportunities: int = 0
    links_added: int = 0
    links_removed: int = 0
    errors: list[str] = field(default_factory=list)


def _str(v: Any) -> str | None:
    return None if v is None else str(getattr(v, "value", v))


def _market_key(market: Any) -> str:
    return _str(market) or "secondary"  # nieznany → wtórny (jak w CALC-01)


def offer_medians(session: Session, cfg: AppConfig) -> dict[OfferKey, tuple[float, int]]:
    """CALC-06: mediana ceny/m² aktywnych ofert sprzedaży wg (dzielnica, rynek).

    Jedna wartość na nieruchomość (najniższa cena aktywnego ogłoszenia / metraż). Grupy
    mniejsze niż `opportunity.min_offer_samples` są pomijane. Próba = ogłoszenia w bazie
    (filtrowane profilami skanu — mediana bywa zaniżona; plan E1.5, Ustalenie 8).
    """
    groups: dict[OfferKey, list[float]] = defaultdict(list)
    q = select(Property).where(Property.active.is_(True)).join(Listing).distinct()
    for p in session.scalars(q):
        price, area = current_price(p), effective_value(p, "area_m2")
        district = effective_value(p, "district")
        if not price or not area or not district:
            continue
        key = (fold(district), _market_key(effective_value(p, "market")))
        groups[key].append(price / area)
    out = {}
    for key, vals in groups.items():
        if len(vals) >= cfg.opportunity.min_offer_samples:
            out[key] = (calc.median(vals), len(vals))
    return out


def build_inputs(prop: Property, monthly_rent: float | None) -> calc.CalcInputs | None:
    price = effective_value(prop, "price")
    area = effective_value(prop, "area_m2")
    if not price or not area:
        return None
    return calc.CalcInputs(
        price=float(price),
        area_m2=float(area),
        market=_str(effective_value(prop, "market")),
        renovation=_str(effective_value(prop, "renovation")),
        furnished=effective_value(prop, "furnished"),
        broker=effective_value(prop, "broker"),
        broker_fee_pct=effective_value(prop, "broker_fee_pct"),
        monthly_rent=monthly_rent,
    )


def recalc_property(
    session: Session,
    cfg: AppConfig,
    prop: Property,
    now: datetime,
    medians: dict[OfferKey, tuple[float, int]],
    res: RecalcResult,
) -> Analysis | None:
    stats = match_property(session, cfg, prop, now)
    res.links_added += stats.added
    res.links_removed += stats.removed

    sample = rent_sample(session, cfg, prop, now)
    rent_median = calc.median(sample)
    override_rent = effective_value(prop, "monthly_rent_estimate")
    monthly_rent = override_rent if override_rent is not None else rent_median

    inputs = build_inputs(prop, monthly_rent)
    session.execute(delete(Analysis).where(Analysis.property_id == prop.id))
    if inputs is None:
        res.skipped += 1
        return None
    r = calc.compute(inputs, cfg)
    assumptions = list(r.assumptions)
    if not has_location(prop):
        assumptions.append(calc.A_NO_LOCATION)
    if monthly_rent is None:
        assumptions.append(calc.A_NO_RENT)

    price_m2 = inputs.price / inputs.area_m2
    district = effective_value(prop, "district")
    med = medians.get((fold(district), _market_key(inputs.market))) if district else None
    disc_offers = calc.discount_pct(price_m2, med[0]) if med else None
    is_opp, source = calc.opportunity(disc_offers, None, None, cfg)

    a = Analysis(
        property_id=prop.id,
        computed_at=now,
        inputs={
            "calc": asdict(inputs),
            "rent_sample": sorted(sample),
            "rent_median": rent_median,
            "rent_override": override_rent,
            "offers_median_m2": med[0] if med else None,
            "assumptions": assumptions,
            "config": {
                "costs": cfg.costs.model_dump(),
                "income": cfg.income.model_dump(),
                "loan": cfg.loan.model_dump(),
                "rental_match": cfg.rental_match.model_dump(),
                "opportunity": cfg.opportunity.model_dump(),
            },
        },
        price=inputs.price,
        price_m2=price_m2,
        monthly_rent=monthly_rent,
        renovation_cost=r.renovation_cost,
        broker_cost=r.broker_cost,
        pcc_cost=r.pcc_cost,
        notary_cost=r.notary_cost,
        furnishing_cost=r.furnishing_cost,
        total_investment=r.total_investment,
        annual_rent_gross=r.annual_rent_gross,
        annual_rent_net=r.annual_rent_net,
        roi_pct=r.roi_pct,
        loan_amount=r.loan_amount,
        loan_monthly_payment=r.loan_monthly_payment,
        annual_cash_flow=r.annual_cash_flow,
        cash_on_cash_pct=r.cash_on_cash_pct,
        rent_sample_size=len(sample),
        low_data=len(sample) < cfg.rental_match.min_samples,
        discount_vs_offers_pct=disc_offers,
        offers_sample_size=med[1] if med else None,
        discount_vs_rcn_pct=None,  # RCN — E2
        rcn_sample_size=None,
        is_opportunity=is_opp,
        opportunity_source=source,
        has_assumptions=bool(assumptions),
    )
    session.add(a)
    res.computed += 1
    res.opportunities += is_opp
    return a


def recalc(
    session: Session,
    cfg: AppConfig,
    property_ids: Iterable[int] | None = None,
    now: datetime | None = None,
    *,
    any_state: bool = False,
) -> RecalcResult:
    """Przelicz wskazane nieruchomości (None = wszystkie przeanalizowane).

    `any_state` — także `pending` (jawne `recalc --property ID`).
    """
    now = now or utcnow()
    res = RecalcResult()
    q = select(Property)
    if not any_state:
        q = q.where(Property.analysis_state.in_(RECALC_STATES))
    if property_ids is not None:
        ids = list(property_ids)
        if not ids:
            return res
        q = q.where(Property.id.in_(ids))
    medians = offer_medians(session, cfg)
    for prop in session.scalars(q.order_by(Property.id)).all():
        try:
            recalc_property(session, cfg, prop, now, medians, res)
        except Exception as e:  # jedna nieruchomość nie zatrzymuje przebiegu
            session.rollback()
            res.errors.append(f"nieruchomość {prop.id}: {e}")
            log.exception("przeliczenie nieruchomości %s", prop.id)
            continue
        session.commit()
        checkpoint()  # JOB-03
    log.info("przeliczenie: %s", res)
    return res
