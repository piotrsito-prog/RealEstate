"""Próba ofert sprzedaży do rabatu: lista, dodawanie, usuwanie (CALC-06, CALC-09).

Próba automatyczna to grupa (dzielnica, rynek) bez samej nieruchomości — liczona w locie
(`recalc.offer_sample`). W `property_comparable` są tylko zmiany ręczne: oferty dodane
(`manual`) i usunięte z próby (`excluded`). Każda zmiana przelicza nieruchomość (CALC-08).
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Analysis, Listing, Property, PropertyComparable
from realestate.fetch import FetchError, NotFound, PortalBlocked
from realestate.portals import ListingSummary, get_portal
from realestate.portals.base import ParseError, detail_marker

from .properties import effective_value
from .recalc import RecalcResult, offer_key, offer_price_m2, recalc
from .rentals_admin import portal_for_url
from .scan import PageFetcher, apply_detail, upsert_summary

log = logging.getLogger(__name__)


class ComparableError(ValueError):
    pass


@dataclass
class ComparableRow:
    property_id: int
    address: str
    district: str | None
    market: str | None
    area_m2: float | None
    price: float | None
    price_m2: float | None
    url: str | None
    state: str  # auto / manual / excluded
    active: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _entry(prop: Property, other_id: int) -> PropertyComparable | None:
    return next((c for c in prop.comparables if c.other_property_id == other_id), None)


def _str(v: Any) -> str | None:
    return None if v is None else str(getattr(v, "value", v))


def _row(p: Property, state: str) -> ComparableRow:
    street, no = effective_value(p, "street"), effective_value(p, "building_no")
    active = [x for x in p.listings if x.active] or list(p.listings)
    lst = min(active, key=lambda x: (x.price is None, x.price or 0), default=None)
    area = effective_value(p, "area_m2")
    m2 = offer_price_m2(p)
    return ComparableRow(
        property_id=p.id,
        address=" ".join(x for x in (street, no) if x) or (p.title or f"#{p.id}"),
        district=effective_value(p, "district"),
        market=_str(effective_value(p, "market")),
        area_m2=area,
        price=m2 * area if m2 is not None and area else None,
        price_m2=m2,
        url=lst.url if lst else None,
        state=state,
        active=bool(p.active),
    )


def sample_rows(session: Session, prop: Property, a: Analysis | None) -> list[ComparableRow]:
    """Oferty próby bieżącej analizy (wg ceny/m²), potem usunięte z próby."""
    ids = list((a.inputs or {}).get("offers_sample", [])) if a is not None else []
    manual = {c.other_property_id for c in prop.comparables if c.manual and not c.excluded}
    props = {p.id: p for p in session.scalars(select(Property).where(Property.id.in_(ids)))}
    rows = [_row(props[i], "manual" if i in manual else "auto") for i in ids if i in props]
    rows.sort(key=lambda r: (r.price_m2 is None, r.price_m2 or 0))
    excluded = [c.other for c in prop.comparables if c.excluded]
    rows += sorted((_row(p, "excluded") for p in excluded), key=lambda r: r.price_m2 or 0)
    return rows


def _by_url(session: Session, url: str) -> Property | None:
    path = urlsplit(url.strip()).path.rstrip("/")
    slug = path.rsplit("/", 1)[-1]
    if not slug:
        return None
    lst = session.scalar(select(Listing).where(Listing.url.like(f"%/{slug}")).order_by(Listing.id))
    return lst.property if lst else None


def _fetch_new(
    session: Session, cfg: AppConfig, url: str, fetcher: PageFetcher | None, now: datetime
) -> Property:
    """Oferty nie ma w bazie: pobierz stronę i zapisz jako nową nieruchomość (`pending`)."""
    pname = portal_for_url(url)
    portal = get_portal(pname)
    if portal is None or fetcher is None:
        raise ComparableError(f"Nie można pobrać oferty z portalu {pname}")
    clean = url.strip().split("?")[0].split("#")[0]
    try:
        d = portal.parse_detail(fetcher.get(clean, portal=pname, expect=detail_marker(portal)))
    except NotFound as e:
        raise ComparableError("Oferta nie istnieje (404)") from e
    except (PortalBlocked, FetchError, ParseError) as e:
        raise ComparableError(f"Nie udało się pobrać oferty: {e}") from e
    if d.price is None or d.area_m2 is None:
        raise ComparableError("Strona nie zawiera ceny lub metrażu")
    summary = ListingSummary(
        portal_id=d.portal_id, url=clean, title=d.title, price=d.price, area_m2=d.area_m2,
        rooms=d.rooms, floor=d.floor, street=d.street, building_no=d.building_no,
        district=d.district, city=d.city, agency_name=d.agency_name,
        is_business=d.is_business, market=d.market,
    )  # fmt: skip
    lst, _, _ = upsert_summary(session, pname, summary, now)
    apply_detail(lst, d, now, cfg.snapshot_dir)
    session.flush()
    log.info("pobrano ofertę sprzedaży %s do próby rabatu", d.portal_id)
    return lst.property


def resolve(
    session: Session,
    cfg: AppConfig,
    ref: str | int,
    fetcher: PageFetcher | None = None,
    now: datetime | None = None,
) -> Property:
    """ID nieruchomości albo link do ogłoszenia sprzedaży (z bazy lub pobrany z portalu)."""
    s = str(ref).strip()
    if s.isdigit():
        p = session.get(Property, int(s))
        if p is None:
            raise ComparableError(f"Brak nieruchomości {s}")
        return p
    if not s.startswith(("http://", "https://")):
        raise ComparableError("Podaj link do oferty sprzedaży albo ID nieruchomości")
    return _by_url(session, s) or _fetch_new(session, cfg, s, fetcher, now or utcnow())


def add(
    session: Session,
    cfg: AppConfig,
    prop: Property,
    ref: str | int,
    fetcher: PageFetcher | None = None,
    now: datetime | None = None,
) -> tuple[Property, RecalcResult]:
    """Dodaj ofertę do próby rabatu (`manual`); usuniętą wcześniej przywraca."""
    other = resolve(session, cfg, ref, fetcher, now)
    if other.id == prop.id:
        raise ComparableError("Nieruchomość nie może być w swojej próbie")
    if offer_price_m2(other) is None:
        raise ComparableError(f"Oferta {other.id} jest nieaktywna albo nie ma ceny/metrażu")
    c = _entry(prop, other.id)
    if c is None:
        c = PropertyComparable(property_id=prop.id, other_property_id=other.id, manual=False)
        prop.comparables.append(c)
    c.excluded = False
    # w tej samej grupie oferta i tak jest w próbie — wpis ręczny tylko spoza grupy
    c.manual = offer_key(other) != offer_key(prop)
    if not c.manual:
        prop.comparables.remove(c)
    session.commit()
    return other, recalc(session, cfg, [prop.id], now, any_state=True)


def set_excluded(
    session: Session, cfg: AppConfig, prop: Property, other_id: int, excluded: bool,
    now: datetime | None = None,
) -> RecalcResult:  # fmt: skip
    """Usuń ofertę z próby (`excluded`) albo przywróć (dodana ręcznie wraca jako ręczna)."""
    if session.get(Property, other_id) is None:
        raise ComparableError(f"Brak nieruchomości {other_id}")
    c = _entry(prop, other_id)
    if excluded:
        if c is None:
            c = PropertyComparable(property_id=prop.id, other_property_id=other_id, manual=False)
            prop.comparables.append(c)
        c.excluded = True
    elif c is not None and c.manual:
        c.excluded = False
    elif c is not None:
        prop.comparables.remove(c)
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)


def remove(
    session: Session, cfg: AppConfig, prop: Property, other_id: int, now: datetime | None = None
) -> RecalcResult:
    """Cofnij zmianę ręczną (dodanie lub usunięcie) — wraca próba automatyczna."""
    c = _entry(prop, other_id)
    if c is None:
        raise ComparableError(f"Oferta {other_id} nie ma zmiany ręcznej w próbie")
    prop.comparables.remove(c)
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)
