"""Skan ofert sprzedaży (SCAN-02, SCAN-04, SCAN-05, SCAN-09, DATA-03, DATA-04).

Przebieg: dla każdego profilu `sale` i jego portali — strony wyników, filtr lokalny,
zapis/aktualizacja ogłoszeń; potem kolejka szczegółów (ogłoszenia bez `details_fetched_at`,
maks. `scan.max_details_per_run` na przebieg); na końcu dezaktywacja niewidzianych.
Profile `rent` — E1.3.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy import and_, exists, func, select, update
from sqlalchemy.orm import Session

from realestate.config import AppConfig, SearchProfile
from realestate.db.base import utcnow
from realestate.db.models import AnalysisState, Listing, PriceHistory, Property
from realestate.fetch import FetchError, NotFound, PortalBlocked
from realestate.portals import ListingDetail, ListingSummary, Portal, get_portal
from realestate.portals.base import ParseError, fold

log = logging.getLogger(__name__)


class PageFetcher(Protocol):
    def get(self, url: str, *, portal: str, expect: str | None = None) -> str: ...


@dataclass
class ScanResult:
    pages: int = 0
    new: int = 0
    updated: int = 0
    price_changes: int = 0
    filtered_out: int = 0
    deactivated: int = 0
    details_fetched: int = 0
    details_pending: int = 0
    skipped_profiles: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    blocked_portals: set[str] = field(default_factory=set)

    @property
    def ok(self) -> bool:
        return not self.errors


class UnknownProfile(ValueError):
    pass


# --- filtr lokalny (SCAN-02) ------------------------------------------------------


def _in_range(v: float | None, lo: float | None, hi: float | None) -> bool:
    if v is None:
        return True  # nieznane — nie odrzucamy
    return (lo is None or v >= lo) and (hi is None or v <= hi)


def matches(profile: SearchProfile, s: ListingSummary, now: datetime) -> bool:
    """Czy pozycja spełnia kryteria profilu (portal mógł nie zastosować części z nich)."""
    if not _in_range(s.price, profile.price_min, profile.price_max):
        return False
    if not _in_range(s.price_m2, profile.price_m2_min, profile.price_m2_max):
        return False
    if not _in_range(s.area_m2, profile.area_min, profile.area_max):
        return False
    if not _in_range(s.rooms, profile.rooms_min, profile.rooms_max):
        return False
    if (
        profile.max_age_days is not None
        and s.published_at is not None
        and s.published_at < now - timedelta(days=profile.max_age_days)
    ):
        return False
    if s.city is not None and fold(s.city) != fold(profile.city):
        return False
    if not profile.districts or s.district is None:
        return True
    return fold(s.district) in {fold(d) for d in profile.districts}


# --- zapis ------------------------------------------------------------------------


def _set_price(lst: Listing, price: float | None, now: datetime) -> bool:
    """Nowa cena → wpis historii (DATA-03). True, gdy cena się zmieniła."""
    if price is None or price == lst.price:
        return False
    changed = lst.price is not None
    lst.price = price
    lst.price_history.append(PriceHistory(observed_at=now, price=price))
    return changed


def upsert_summary(
    session: Session, portal: str, s: ListingSummary, now: datetime
) -> tuple[Listing, bool, bool]:
    """(ogłoszenie, czy nowe, czy zmieniła się cena) — SCAN-04."""
    lst = session.scalar(
        select(Listing).where(Listing.portal == portal, Listing.portal_id == s.portal_id)
    )
    if lst is None:
        prop = Property(
            title=s.title,
            street=s.street,
            district=s.district,
            city=s.city,
            area_m2=s.area_m2,
            rooms=s.rooms,
            floor=s.floor,
            market=s.market,
            monthly_admin_fee=s.admin_fee,
            first_seen_at=now,
            last_seen_at=now,
            active=True,
            analysis_state=AnalysisState.PENDING,
        )
        lst = Listing(
            property=prop,
            portal=portal,
            portal_id=s.portal_id,
            url=s.url,
            title=s.title,
            price_m2=s.price_m2,
            published_at=s.published_at,
            first_seen_at=now,
            last_seen_at=now,
            active=True,
            agency_name=s.agency_name,
            is_business=s.is_business,
        )
        _set_price(lst, s.price, now)
        session.add(lst)
        return lst, True, False
    lst.last_seen_at = now
    lst.active = True
    lst.url = s.url
    lst.title = s.title or lst.title
    lst.property.last_seen_at = now
    lst.property.active = True
    changed = _set_price(lst, s.price, now)
    if changed and s.price_m2 is not None:
        lst.price_m2 = s.price_m2
    return lst, False, changed


# Pola nieruchomości uzupełniane ze strony ogłoszenia. Kolumny przechowują dane ze skanu;
# nadpisania ręczne są w `property_override` i wygrywają w wartości efektywnej (DATA-02).
DETAIL_PROPERTY_FIELDS = {
    "title": "title",
    "street": "street",
    "district": "district",
    "city": "city",
    "area_m2": "area_m2",
    "rooms": "rooms",
    "floor": "floor",
    "floors_total": "floors_total",
    "market": "market",
    "admin_fee": "monthly_admin_fee",
    "build_year": "build_year",
    "lat": "lat",
    "lon": "lon",
}


def apply_detail(lst: Listing, d: ListingDetail, now: datetime, snapshot_dir: Path | None) -> bool:
    """Uzupełnij ogłoszenie i nieruchomość danymi ze strony (SCAN-05). True — zmiana ceny."""
    prop = lst.property
    for src, dst in DETAIL_PROPERTY_FIELDS.items():
        value = getattr(d, src)
        if value is not None:
            setattr(prop, dst, value)
    lst.description = d.description or lst.description
    lst.agency_name = d.agency_name or lst.agency_name
    lst.agent_name = d.agent_name or lst.agent_name
    if d.is_business is not None:
        lst.is_business = d.is_business
    changed = _set_price(lst, d.price, now)
    if snapshot_dir is not None and d.raw:
        rel = Path(lst.portal) / f"{lst.portal_id}.json"
        path = snapshot_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d.raw, ensure_ascii=False), encoding="utf-8")
        lst.raw_snapshot_ref = rel.as_posix()
    lst.details_fetched_at = now
    return changed


# --- przebieg ---------------------------------------------------------------------


def _profiles(cfg: AppConfig, name: str | None) -> list[SearchProfile]:
    if name is not None:
        found = [p for p in cfg.search_profiles if p.name == name]
        if not found:
            raise UnknownProfile(f"Nieznany profil: {name!r}")
        return found  # jawnie wskazany profil skanujemy, nawet gdy wyłączony
    return [p for p in cfg.search_profiles if p.enabled]


def scan(
    session: Session,
    cfg: AppConfig,
    fetcher: PageFetcher,
    profile: str | None = None,
    now: datetime | None = None,
) -> ScanResult:
    now = now or utcnow()
    res = ScanResult()
    seen: set[int] = set()
    scanned_portals: set[str] = set()
    portals_used: dict[str, Portal] = {}

    for prof in _profiles(cfg, profile):
        if prof.transaction != "sale":
            res.skipped_profiles.append(f"{prof.name}: najem — etap E1.3")
            log.info("profil %s (najem) pominięty — E1.3", prof.name)
            continue
        for pname in prof.portals:
            portal = get_portal(pname)
            if portal is None:
                res.skipped_profiles.append(f"{prof.name}: portal {pname} — jeszcze nieobsługiwany")
                continue
            portals_used[pname] = portal
            if pname in res.blocked_portals:
                continue
            if _scan_profile(session, prof, portal, fetcher, now, res, seen):
                scanned_portals.add(pname)

    for pname, portal in portals_used.items():
        if pname not in res.blocked_portals:
            _fetch_details(session, cfg, portal, fetcher, now, res)
        res.details_pending += _pending(session, pname)

    res.deactivated = deactivate_stale(session, cfg, now, scanned_portals - res.blocked_portals)
    session.commit()
    log.info("skan zakończony: %s", res)
    return res


def _scan_profile(
    session: Session,
    prof: SearchProfile,
    portal: Portal,
    fetcher: PageFetcher,
    now: datetime,
    res: ScanResult,
    seen: set[int],
) -> bool:
    """Strony wyników profilu. True — co najmniej jedna strona pobrana poprawnie."""
    any_ok = False
    try:
        urls = portal.search_urls(prof)
    except ValueError as e:
        res.errors.append(f"{prof.name}: {e}")
        return False
    for base in urls:
        for page in range(1, prof.max_pages + 1):
            url = portal.page_url(base, page)
            try:
                html = fetcher.get(url, portal=portal.name, expect=portal.page_marker)
                sp = portal.parse_search(html)
            except PortalBlocked as e:
                res.blocked_portals.add(portal.name)
                res.errors.append(f"{prof.name}: {e}")
                log.error("portal zablokowany: %s", e)
                return any_ok
            except (FetchError, ParseError) as e:
                res.errors.append(f"{prof.name}: {e}")
                log.error("strona wyników %s: %s", url, e)
                break
            any_ok = True
            res.pages += 1
            _store_page(session, prof, portal.name, sp.items, now, res, seen)
            session.commit()  # przerwanie skanu nie traci zapisanych stron
            if not sp.items or sp.current_page >= sp.total_pages:
                break
    return any_ok


def _store_page(
    session: Session,
    prof: SearchProfile,
    portal: str,
    items: Iterable[ListingSummary],
    now: datetime,
    res: ScanResult,
    seen: set[int],
) -> None:
    for s in items:
        if not matches(prof, s, now):
            res.filtered_out += 1
            continue
        lst, is_new, price_changed = upsert_summary(session, portal, s, now)
        session.flush()
        if lst.id in seen:
            continue
        seen.add(lst.id)
        if is_new:
            res.new += 1
        else:
            res.updated += 1
        res.price_changes += price_changed


def _queue(portal: str):
    return select(Listing).where(
        Listing.portal == portal,
        Listing.details_fetched_at.is_(None),
        Listing.active.is_(True),
    )


def _pending(session: Session, portal: str) -> int:
    return session.scalar(select(func.count()).select_from(_queue(portal).subquery())) or 0


def _fetch_details(
    session: Session,
    cfg: AppConfig,
    portal: Portal,
    fetcher: PageFetcher,
    now: datetime,
    res: ScanResult,
) -> None:
    limit = cfg.scan.max_details_per_run - res.details_fetched
    if limit <= 0:
        return
    queue = session.scalars(
        _queue(portal.name)
        .order_by(Listing.first_seen_at.desc(), Listing.published_at.desc(), Listing.id.desc())
        .limit(limit)
    ).all()
    for lst in queue:
        try:
            html = fetcher.get(lst.url, portal=portal.name, expect=portal.page_marker)
            detail = portal.parse_detail(html)
        except NotFound:
            log.info("ogłoszenie usunięte: %s", lst.url)
            lst.details_fetched_at = now
            lst.active = False
            session.commit()
            continue
        except PortalBlocked as e:
            res.blocked_portals.add(portal.name)
            res.errors.append(f"szczegóły: {e}")
            log.error("portal zablokowany: %s", e)
            return
        except (FetchError, ParseError) as e:
            res.errors.append(f"szczegóły {lst.url}: {e}")
            log.error("szczegóły %s: %s", lst.url, e)
            continue
        res.price_changes += apply_detail(lst, detail, now, cfg.snapshot_dir)
        res.details_fetched += 1
        session.commit()


def deactivate_stale(session: Session, cfg: AppConfig, now: datetime, portals: set[str]) -> int:
    """DATA-04: niewidziane ponad `listing_inactive_after_days` → nieaktywne.

    Tylko dla portali poprawnie przeskanowanych w tym przebiegu — blokada portalu nie
    dezaktywuje jego ogłoszeń. `property.active` = ma aktywne ogłoszenie.
    """
    count = 0
    if portals:
        cutoff = now - timedelta(days=cfg.listing_inactive_after_days)
        r = session.execute(
            update(Listing)
            .where(
                Listing.portal.in_(portals),
                Listing.active.is_(True),
                Listing.last_seen_at < cutoff,
            )
            .values(active=False)
        )
        count = r.rowcount or 0
    has_active = exists().where(and_(Listing.property_id == Property.id, Listing.active.is_(True)))
    session.execute(update(Property).values(active=has_active))
    session.expire_all()
    return count
