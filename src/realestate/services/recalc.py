"""Przeliczanie analizy opłacalności (CALC-06..08, RENT-03, RENT-04, RCN-03, DATA-03).

Dla każdej nieruchomości: dopasowanie ofert najmu → mediana najmu z czynszem − czynsz
nieruchomości (CALC-02) → `compute` → rabat
względem mediany ceny/m² aktywnych ofert w dzielnicy i względem mediany transakcji RCN
w okolicy → dwa wskaźniki okazji (CALC-07). Wynik zastępuje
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
from .matching import RentRow, match_property, rent_rows, split_applies, target
from .properties import current_price, effective_value, has_location
from .rcn_match import RcnContext, build_context
from .rcn_match import match_property as match_rcn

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
    rcn_links_added: int = 0
    rcn_links_removed: int = 0
    opportunities_offers: int = 0
    opportunities_rcn: int = 0
    errors: list[str] = field(default_factory=list)


def _str(v: Any) -> str | None:
    return None if v is None else str(getattr(v, "value", v))


def _market_key(market: Any) -> str:
    return _str(market) or "secondary"  # nieznany → wtórny (jak w CALC-01)


OfferGroups = dict[OfferKey, dict[int, float]]  # grupa → {id nieruchomości: cena/m²}


def share_fraction(p: Property) -> float:
    """Udział w całości (DATA-10): 1 = całość; NULL lub ≥ 100 % = całość."""
    pct = effective_value(p, "share_pct")
    return 1.0 if pct is None or float(pct) >= 100 else float(pct) / 100


def offer_price_m2(p: Property) -> float | None:
    """Cena/m² oferty do próby rabatu: najniższa cena aktywnego ogłoszenia / metraż.

    Udziały (< 100 %) nie wchodzą do prób — ich cena nie jest ceną rynkową całości."""
    if not p.active or share_fraction(p) < 1:
        return None
    price, area = current_price(p), effective_value(p, "area_m2")
    return price / area if price and area else None


def offer_key(p: Property) -> OfferKey | None:
    district = effective_value(p, "district")
    return (fold(district), _market_key(effective_value(p, "market"))) if district else None


def offer_groups(session: Session) -> OfferGroups:
    """CALC-06: aktywne oferty sprzedaży z ceną i metrażem wg (dzielnica, rynek).

    Próba = ogłoszenia w bazie (filtrowane profilami skanu — mediana bywa zaniżona; plan
    E1.5, Ustalenie 8).
    """
    groups: OfferGroups = defaultdict(dict)
    q = select(Property).where(Property.active.is_(True)).join(Listing).distinct()
    for p in session.scalars(q):
        m2, key = offer_price_m2(p), offer_key(p)
        if m2 is not None and key is not None:
            groups[key][p.id] = m2
    return groups


def offer_sample(session: Session, prop: Property, groups: OfferGroups) -> dict[int, float]:
    """Próba rabatu nieruchomości (CALC-06, CALC-09): jej grupa bez niej samej, bez ofert
    usuniętych ręcznie, z ofertami dodanymi ręcznie (aktywnymi, z ceną i metrażem)."""
    key = offer_key(prop)
    sample = {k: v for k, v in (groups.get(key, {}) if key else {}).items() if k != prop.id}
    for c in prop.comparables:
        if c.excluded:
            sample.pop(c.other_property_id, None)
        elif c.manual and c.other_property_id != prop.id:
            m2 = offer_price_m2(c.other)
            if m2 is not None:
                sample[c.other_property_id] = m2
    return sample


def rent_totals(rows: list[RentRow], target_area: float | None, rate: float,
                cfg: AppConfig) -> tuple[list[float], int]:  # fmt: skip
    """(najem z czynszem każdej oferty, ile czynszów szacowanych) — CALC-02, RENT-04."""
    totals, estimated = [], 0
    for x in rows:
        fee, est = calc.fee_or_estimate(x.admin_fee, x.area_m2 or target_area, rate, cfg)
        totals.append(x.rent + fee)
        estimated += est
    return totals, estimated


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
        share=share_fraction(prop),
        renovation_cost_override=effective_value(prop, "renovation_cost"),  # CALC-10
        furnishing_cost_override=effective_value(prop, "furnishing_cost"),
        loan_down_payment_pct=effective_value(prop, "loan_down_payment_pct"),  # CALC-04
        loan_interest_pct=effective_value(prop, "loan_interest_pct"),
        loan_years=effective_value(prop, "loan_years"),
        loan_commission_pct=effective_value(prop, "loan_commission_pct"),
    )


def recalc_property(
    session: Session,
    cfg: AppConfig,
    prop: Property,
    now: datetime,
    groups: OfferGroups,
    res: RecalcResult,
    rcn_ctx: RcnContext | None = None,
) -> Analysis | None:
    stats = match_property(session, cfg, prop, now)
    res.links_added += stats.added
    res.links_removed += stats.removed
    split_stats = match_property(session, cfg, prop, now, "split")  # RENT-06
    rcn = match_rcn(session, cfg, rcn_ctx or build_context(session, cfg, now.date()), prop)
    res.rcn_links_added += rcn.added
    res.rcn_links_removed += rcn.removed

    # CALC-02, RENT-04: najem z czynszem (czynsz oferty albo szacunek metraż × stawka z próby)
    rows = rent_rows(session, cfg, prop, now)
    split_on = split_applies(cfg, prop)
    split_rows = rent_rows(session, cfg, prop, now, "split") if split_on else []
    rate = calc.admin_fee_rate(((x.admin_fee, x.area_m2) for x in rows + split_rows), cfg)
    sample, sample_est = rent_totals(rows, target(prop, "whole")[0], rate, cfg)
    rent_median = calc.median(sample)
    override_rent = effective_value(prop, "monthly_rent_estimate")  # najem z czynszem
    rent_base = override_rent if override_rent is not None else rent_median
    area = effective_value(prop, "area_m2")
    admin_fee, fee_est = calc.fee_or_estimate(
        effective_value(prop, "monthly_admin_fee"),
        None if area is None else float(area),
        rate,
        cfg,
    )
    monthly_rent = None if rent_base is None else rent_base - admin_fee

    inputs = build_inputs(prop, monthly_rent)
    session.execute(delete(Analysis).where(Analysis.property_id == prop.id))
    if inputs is None:
        res.skipped += 1
        return None
    r = calc.compute(inputs, cfg)
    # CALC-12: wariant po podziale — mieszkanie > split.rent_min_area_m2 z próbą najmu
    split_rents, split_est = rent_totals(split_rows, target(prop, "split")[0], rate, cfg)
    split_median = calc.median(split_rents)
    split_override = effective_value(prop, "split_adaptation_cost")
    sp = (
        calc.compute_split(inputs, split_median, cfg, split_override, admin_fee=admin_fee)
        if split_median is not None
        else None
    )
    assumptions = list(r.assumptions)
    if not has_location(prop):
        assumptions.append(calc.A_NO_LOCATION)
    if monthly_rent is None:
        assumptions.append(calc.A_NO_RENT)
    elif fee_est:
        assumptions.append(calc.A_ADMIN_FEE)

    price_m2 = inputs.price / (inputs.area_m2 * inputs.share)  # cena/m² całości (DATA-10)
    offers = offer_sample(session, prop, groups)
    med = None
    if len(offers) >= cfg.opportunity.min_offer_samples:
        med = (calc.median(offers.values()), len(offers))
    disc_offers = calc.discount_pct(price_m2, med[0]) if med else None
    rcn_ok = rcn.sample_size is not None and rcn.sample_size >= cfg.rcn.min_samples
    disc_rcn = calc.discount_pct(price_m2, rcn.median_m2) if rcn_ok else None
    # udział — tańszy z natury, nie okazja (CALC-07, DATA-10)
    opp = calc.opportunity(disc_offers, disc_rcn, rcn.sample_size, cfg, share=inputs.share)

    a = Analysis(
        property_id=prop.id,
        computed_at=now,
        inputs={
            "calc": asdict(inputs),
            "rent_sample": sorted(sample),  # najem z czynszem (CALC-02)
            "rent_sample_estimated": sample_est,  # ile z czynszem szacowanym
            "rent_median": rent_median,
            "rent_radius_m": stats.radius_m,
            "rent_override": override_rent,
            "admin_fee": admin_fee,  # czynsz nieruchomości odjęty od najmu
            "admin_fee_estimated": fee_est,
            "admin_fee_rate_m2": rate,
            "split": None  # CALC-12
            if not split_on
            else {
                "rent_sample": sorted(split_rents),
                "rent_sample_estimated": split_est,
                "rent_median": split_median,
                "radius_m": split_stats.radius_m,
                "target_area_m2": inputs.area_m2 / 2,
                "adaptation_override": split_override,
            },
            "offers_median_m2": med[0] if med else None,
            "offers_sample": sorted(offers),  # CALC-09: ID nieruchomości w próbie rabatu
            "rcn_median_m2": rcn.median_m2,
            "rcn_radius_m": rcn.radius_m,
            "rcn_sample": rcn.sample_ids,  # RCN-03/04: ID transakcji próby
            "assumptions": assumptions,
            "config": {
                "costs": cfg.costs.model_dump(),
                "income": cfg.income.model_dump(),
                "loan": cfg.loan.model_dump(),
                "split": cfg.split.model_dump(include={"rent_min_area_m2", "adaptation_cost"}),
                "rental_match": cfg.rental_match.model_dump(),
                "opportunity": cfg.opportunity.model_dump(),
                "rcn": cfg.rcn.model_dump(
                    include={"months", "radius_steps_m", "area_tolerance_pct", "min_samples"}
                ),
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
        loan_commission=r.loan_commission,
        own_funds=r.own_funds,
        rent_sample_size=len(sample),
        low_data=len(sample) < cfg.rental_match.min_samples,
        discount_vs_offers_pct=disc_offers,
        offers_sample_size=len(offers),
        discount_vs_rcn_pct=disc_rcn,
        rcn_sample_size=rcn.sample_size,
        rcn_median_m2=rcn.median_m2,
        rcn_radius_m=rcn.radius_m,
        is_opportunity_offers=opp.offers,
        is_opportunity_rcn=opp.rcn,
        is_opportunity=opp.any,
        opportunity_source=opp.source,
        has_assumptions=bool(assumptions),
        rent_split=split_median,
        split_sample_size=len(split_rents) if split_on else None,
        split_adaptation_cost=sp.adaptation_cost if sp else None,
        split_total_investment=sp.total_investment if sp else None,
        split_annual_rent_net=sp.annual_rent_net if sp else None,
        roi_split=sp.roi_pct if sp else None,
        split_own_funds=sp.own_funds if sp else None,  # CALC-13
        split_annual_cash_flow=sp.annual_cash_flow if sp else None,
        split_cash_on_cash_pct=sp.cash_on_cash_pct if sp else None,
    )
    session.add(a)
    res.computed += 1
    res.opportunities += opp.any
    res.opportunities_offers += opp.offers
    res.opportunities_rcn += opp.rcn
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
    groups = offer_groups(session)
    rcn_ctx = build_context(session, cfg, now.date())
    for prop in session.scalars(q.order_by(Property.id)).all():
        try:
            recalc_property(session, cfg, prop, now, groups, res, rcn_ctx)
        except Exception as e:  # jedna nieruchomość nie zatrzymuje przebiegu
            session.rollback()
            res.errors.append(f"nieruchomość {prop.id}: {e}")
            log.exception("przeliczenie nieruchomości %s", prop.id)
            continue
        session.commit()
        checkpoint()  # JOB-03
    log.info("przeliczenie: %s", res)
    return res
