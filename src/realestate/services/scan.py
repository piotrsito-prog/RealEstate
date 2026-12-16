"""Skan ofert sprzedaży i najmu (SCAN-02..06, SCAN-09, SCAN-10, DATA-03, DATA-04, DATA-07,
RENT-01, RENT-02, GEO-01).

Przebieg: dla każdego profilu i jego portali — strony wyników, filtr lokalny, zapis/aktualizacja
(`sale` → `listing`/`property`, `rent` → `rental`); potem kolejka szczegółów sprzedaży
(ogłoszenia bez `details_fetched_at`, maks. `scan.max_details_per_run` na przebieg), lokalizacja
ofert najmu (Nominatim, a dla ofert bez ulicy — mapa na stronie oferty); na końcu dezaktywacja
niewidzianych i wyszukanie kandydatów do scalenia (DATA-07).

Portal, którego wyniki zawierają pełne dane ogłoszenia (OLX: `ListingSummary.detail`), nie
trafia do kolejki szczegółów. Kopie ogłoszeń z innego portalu (`external_url`, SCAN-10) nie
tworzą nieruchomości.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.orm import Session

from realestate.config import AppConfig, SearchProfile
from realestate.db.base import utcnow
from realestate.db.models import (
    AnalysisState,
    GeoPrecision,
    Listing,
    PriceHistory,
    Property,
    Rental,
)
from realestate.fetch import FetchError, NotFound, PortalBlocked
from realestate.geo import GeocodeBudgetExceeded, Geocoder, GeocodeUnavailable
from realestate.portals import ListingDetail, ListingSummary, Portal, get_portal
from realestate.portals.base import ParseError, extract_phone, fold, normalize_phone, supports_phone
from realestate.services.jobs import checkpoint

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
    # nieruchomości ze zmianą ceny (przeliczenie analizy — E1.5)
    changed_property_ids: set[int] = field(default_factory=set)
    # najem (RENT-01, RENT-02, GEO-01)
    rent_scanned: bool = False
    rentals_new: int = 0
    rentals_updated: int = 0
    rentals_price_changes: int = 0
    rentals_deactivated: int = 0
    rentals_located: int = 0
    rentals_map_fetched: int = 0
    rentals_locate_pending: int = 0
    geocode_requests: int = 0
    # kopie z innego portalu (OLX → Otodom, SCAN-10)
    copies_linked: int = 0  # dołączone do nieruchomości z oryginałem
    copies_skipped: int = 0  # oryginału nie ma w bazie
    rentals_copies_skipped: int = 0
    # telefony (SCAN-06) i kandydaci do scalenia (DATA-07)
    phones_from_description: int = 0
    phones_fetched: int = 0
    merge_candidates: int = 0  # otwarte po skanie
    auto_merged: int = 0  # DATA-12: scalone automatycznie

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def rentals_changed(self) -> bool:
        """Czy zmienił się zbiór ofert najmu (→ ponowne dopasowanie wszystkich)."""
        return bool(
            self.rentals_new
            or self.rentals_price_changes
            or self.rentals_deactivated
            or self.rentals_located
        )


class UnknownProfile(ValueError):
    pass


# --- filtr lokalny (SCAN-02) ------------------------------------------------------


def in_range(v: float | None, lo: float | None, hi: float | None) -> bool:
    if v is None:
        return True  # nieznane — nie odrzucamy
    return (lo is None or v >= lo) and (hi is None or v <= hi)


def matches(profile: SearchProfile, s: ListingSummary, now: datetime) -> bool:
    """Czy pozycja spełnia kryteria profilu (portal mógł nie zastosować części z nich)."""
    if not in_range(s.price, profile.price_min, profile.price_max):
        return False
    if not in_range(s.price_m2, profile.price_m2_min, profile.price_m2_max):
        return False
    if not in_range(s.area_m2, profile.area_min, profile.area_max):
        return False
    if not in_range(s.rooms, profile.rooms_min, profile.rooms_max):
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
    session: Session,
    portal: str,
    s: ListingSummary,
    now: datetime,
    attach_to: Property | None = None,
) -> tuple[Listing, bool, bool]:
    """(ogłoszenie, czy nowe, czy zmieniła się cena) — SCAN-04.

    `attach_to` — nowe ogłoszenie dołączane do istniejącej nieruchomości (kopia ogłoszenia
    z innego portalu, SCAN-10) zamiast tworzenia nowej.
    """
    lst = session.scalar(
        select(Listing).where(Listing.portal == portal, Listing.portal_id == s.portal_id)
    )
    if lst is None:
        prop = attach_to or Property(
            title=s.title,
            street=s.street,
            building_no=s.building_no,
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
        if attach_to is not None:
            attach_to.last_seen_at = now
            attach_to.active = True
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
    "building_no": "building_no",
    "district": "district",
    "city": "city",
    "area_m2": "area_m2",
    "rooms": "rooms",
    "floor": "floor",
    "floors_total": "floors_total",
    "market": "market",
    "admin_fee": "monthly_admin_fee",
    "build_year": "build_year",
    "heating": "heating",
    "lat": "lat",
    "lon": "lon",
}


def apply_portal_facts(prop: Property, d: ListingDetail) -> None:
    """Pola nieruchomości ze strony ogłoszenia (SCAN-05, DATA-09).

    Stan wykończenia z portalu nie zastępuje wyniku LLM: zapisywany przed analizą LLM albo
    gdy pole jest puste (kolejność: nadpisanie > LLM > portal — CALC-01).
    """
    for src, dst in DETAIL_PROPERTY_FIELDS.items():
        value = getattr(d, src)
        if value is not None:
            setattr(prop, dst, value)
    if d.renovation is not None and (
        prop.renovation is None or prop.analysis_state == AnalysisState.PENDING
    ):
        prop.renovation = d.renovation


def apply_detail(lst: Listing, d: ListingDetail, now: datetime, snapshot_dir: Path | None) -> bool:
    """Uzupełnij ogłoszenie i nieruchomość danymi ze strony (SCAN-05). True — zmiana ceny."""
    apply_portal_facts(lst.property, d)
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


def set_phone_from_description(lst: Listing) -> bool:
    """SCAN-06: numer komórkowy z opisu, gdy ogłoszenie nie ma telefonu. True — ustawiono."""
    if lst.phone is not None:
        return False
    phone = extract_phone(lst.description)
    if phone is None:
        return False
    lst.phone, lst.phone_source = phone, "description"
    return True


@dataclass
class RefreshResult:
    listings: int = 0  # przeczytane migawki
    updated: int = 0  # nieruchomości ze zmienionym ogrzewaniem lub stanem
    missing: int = 0  # brak pliku migawki
    errors: list[str] = field(default_factory=list)


def refresh_from_snapshots(session: Session, cfg: AppConfig) -> RefreshResult:
    """Uzupełnij puste ogrzewanie i stan wykończenia z zapisanych migawek (bez sieci).

    Dla danych zebranych przed E1.8 (DATA-09, SCAN-05). Inne pola zostają bez zmian.
    """
    res = RefreshResult()
    q = select(Listing).where(Listing.raw_snapshot_ref.is_not(None)).order_by(Listing.id)
    for lst in session.scalars(q):
        portal = get_portal(lst.portal)
        path = cfg.snapshot_dir / lst.raw_snapshot_ref
        if portal is None or not path.is_file():
            res.missing += 1
            continue
        try:
            d = portal.parse_raw(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, ParseError) as e:
            res.errors.append(f"{lst.raw_snapshot_ref}: {e}")
            continue
        res.listings += 1
        prop = lst.property
        before = (prop.heating, prop.renovation)
        if prop.heating is None and d.heating is not None:
            prop.heating = d.heating
        if prop.renovation is None and d.renovation is not None:
            prop.renovation = d.renovation
        if (prop.heating, prop.renovation) != before:
            res.updated += 1
    session.commit()
    log.info("migawki: %s", res)
    return res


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
    geocoder: Geocoder | None = None,
) -> ScanResult:
    now = now or utcnow()
    res = ScanResult()
    seen: set[int] = set()
    seen_rentals: set[int] = set()
    scanned: dict[str, set[str]] = {"sale": set(), "rent": set()}
    sale_portals: dict[str, Portal] = {}
    rent_portals: dict[str, Portal] = {}

    for prof in _profiles(cfg, profile):
        for pname in prof.portals:
            portal = get_portal(pname)
            if portal is None:
                res.skipped_profiles.append(f"{prof.name}: portal {pname} — jeszcze nieobsługiwany")
                continue
            if prof.transaction == "sale":
                sale_portals[pname] = portal

                def store(items, prof=prof, pname=pname):
                    _store_page(session, cfg, prof, pname, items, now, res, seen)
            else:
                rent_portals[pname] = portal

                def store(items, prof=prof, pname=pname):
                    _store_rentals(session, prof, pname, items, now, res, seen_rentals)

            if pname in res.blocked_portals:
                continue
            if _scan_profile(session, prof, portal, fetcher, res, store):
                scanned[prof.transaction].add(pname)

    for pname, portal in sale_portals.items():
        if pname not in res.blocked_portals:
            _fetch_details(session, cfg, portal, fetcher, now, res)
            _fetch_phones(session, cfg, portal, fetcher, seen, now, res)
        res.details_pending += _pending(session, pname)

    if rent_portals:
        res.rent_scanned = True
        locate_rentals(session, cfg, geocoder, fetcher, rent_portals, now, res)

    res.deactivated = deactivate_stale(session, cfg, now, scanned["sale"] - res.blocked_portals)
    res.rentals_deactivated = deactivate_stale_rentals(
        session, cfg, now, scanned["rent"] - res.blocked_portals
    )
    if geocoder is not None:
        res.geocode_requests = geocoder.requests
    session.commit()
    if cfg.merge.enabled and sale_portals:
        from realestate.services.merge import auto_merge, find_candidates

        res.merge_candidates = find_candidates(session, cfg, now).open
        am = auto_merge(session, cfg, now)  # DATA-12
        res.auto_merged = am.merged
        res.errors += [f"scalanie automatyczne {e}" for e in am.errors]
        if am.merged:
            res.merge_candidates = find_candidates(session, cfg, now).open
    log.info("skan zakończony: %s", res)
    return res


def _scan_profile(
    session: Session,
    prof: SearchProfile,
    portal: Portal,
    fetcher: PageFetcher,
    res: ScanResult,
    store: Callable[[list[ListingSummary]], None],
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
            store(sp.items)
            session.commit()  # przerwanie skanu nie traci zapisanych stron
            checkpoint()  # JOB-03
            if not sp.items or sp.current_page >= sp.total_pages:
                break
    return any_ok


def _store_page(
    session: Session,
    cfg: AppConfig,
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
        attach_to = None
        if s.external_url:
            original = find_original(session, s.external_url)
            if original is None:
                res.copies_skipped += 1  # złapie je skan portalu oryginału
                continue
            attach_to = original.property
        lst, is_new, price_changed = upsert_summary(session, portal, s, now, attach_to)
        session.flush()
        if lst.id in seen:
            continue
        seen.add(lst.id)
        if is_new and attach_to is not None:
            res.copies_linked += 1
            lst.details_fetched_at = now  # opis i dane ma oryginał
        elif is_new:
            res.new += 1
        else:
            res.updated += 1
        if lst.details_fetched_at is None and s.detail is not None:
            # pełne dane już w wynikach (OLX) — bez otwierania strony ogłoszenia
            price_changed |= apply_detail(lst, s.detail, now, cfg.snapshot_dir)
            if cfg.scan.phones_from_description and set_phone_from_description(lst):
                res.phones_from_description += 1
        res.price_changes += price_changed
        if price_changed:
            res.changed_property_ids.add(lst.property_id)


def find_original(session: Session, url: str) -> Listing | None:
    """Ogłoszenie Otodom w bazie dla linku z kopii OLX (SCAN-10) — po kluczu `ID…` z adresu."""
    from realestate.portals.olx import otodom_key

    key = otodom_key(url)
    if key is None:
        return None
    q = select(Listing).where(Listing.portal == "otodom", Listing.url.like(f"%-{key}"))
    # LIKE w SQLite nie rozróżnia wielkości liter, a klucz tak — porównanie dokładne
    return next((x for x in session.scalars(q) if x.url.rstrip("/").endswith(f"-{key}")), None)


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
        if apply_detail(lst, detail, now, cfg.snapshot_dir):
            res.price_changes += 1
            res.changed_property_ids.add(lst.property_id)
        if cfg.scan.phones_from_description and set_phone_from_description(lst):
            res.phones_from_description += 1
        res.details_fetched += 1
        session.commit()
        checkpoint()


def _fetch_phones(
    session: Session,
    cfg: AppConfig,
    portal: Portal,
    fetcher: PageFetcher,
    seen: set[int],
    now: datetime,
    res: ScanResult,
) -> None:
    """SCAN-06: „pokaż numer” dla nowych ogłoszeń sprzedaży z tego przebiegu.

    Tylko gdy `scan.fetch_phones` i wtyczka ma `fetch_phone` (decyzja 0010: Otodom i OLX nie).
    Blokada portalu kończy pobieranie telefonów; wpis ręczny nie jest nadpisywany.
    """
    if not cfg.scan.fetch_phones or not supports_phone(portal) or not seen:
        return
    q = select(Listing).where(
        Listing.portal == portal.name,
        Listing.id.in_(seen),
        Listing.first_seen_at >= now,
        Listing.active.is_(True),
        or_(Listing.phone.is_(None), Listing.phone_source == "description"),
    )
    for lst in session.scalars(q.order_by(Listing.id)).all():
        try:
            raw = portal.fetch_phone(lst.portal_id, lst.url, fetcher)  # type: ignore[attr-defined]
        except PortalBlocked as e:
            res.errors.append(f"telefony: {e}")
            log.error("telefony — portal zablokowany: %s", e)
            return
        except (FetchError, ParseError) as e:
            log.warning("telefon %s: %s", lst.url, e)
            continue
        phone = normalize_phone(raw)
        if phone is not None:
            lst.phone, lst.phone_source = phone, "portal"
            res.phones_fetched += 1
        session.commit()
        checkpoint()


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


# --- najem (RENT-01, RENT-02) ----------------------------------------------------


def upsert_rental(
    session: Session, portal: str, s: ListingSummary, now: datetime
) -> tuple[Rental, bool, bool]:
    """(oferta, czy nowa, czy zmieniła się cena najmu) — RENT-01."""
    r = session.scalar(
        select(Rental).where(Rental.portal == portal, Rental.portal_id == s.portal_id)
    )
    if r is None:
        r = Rental(
            portal=portal,
            portal_id=s.portal_id,
            url=s.url,
            title=s.title,
            published_at=s.published_at,
            first_seen_at=now,
            last_seen_at=now,
            active=True,
            rent=s.price,
            admin_fee=s.admin_fee,
            area_m2=s.area_m2,
            rooms=s.rooms,
            street=s.street,
            building_no=s.building_no,
            district=s.district,
            city=s.city,
            is_business=s.is_business,
            map_radius_m=s.map_radius_m,
        )
        session.add(r)
        _locate_from_summary(r, s, now)
        return r, True, False
    r.last_seen_at = now
    r.active = True
    r.url = s.url
    r.title = s.title or r.title
    changed = s.price is not None and r.rent is not None and s.price != r.rent
    if s.price is not None:
        r.rent = s.price
    if s.admin_fee is not None:
        r.admin_fee = s.admin_fee
    for col in ("area_m2", "rooms"):
        if getattr(s, col) is not None:
            setattr(r, col, getattr(s, col))
    if (s.street, s.building_no, s.district) != (r.street, r.building_no, r.district):
        # zmieniony adres → ponowna lokalizacja
        r.street, r.building_no, r.district = s.street, s.building_no, s.district
        r.map_radius_m = s.map_radius_m
        r.geocoded_at = None
        r.needs_map = False
    _locate_from_summary(r, s, now)
    return r, False, changed


def _locate_from_summary(r: Rental, s: ListingSummary, now: datetime) -> None:
    """Dokładna pinezka już w wynikach (OLX, promień 0) — bez geokodowania."""
    if r.geocoded_at is None and s.lat is not None and s.lon is not None and s.map_radius_m == 0:
        _set_location(r, s.lat, s.lon, GeoPrecision.STREET, now)


def _store_rentals(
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
        if s.external_url:
            res.rentals_copies_skipped += 1  # kopia oferty z innego portalu (SCAN-10)
            continue
        r, is_new, changed = upsert_rental(session, portal, s, now)
        session.flush()
        if r.id in seen:
            continue
        seen.add(r.id)
        if is_new:
            res.rentals_new += 1
        else:
            res.rentals_updated += 1
        res.rentals_price_changes += changed


def rentals_for_average(cfg: AppConfig, now: datetime) -> ColumnElement[bool]:
    """Warunek RENT-02: oferta liczy się do średniej — aktywna albo widziana w ostatnich
    `rental.history_days` dniach — i nie jest ignorowana globalnie."""
    cutoff = now - timedelta(days=cfg.rental.history_days)
    return and_(
        Rental.ignored.is_(False),
        or_(Rental.active.is_(True), Rental.last_seen_at >= cutoff),
    )


def deactivate_stale_rentals(
    session: Session, cfg: AppConfig, now: datetime, portals: set[str]
) -> int:
    """RENT-02: niewidziane ponad `rental.inactive_after_days` → nieaktywne (dane zostają).

    Jak DATA-04 — tylko portale poprawnie przeskanowane w profilach najmu w tym przebiegu.
    """
    if not portals:
        return 0
    cutoff = now - timedelta(days=cfg.rental.inactive_after_days)
    r = session.execute(
        update(Rental)
        .where(Rental.portal.in_(portals), Rental.active.is_(True), Rental.last_seen_at < cutoff)
        .values(active=False)
    )
    session.expire_all()
    return r.rowcount or 0


# --- lokalizacja ofert najmu (GEO-01) -----------------------------------------------


def _locate_queue():
    return select(Rental).where(
        Rental.geocoded_at.is_(None), Rental.needs_map.is_(False), Rental.active.is_(True)
    )


def _map_queue(portal: str):
    return select(Rental).where(
        Rental.portal == portal,
        Rental.needs_map.is_(True),
        Rental.geocoded_at.is_(None),
        Rental.active.is_(True),
    )


def _set_location(r: Rental, lat, lon, precision, now: datetime) -> None:
    r.lat, r.lon, r.geo_precision = lat, lon, precision
    r.geocoded_at = now
    r.needs_map = False


def locate_rentals(
    session: Session,
    cfg: AppConfig,
    geocoder: Geocoder | None,
    fetcher: PageFetcher,
    portals: dict[str, Portal],
    now: datetime,
    res: ScanResult,
) -> None:
    """Współrzędne ofert najmu.

    1. Ulica (+ numer) → Nominatim (`building`/`street`).
    2. Brak ulicy lub ulica nieznaleziona → strona oferty, pinezka z mapy portalu: promień
       ≤ `geocode.portal_max_radius_m` → `street`; pinezka przybliżona (promień z wyników
       większy niż limit — bez otwierania strony) lub brak → Nominatim dla dzielnicy (`district`).
    Niedostępny Nominatim lub wyczerpany limit → oferty wymagające Nominatim czekają na kolejny
    przebieg; pinezki z mapy portalu są nadal pobierane (do `scan.max_rental_details_per_run`).
    """
    if geocoder is None:
        log.info("geokodowanie ofert najmu pominięte (brak geokodera)")
        res.rentals_locate_pending = _count_locate_pending(session)
        return
    max_r = cfg.geocode.portal_max_radius_m
    nominatim_off = False  # limit wyczerpany lub Nominatim niedostępny
    for r in session.scalars(
        _locate_queue().order_by(Rental.first_seen_at.desc(), Rental.id)
    ).all():
        approximate = r.map_radius_m is not None and r.map_radius_m > max_r
        if not r.street and not approximate:
            r.needs_map = True  # bez Nominatim: pinezka z mapy na stronie oferty
            session.commit()
            continue
        if nominatim_off:
            continue
        try:
            hit = None
            if r.street:
                hit = geocoder.geocode(
                    session,
                    street=r.street,
                    building_no=r.building_no,
                    city=r.city,
                    within_district=r.district,
                )
            if hit is not None:
                _set_location(r, hit.lat, hit.lon, hit.precision, now)
                res.rentals_located += 1
            elif approximate:
                _locate_district(session, geocoder, r, now, res)
            else:
                r.needs_map = True  # ulica nieznaleziona — spróbujemy z mapy
        except GeocodeBudgetExceeded as e:
            log.info("geokodowanie: %s — reszta w kolejce", e)
            nominatim_off = True
        except GeocodeUnavailable as e:
            res.errors.append(f"geokodowanie: {e}")
            log.error("geokodowanie: %s", e)
            nominatim_off = True
        session.commit()
        checkpoint()

    budget = cfg.scan.max_rental_details_per_run
    for pname, portal in portals.items():
        if pname in res.blocked_portals:
            continue
        for r in session.scalars(
            _map_queue(pname).order_by(Rental.first_seen_at.desc(), Rental.id)
        ).all():
            if res.rentals_map_fetched >= budget:
                break
            try:
                html = fetcher.get(r.url, portal=pname, expect=portal.page_marker)
                d = portal.parse_detail(html)
            except NotFound:
                r.active = False
                r.needs_map = False
                session.commit()
                continue
            except PortalBlocked as e:
                res.blocked_portals.add(pname)
                res.errors.append(f"najem — strona oferty: {e}")
                log.error("portal zablokowany: %s", e)
                break
            except (FetchError, ParseError) as e:
                res.errors.append(f"najem — strona oferty {r.url}: {e}")
                log.error("strona oferty najmu %s: %s", r.url, e)
                continue
            res.rentals_map_fetched += 1
            radius = d.map_radius_m if d.map_radius_m is not None else r.map_radius_m
            r.map_radius_m = radius
            exact = radius is not None and radius <= max_r
            if d.lat is not None and d.lon is not None and exact:
                _set_location(r, d.lat, d.lon, GeoPrecision.STREET, now)
                res.rentals_located += 1
            elif not nominatim_off:
                try:
                    _locate_district(session, geocoder, r, now, res)
                except (GeocodeBudgetExceeded, GeocodeUnavailable) as e:
                    log.info("geokodowanie dzielnicy: %s", e)
                    nominatim_off = True
            session.commit()
            checkpoint()

    res.rentals_locate_pending = _count_locate_pending(session)


def _locate_district(
    session: Session, geocoder: Geocoder, r: Rental, now: datetime, res: ScanResult
) -> None:
    hit = geocoder.geocode(session, street=None, district=r.district, city=r.city)
    if hit is None:
        _set_location(r, None, None, None, now)  # nie da się zlokalizować — bez ponawiania
    else:
        _set_location(r, hit.lat, hit.lon, hit.precision, now)
        res.rentals_located += 1


def _count_locate_pending(session: Session) -> int:
    q = (
        select(func.count())
        .select_from(Rental)
        .where(Rental.geocoded_at.is_(None), Rental.active.is_(True))
    )
    return session.scalar(q) or 0
