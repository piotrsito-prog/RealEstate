"""Analiza ogłoszeń przez LLM i geokodowanie nieruchomości (LLM-02..05, GEO-01, GEO-02).

Kolejka: nieruchomości `pending`, aktywne, z pobranym opisem ogłoszenia; najstarsze pierwsze,
maks. `llm.max_per_run`. Wynik LLM trafia do `llm_result` i do kolumn `property` (dane
skanu/LLM); nadpisania ręczne żyją osobno i wygrywają w wartości efektywnej (LLM-05).
Po analizie — geokodowanie przeanalizowanych nieruchomości bez ustalonej lokalizacji.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import (
    AnalysisState,
    GeoPrecision,
    Heating,
    Listing,
    LlmResult,
    Market,
    Property,
    Renovation,
)
from realestate.geo import GeocodeBudgetExceeded, Geocoder, GeocodeUnavailable, haversine_m
from realestate.labels import HEATING_LABELS, RENOVATION_LABELS
from realestate.llm import (
    ListingFacts,
    LlmProvider,
    ProviderAuthError,
    ProviderUnavailable,
    extract_facts,
)
from realestate.llm.prompt import build_text

from .jobs import checkpoint
from .properties import current_price, effective_value, has_location, has_override

log = logging.getLogger(__name__)

# Współrzędne budynku z Nominatim dalej niż tyle od pinezki portalu → ufamy portalowi.
MAX_BUILDING_SHIFT_M = 1000


class UnknownProperty(ValueError):
    pass


class NotPending(ValueError):
    pass


@dataclass
class AnalyzeResult:
    analyzed: int = 0
    failed: int = 0
    pending: int = 0
    waiting_for_details: int = 0
    geocoded: int = 0
    no_location: int = 0
    geocode_requests: int = 0
    provider_switches: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    analyzed_ids: set[int] = field(default_factory=set)
    queued: int = 0  # pozostało w kolejce LLM (LLM-06)
    auto_merged: int = 0  # DATA-12: scalone automatycznie po analizie (oferent/agent z LLM)
    floorplans_checked: int = 0  # LLM-08: ocenione rzuty (krok CLI po analizie)

    @property
    def ok(self) -> bool:
        return not self.errors


# --- kolejka -----------------------------------------------------------------------


def _has_description():
    return exists().where(
        Listing.property_id == Property.id,
        Listing.active.is_(True),
        Listing.description.is_not(None),
    )


def _pending():
    return select(Property).where(
        Property.analysis_state == AnalysisState.PENDING, Property.active.is_(True)
    )


def _count(session: Session, q) -> int:
    return session.scalar(select(func.count()).select_from(q.subquery())) or 0


def _main_listing(prop: Property) -> Listing | None:
    """Aktywne ogłoszenie z opisem (najtańsze — DATA-01), inaczej dowolne z opisem."""
    with_desc = [lst for lst in prop.listings if lst.description]
    active = [lst for lst in with_desc if lst.active]
    pool = active or with_desc
    if not pool:
        return None
    return min(pool, key=lambda lst: (lst.price is None, lst.price or 0, -lst.id))


@dataclass
class Selection:
    """Które nieruchomości analizować (LLM-06).

    `queue` — kolejka (zaznaczone na liście; zawsze, także przeanalizowane),
    `window` — oczekujące z okna czasowego publikacji ≥ `since` (None = bez ograniczenia),
    `include_analyzed` — okno obejmuje też przeanalizowane (`done`/`failed`).
    """

    queue: bool = True
    window: bool = True
    since: datetime | None = None
    include_analyzed: bool = False


def publication_expr():
    """Data publikacji nieruchomości: najwcześniejsza publikacja jej ogłoszeń na portalu,
    gdy brak — pierwsze zobaczenie przez skan."""
    first_pub = (
        select(func.min(Listing.published_at))
        .where(Listing.property_id == Property.id)
        .correlate(Property)
        .scalar_subquery()
    )
    return func.coalesce(first_pub, Property.first_seen_at)


def select_targets(session: Session, sel: Selection, limit: int) -> list[Property]:
    """Kolejka (od najnowszych), potem okno czasowe (od najnowszych); łącznie maks. `limit`."""
    pub = publication_expr()
    base = select(Property).where(Property.active.is_(True), _has_description())
    order = (pub.desc(), Property.id.desc())
    out: list[Property] = []
    if sel.queue:
        q = base.where(Property.llm_queued_at.is_not(None)).order_by(*order).limit(limit)
        out.extend(session.scalars(q))
    if sel.window and len(out) < limit:
        states = [AnalysisState.PENDING]
        if sel.include_analyzed:
            states += [AnalysisState.DONE, AnalysisState.FAILED]
        q = base.where(Property.analysis_state.in_(states))
        if sel.since is not None:
            q = q.where(pub >= sel.since)
        if out:
            q = q.where(Property.id.not_in([p.id for p in out]))
        out.extend(session.scalars(q.order_by(*order).limit(limit - len(out))))
    return out


# --- LLM -----------------------------------------------------------------------------


def known_fields(prop: Property, lst: Listing) -> dict[str, Any]:
    def ev(f: str) -> Any:
        return effective_value(prop, f)

    market = ev("market")
    advertiser = None
    if lst.is_business is True:
        advertiser = f"biuro/firma{f': {lst.agency_name}' if lst.agency_name else ''}"
    elif lst.is_business is False:
        advertiser = "osoba prywatna"
    return {
        "price": current_price(prop) or lst.price,
        "area_m2": ev("area_m2"),
        "rooms": ev("rooms"),
        "floor": ev("floor"),
        "floors_total": ev("floors_total"),
        "market": {"primary": "pierwotny", "secondary": "wtórny"}.get(str(market or "")),
        "monthly_admin_fee": ev("monthly_admin_fee"),
        # stan z portalu (przed analizą LLM kolumna zawiera wartość ze strony ogłoszenia)
        "renovation": RENOVATION_LABELS.get(str(prop.renovation or ""))
        if prop.analysis_state == AnalysisState.PENDING
        else None,
        "heating": HEATING_LABELS.get(str(ev("heating") or "")),
        "build_year": prop.build_year,
        "street": ev("street"),
        "building_no": ev("building_no"),
        "district": ev("district"),
        "advertiser": advertiser,
    }


def _name(v: str | None) -> str | None:
    v = " ".join((v or "").split())
    return v[:200] or None


def apply_facts(prop: Property, lst: Listing, f: ListingFacts) -> None:
    """Wynik LLM → kolumny nieruchomości (reguły: plan E1.4, Ustalenie 5)."""
    if f.renovation:  # null — zostaje stan z portalu (jeśli był)
        prop.renovation = Renovation(f.renovation)
    if prop.heating is None and f.heating:
        prop.heating = Heating(f.heating)
    prop.furnished = f.furnished
    prop.share_pct = None if f.share_pct is None or f.share_pct >= 100 else f.share_pct
    prop.auction = f.auction
    prop.broker_fee_pct = f.broker_fee_pct
    prop.key_money = f.key_money
    prop.utilities_desc = f.utilities
    if f.broker is not None:
        prop.broker = f.broker
    else:
        prop.broker = next(
            (x.is_business for x in prop.listings if x.is_business is not None), None
        )
    # tylko gdy brak w danych ze strony
    if prop.monthly_admin_fee is None:
        prop.monthly_admin_fee = f.monthly_admin_fee
    if prop.floor is None:
        prop.floor = f.floor
    if prop.rooms is None:
        prop.rooms = f.rooms
    if prop.market is None and f.market:
        prop.market = Market(f.market)
    # LLM-07: oferent i agent — portal ma pierwszeństwo, LLM uzupełnia braki
    prop.advertiser_name = (
        None if any(x.agency_name for x in prop.listings) else _name(f.advertiser_name)
    )
    prop.agent_name = None if any(x.agent_name for x in prop.listings) else _name(f.agent_name)
    if prop.district is None:
        prop.district = f.district
    if f.building_no:
        if f.street:
            prop.street = f.street
        if f.street or prop.street:
            prop.building_no = f.building_no
    elif prop.street is None:
        prop.street = f.street
    # CALC-01: w nowym budynku „do remontu” to błąd interpretacji — stan deweloperski
    if (
        prop.renovation in (Renovation.FULL, Renovation.PARTIAL)
        and str(effective_value(prop, "market") or "") == Market.PRIMARY
    ):
        prop.renovation = Renovation.DEVELOPER


def _run_llm(
    providers: list[LlmProvider], state: dict[str, int], text: str, known: dict[str, Any],
    res: AnalyzeResult,
):  # fmt: skip
    """Wywołanie z przełączaniem na zapasowego (LLM-04). None — brak działającego dostawcy."""
    while state["idx"] < len(providers):
        p = providers[state["idx"]]
        try:
            return extract_facts(p, text, known)
        except (ProviderAuthError, ProviderUnavailable) as e:
            res.errors.append(f"LLM {p.name}: {e}")
            log.error("LLM %s niedostępny: %s", p.name, e)
            state["idx"] += 1
            if state["idx"] < len(providers):
                nxt = providers[state["idx"]].name
                res.provider_switches.append(f"{p.name} -> {nxt}")
                log.warning("przełączenie dostawcy LLM: %s -> %s", p.name, nxt)
    return None


# --- geokodowanie nieruchomości ------------------------------------------------------


def geocode_property(session: Session, geocoder: Geocoder, prop: Property, now: datetime) -> None:
    """GEO-01: budynek (Nominatim) → pinezka portalu → ulica → dzielnica.

    Rzuca GeocodeBudgetExceeded / GeocodeUnavailable — nieruchomość zostaje w kolejce.
    """
    if has_override(prop, "lat") and has_override(prop, "lon"):
        prop.geocoded_at = now  # współrzędne wpisane ręcznie
        return
    street = effective_value(prop, "street")
    number = effective_value(prop, "building_no")
    district = effective_value(prop, "district")
    city = effective_value(prop, "city") or "Warszawa"
    portal = (prop.lat, prop.lon) if prop.lat is not None and prop.lon is not None else None

    def done(lat, lon, precision):
        prop.lat, prop.lon, prop.geo_precision = lat, lon, precision
        prop.geocoded_at = now

    if street and number:
        hit = geocoder.geocode(
            session, street=street, building_no=number, city=city, within_district=district
        )
        if hit is not None and hit.precision is GeoPrecision.BUILDING:
            near = portal is None or (
                haversine_m(hit.lat, hit.lon, *portal) <= MAX_BUILDING_SHIFT_M
            )
            if near:
                return done(hit.lat, hit.lon, GeoPrecision.BUILDING)
        if portal is not None:
            return done(*portal, GeoPrecision.STREET)
        if hit is not None:
            return done(hit.lat, hit.lon, hit.precision)
    elif portal is not None:
        return done(*portal, GeoPrecision.STREET)  # pinezka portalu lepsza niż środek ulicy
    elif street:
        hit = geocoder.geocode(session, street=street, city=city, within_district=district)
        if hit is not None:
            return done(hit.lat, hit.lon, hit.precision)
    if district:
        hit = geocoder.geocode(session, street=None, district=district, city=city)
        if hit is not None:
            return done(hit.lat, hit.lon, hit.precision)
    if portal is not None:
        return done(*portal, GeoPrecision.STREET)
    done(None, None, None)  # GEO-02: brak lokalizacji


def _geocode_queue():
    return select(Property).where(
        Property.analysis_state.in_([AnalysisState.DONE, AnalysisState.FAILED]),
        Property.geocoded_at.is_(None),
    )


def geocode_analyzed(
    session: Session, geocoder: Geocoder, now: datetime, res: AnalyzeResult
) -> None:
    for prop in session.scalars(_geocode_queue().order_by(Property.first_seen_at, Property.id)):
        try:
            geocode_property(session, geocoder, prop, now)
        except GeocodeBudgetExceeded as e:
            log.info("geokodowanie nieruchomości: %s — reszta w kolejce", e)
            session.commit()
            return
        except GeocodeUnavailable as e:
            res.errors.append(f"geokodowanie: {e}")
            session.commit()
            return
        res.geocoded += 1
        session.commit()
        checkpoint()


# --- przebieg ------------------------------------------------------------------------


def analyze(
    session: Session,
    cfg: AppConfig,
    providers: list[LlmProvider],
    geocoder: Geocoder | None = None,
    property_id: int | None = None,
    force: bool = False,
    now: datetime | None = None,
    selection: Selection | None = None,
) -> AnalyzeResult:
    """Analiza LLM wybranych nieruchomości (LLM-03, LLM-06).

    `selection` — kolejka i okno czasowe; domyślnie kolejka + wszystkie oczekujące (od
    najnowszych). CLI/automat podają okno `llm.auto_since_hours`.
    """
    now = now or utcnow()
    res = AnalyzeResult()
    if property_id is not None:
        prop = session.get(Property, property_id)
        if prop is None:
            raise UnknownProperty(f"Brak nieruchomości {property_id}")
        if prop.analysis_state is not AnalysisState.PENDING and not force:
            raise NotPending(
                f"Nieruchomość {property_id} ma stan {prop.analysis_state.value} — użyj --force"
            )
        targets = [prop]
    else:
        targets = select_targets(session, selection or Selection(), cfg.llm.max_per_run)

    state = {"idx": 0}
    for prop in targets:
        lst = _main_listing(prop)
        if lst is None:
            res.errors.append(f"nieruchomość {prop.id}: brak opisu ogłoszenia (szczegóły w skanie)")
            continue
        known = known_fields(prop, lst)
        text = build_text(lst.title or prop.title, lst.description, known)
        out = _run_llm(providers, state, text, known, res)
        if out is None:
            log.error("brak działającego dostawcy LLM — przerwanie analizy")
            break
        session.add(
            LlmResult(
                property_id=prop.id,
                provider=out.provider,
                model=out.model,
                created_at=now,
                raw_json=out.raw,
                valid=out.valid,
                attempts=out.attempts,
                error="; ".join(out.errors) or None,
            )
        )
        if out.valid:
            apply_facts(prop, lst, out.facts)
            prop.analysis_state = AnalysisState.DONE
            res.analyzed += 1
        else:
            prop.analysis_state = AnalysisState.FAILED  # do ręcznego uzupełnienia (LLM-02)
            res.failed += 1
            res.errors.append(f"nieruchomość {prop.id}: odpowiedź LLM niezgodna ze schematem")
        prop.analyzed_at = now
        prop.llm_queued_at = None  # zdjęta z kolejki po próbie analizy (LLM-06)
        prop.geocoded_at = None  # adres mógł się zmienić — ponowna lokalizacja
        res.analyzed_ids.add(prop.id)
        session.commit()
        checkpoint()  # JOB-03

    if geocoder is not None:
        geocode_analyzed(session, geocoder, now, res)
        res.geocode_requests = geocoder.requests
    res.pending = _count(session, _pending().where(_has_description()))
    res.waiting_for_details = _count(session, _pending().where(~_has_description()))
    res.queued = _count(session, select(Property).where(Property.llm_queued_at.is_not(None)))
    res.no_location = sum(
        1 for p in session.scalars(select(Property).where(Property.id.in_(res.analyzed_ids)))
        if not has_location(p)
    )  # fmt: skip
    session.commit()
    if res.analyzed and cfg.merge.enabled and cfg.merge.auto:
        from .merge import auto_merge

        am = auto_merge(session, cfg, now)  # DATA-12: LLM-07 mógł dać wspólnego oferenta
        res.auto_merged = am.merged
        res.errors += [f"scalanie automatyczne {e}" for e in am.errors]
    log.info("analiza zakończona: %s", res)
    return res
