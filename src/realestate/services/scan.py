"""Skan ofert sprzedaży i najmu (SCAN-02..06, SCAN-09, SCAN-10, DATA-03, DATA-04, DATA-07,
RENT-01, RENT-02, GEO-01).

Przebieg: dla każdego profilu i jego portali — strony wyników, filtr lokalny, zapis/aktualizacja
(`sale` → `listing`/`property`, `rent` → `rental`); potem kolejka szczegółów sprzedaży
(ogłoszenia bez `details_fetched_at`, maks. `scan.max_details_per_run` na przebieg), lokalizacja
ofert najmu (Nominatim, a dla ofert bez ulicy — mapa na stronie oferty); na końcu dezaktywacja
niewidzianych i wyszukanie kandydatów do scalenia (DATA-07).

Statystyka skanu (SCAN-11): na każdą parę (profil, portal) wiersz `scan_stat` — czasy,
strony, liczniki N F D S K W P (bilans N = F + D + S + K + W), parametry okna i limitu stron.

Portal, którego wyniki zawierają pełne dane ogłoszenia (OLX: `ListingSummary.detail`), nie
trafia do kolejki szczegółów. Kopie ogłoszeń z innego portalu (`external_url`, SCAN-10) nie
tworzą nieruchomości. Ogłoszenie z kluczem źródła (`source_ref`, DATA-14) dołącza do ogłoszenia
z tym samym kluczem albo do oryginału na portalu źródłowym; bez nich jest zapisywane zwykle.

Portal sortujący wyniki wg daty (`SearchPage.sorted_by_date`, SCAN-02): strona, na której
wszystkie zwykłe (niewyróżnione) pozycje są starsze niż okno profilu, jest ostatnią.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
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
    MergeCandidate,
    MergeState,
    PriceHistory,
    Property,
    Rental,
    ScanStat,
)
from realestate.fetch import FetchError, NotFound, PortalBlocked
from realestate.geo import GeocodeBudgetExceeded, Geocoder, GeocodeUnavailable
from realestate.portals import ListingDetail, ListingSummary, Portal, SearchPage, get_portal
from realestate.portals.base import (
    ParseError,
    detail_marker,
    extract_phone,
    fold,
    normalize_phone,
    parse_search_at,
    supports_phone,
)
from realestate.services.id_dates import IdDateScale, scale_for
from realestate.services.jobs import checkpoint

log = logging.getLogger(__name__)


class PageFetcher(Protocol):
    def get(self, url: str, *, portal: str, expect: str | None = None) -> str: ...


@dataclass
class PortalStat:
    """Liczniki skanu jednej pary (profil, portal) — SCAN-11, wiersz `scan_stat`."""

    profile: str
    portal: str
    transaction: str
    max_age_days: int | None = None
    portal_max_age_days: int | None = None
    max_pages: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    search_s: float = 0.0
    details_s: float = 0.0
    pages: int = 0
    pages_reported: int = 0
    page_limit_hit: bool = False
    fetched: int = 0  # N
    filtered: int = 0  # F
    known: int = 0  # D1
    reposted: int = 0  # D2
    cross_linked: int = 0  # S1 (najem: kopie z innego portalu pominięte)
    cross_merged: int = 0  # S2
    cross_possible: int = 0  # S? (w W)
    copies_skipped: int = 0  # K
    new: int = 0  # W
    details_fetched: int = 0
    errors: list[str] = field(default_factory=list)
    blocked: bool = False
    oldest_published_at: datetime | None = None
    newest_published_at: datetime | None = None
    oldest_new_published_at: datetime | None = None
    new_ids: set[int] = field(default_factory=set, repr=False)
    price_ids: set[int] = field(default_factory=set, repr=False)  # P — z różnych ogłoszeń

    @property
    def price_changes(self) -> int:
        return len(self.price_ids)

    @property
    def balanced(self) -> bool:
        """N = F + D + S + K + W."""
        return self.fetched == (
            self.filtered + self.known + self.reposted + self.cross_linked
            + self.cross_merged + self.copies_skipped + self.new
        )  # fmt: skip

    def accepted(self, published_at: datetime | None) -> None:
        if published_at is None:
            return
        if self.oldest_published_at is None or published_at < self.oldest_published_at:
            self.oldest_published_at = published_at
        if self.newest_published_at is None or published_at > self.newest_published_at:
            self.newest_published_at = published_at

    def added(self, listing_id: int, published_at: datetime | None) -> None:
        self.new += 1
        self.new_ids.add(listing_id)
        if published_at is not None and (
            self.oldest_new_published_at is None or published_at < self.oldest_new_published_at
        ):
            self.oldest_new_published_at = published_at


# pole wyniku pomijane w `job_run.summary` (nie-JSON) i w logu
_NO_SUMMARY = {"summary": False}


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
    # SCAN-11: statystyka per (profil, portal) i przypisanie ogłoszenia do pary
    portal_stats: dict[tuple[str, str], PortalStat] = field(
        default_factory=dict, repr=False, metadata=_NO_SUMMARY
    )
    stat_of: dict[int, tuple[str, str]] = field(
        default_factory=dict, repr=False, metadata=_NO_SUMMARY
    )

    def first_stat(self, portal: str, transaction: str) -> PortalStat | None:
        """Wiersz, do którego trafiają szczegóły/telefony/mapy portalu (pierwszy profil)."""
        return next(
            (s for s in self.portal_stats.values()
             if s.portal == portal and s.transaction == transaction),
            None,
        )  # fmt: skip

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
    if s.seller is not None and s.seller in profile.exclude_owner:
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
            published_at_estimated=s.published_at_estimated,
            first_seen_at=now,
            last_seen_at=now,
            active=True,
            agency_name=s.agency_name,
            is_business=s.is_business,
            source_ref=s.source_ref,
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
    lst.source_ref = s.source_ref or lst.source_ref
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
    if d.phone and lst.phone_source != "manual":
        # numer wprost w stronie ogłoszenia (Oferty.net) — wpis ręczny wygrywa (decyzja 0010)
        lst.phone, lst.phone_source = normalize_phone(d.phone) or d.phone, "portal"
    if d.is_business is not None:
        lst.is_business = d.is_business
    _apply_detail_date(lst, d)
    changed = _set_price(lst, d.price, now)
    if snapshot_dir is not None and d.raw:
        rel = Path(lst.portal) / f"{lst.portal_id}.json"
        path = snapshot_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d.raw, ensure_ascii=False), encoding="utf-8")
        lst.raw_snapshot_ref = rel.as_posix()
    lst.details_fetched_at = now
    return changed


def _apply_detail_date(lst: Listing, d: ListingDetail) -> None:
    """Data ze strony ogłoszenia (Adresowo, SCAN-02): dokładna zastępuje szacunek z ID;
    „ponad tydzień/miesiąc temu” tylko ogranicza szacunek z góry."""
    if d.published_at is not None:
        lst.published_at, lst.published_at_estimated = d.published_at, False
    elif d.published_before is not None and (
        lst.published_at is None or lst.published_at > d.published_before
    ):
        lst.published_at, lst.published_at_estimated = d.published_before, True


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
    run_id: int | None = None,
) -> ScanResult:
    """Skan wg profili. `run_id` — przebieg `job_run`, do którego należą wiersze `scan_stat`.

    Przerwanie (JOB-03, wyjątek) zapisuje statystykę do ostatniego punktu kontrolnego."""
    now = now or utcnow()
    res = ScanResult()
    try:
        _scan(session, cfg, fetcher, profile, now, geocoder, res)
    except BaseException:
        with suppress(Exception):
            session.rollback()
            save_stats(session, res, run_id, now)
        raise
    save_stats(session, res, run_id, now)
    log.info("skan zakończony: %s", res)
    return res


def _portal_window(portal: Portal, prof: SearchProfile) -> int | None:
    """Okno wieku wysłane do portalu (Otodom zaokrągla w górę); None — portal go nie dostaje."""
    fn = getattr(portal, "sent_max_age_days", None)
    return fn(prof) if fn is not None else None


def _scan(
    session: Session,
    cfg: AppConfig,
    fetcher: PageFetcher,
    profile: str | None,
    now: datetime,
    geocoder: Geocoder | None,
    res: ScanResult,
) -> None:
    seen: set[int] = set()
    seen_rentals: set[int] = set()
    scanned: dict[str, set[str]] = {"sale": set(), "rent": set()}
    sale_portals: dict[str, Portal] = {}
    rent_portals: dict[str, Portal] = {}
    scales: dict[str, IdDateScale | None] = {}  # SCAN-02: data z numeru ID (Adresowo)

    for prof in _profiles(cfg, profile):
        for pname in prof.portals:
            portal = get_portal(pname)
            if portal is None:
                res.skipped_profiles.append(f"{prof.name}: portal {pname} — jeszcze nieobsługiwany")
                continue
            key = (prof.name, pname)
            st = res.portal_stats.setdefault(
                key,
                PortalStat(
                    profile=prof.name, portal=pname, transaction=prof.transaction,
                    max_age_days=prof.max_age_days,
                    portal_max_age_days=_portal_window(portal, prof), max_pages=prof.max_pages,
                ),
            )  # fmt: skip
            if prof.transaction == "sale":
                sale_portals[pname] = portal
                if pname not in scales and getattr(portal, "id_dated", False):
                    scales[pname] = scale_for(session, pname, fallback=portal)

                def store(items, prof=prof, pname=pname, st=st):
                    _estimate_dates(items, scales.get(pname), now)
                    _store_page(session, cfg, prof, pname, items, now, res, seen, st)
            else:
                rent_portals[pname] = portal

                def store(items, prof=prof, pname=pname, st=st):
                    _store_rentals(session, prof, pname, items, now, res, seen_rentals, st)

            if pname in res.blocked_portals:
                st.blocked = True
                continue
            st.started_at = utcnow()
            t0, n_err = time.monotonic(), len(res.errors)
            ok = _scan_profile(session, prof, portal, fetcher, res, store, st, now)
            st.search_s += time.monotonic() - t0
            st.errors += res.errors[n_err:]
            st.finished_at = utcnow()
            if ok:
                scanned[prof.transaction].add(pname)

    for pname, portal in sale_portals.items():
        if pname not in res.blocked_portals:
            st = res.first_stat(pname, "sale")
            t0, n_err, n_det = time.monotonic(), len(res.errors), res.details_fetched
            _fetch_details(session, cfg, portal, fetcher, now, res)
            _fetch_phones(session, cfg, portal, fetcher, seen, now, res)
            if st is not None:
                st.details_s += time.monotonic() - t0
                st.details_fetched += res.details_fetched - n_det
                st.errors += res.errors[n_err:]
                st.finished_at = utcnow()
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
        classify_new(session, res)
    for st in res.portal_stats.values():
        st.blocked = st.blocked or st.portal in res.blocked_portals


# --- statystyka skanu (SCAN-11) ---------------------------------------------------


def classify_new(session: Session, res: ScanResult) -> None:
    """Po scaleniu automatycznym: nowe ogłoszenie przeniesione do starszej nieruchomości
    → D2 (jest tam ogłoszenie tego samego portalu) albo S2 (tylko innych portali); nowe
    z otwartym kandydatem do scalenia z ogłoszeniem innego portalu → S? (zostaje w W)."""
    for st in res.portal_stats.values():
        if st.transaction != "sale" or not st.new_ids:
            continue
        for lid in sorted(st.new_ids):
            lst = session.get(Listing, lid)
            if lst is None:
                continue
            moved = lst.origin_property_id is not None and lst.origin_property_id != lst.property_id
            if moved:
                others = [x for x in lst.property.listings if x.id != lid]
                if any(x.portal == lst.portal for x in others):
                    st.reposted += 1
                elif others:
                    st.cross_merged += 1
                else:
                    continue
                st.new -= 1
                st.new_ids.discard(lid)
            elif _possible_cross(session, lst):
                st.cross_possible += 1


def _possible_cross(session: Session, lst: Listing) -> bool:
    pid = lst.property_id
    q = select(MergeCandidate).where(
        MergeCandidate.state == MergeState.OPEN,
        or_(MergeCandidate.property_a_id == pid, MergeCandidate.property_b_id == pid),
    )
    for c in session.scalars(q):
        other_id = c.property_b_id if c.property_a_id == pid else c.property_a_id
        other = session.get(Property, other_id)
        if other is not None and any(x.portal != lst.portal for x in other.listings):
            return True
    return False


def save_stats(session: Session, res: ScanResult, run_id: int | None, now: datetime) -> None:
    """Zapisz wiersze `scan_stat` (SCAN-11)."""
    for st in res.portal_stats.values():
        if not st.balanced:
            log.warning("statystyka skanu %s/%s: bilans N się nie zgadza", st.profile, st.portal)
        session.add(
            ScanStat(
                job_run_id=run_id, scan_at=now, profile=st.profile, portal=st.portal,
                transaction=st.transaction, started_at=st.started_at,
                finished_at=st.finished_at, search_s=round(st.search_s, 3),
                details_s=round(st.details_s, 3), pages=st.pages,
                pages_reported=st.pages_reported if st.pages else None,
                page_limit_hit=st.page_limit_hit, fetched=st.fetched, filtered=st.filtered,
                known=st.known, reposted=st.reposted, cross_linked=st.cross_linked,
                cross_merged=st.cross_merged, cross_possible=st.cross_possible,
                copies_skipped=st.copies_skipped, new=st.new, price_changes=st.price_changes,
                details_fetched=st.details_fetched, errors=list(st.errors), blocked=st.blocked,
                max_age_days=st.max_age_days, portal_max_age_days=st.portal_max_age_days,
                max_pages=st.max_pages, oldest_published_at=st.oldest_published_at,
                newest_published_at=st.newest_published_at,
                oldest_new_published_at=st.oldest_new_published_at,
            )
        )  # fmt: skip
    if res.portal_stats:
        session.commit()


def _scan_profile(
    session: Session,
    prof: SearchProfile,
    portal: Portal,
    fetcher: PageFetcher,
    res: ScanResult,
    store: Callable[[list[ListingSummary]], None],
    st: PortalStat | None = None,
    now: datetime | None = None,
) -> bool:
    """Strony wyników profilu. True — co najmniej jedna strona pobrana poprawnie."""
    st = st or PortalStat(prof.name, portal.name, prof.transaction)
    now = now or utcnow()
    any_ok = False
    try:
        urls = portal.search_urls(prof)
    except ValueError as e:
        res.errors.append(f"{prof.name}: {e}")
        return False
    seen_ids: set[str] = set()  # ID z poprzednich stron tego profilu i portalu
    for base in urls:
        reported: int | None = None
        for page in range(1, prof.max_pages + 1):
            url = portal.page_url(base, page)
            try:
                html = fetcher.get(url, portal=portal.name, expect=portal.page_marker)
                sp = parse_search_at(portal, html, now)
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
            ids = {s.portal_id for s in sp.items}
            if page > 1 and ids and ids <= seen_ids:
                # strona poza zakresem: portal zwraca znów stronę 1 (Adresowo) — koniec listy
                log.info("strona %s powtarza wcześniejsze pozycje — koniec listy", url)
                break
            seen_ids |= ids
            res.pages += 1
            st.pages += 1
            if reported is None:
                reported = sp.total_pages
                st.pages_reported += reported
                if sp.truncated:
                    st.page_limit_hit = True  # licznik portalu ponad limit jego stron
            store(sp.items)
            session.commit()  # przerwanie skanu nie traci zapisanych stron
            checkpoint()  # JOB-03
            if not sp.items or sp.current_page >= sp.total_pages:
                break
            if _beyond_window(sp, prof, now):
                # SCAN-02: kolejne strony tylko starsze — koniec bez `page_limit_hit`
                log.info("strona %s: zwykłe pozycje poza oknem %s dni — koniec listy", url,
                         prof.max_age_days)  # fmt: skip
                break
        else:
            st.page_limit_hit = True  # `max_pages` stron, a portal ma kolejne
    return any_ok


def _beyond_window(sp: SearchPage, prof: SearchProfile, now: datetime) -> bool:
    """Lista wg daty: wszystkie zwykłe (niewyróżnione) pozycje strony starsze niż okno."""
    if not sp.sorted_by_date or prof.max_age_days is None:
        return False
    regular = [x for x in sp.items if not x.promoted]
    cutoff = now - timedelta(days=prof.max_age_days)
    return bool(regular) and all(
        x.published_at is not None and x.published_at < cutoff for x in regular
    )


def _estimate_dates(items: list[ListingSummary], scale: IdDateScale | None, now: datetime) -> None:
    """SCAN-02: pozycje bez daty (Adresowo) dostają szacunek z numeru ID — filtr wieku
    działa przed pobraniem szczegółów. Bez kalibracji (pierwszy skan) daty brak."""
    if scale is None:
        return
    for s in items:
        if s.published_at is None and s.portal_id.isdigit():
            s.published_at = scale.estimate(int(s.portal_id), now)
            s.published_at_estimated = True


def _store_page(
    session: Session,
    cfg: AppConfig,
    prof: SearchProfile,
    portal: str,
    items: Iterable[ListingSummary],
    now: datetime,
    res: ScanResult,
    seen: set[int],
    st: PortalStat | None = None,
) -> None:
    st = st or PortalStat(prof.name, portal, prof.transaction)
    for s in items:
        st.fetched += 1
        if not matches(prof, s, now):
            res.filtered_out += 1
            st.filtered += 1
            continue
        st.accepted(s.published_at)
        attach_to = None
        repost = False
        if s.external_url:
            original = find_original(session, s.external_url)
            if original is None:
                res.copies_skipped += 1  # złapie je skan portalu oryginału
                st.copies_skipped += 1
                continue
            attach_to = original.property
        elif s.source_ref:
            # DATA-14: ta sama oferta pod innym ID (ponowny eksport) lub kopia z portalu źródła;
            # bez dopasowania — zwykłe ogłoszenie (SCAN-10)
            original = find_by_source_ref(session, s.source_ref, portal, s.portal_id)
            if original is not None:
                attach_to = original.property
                repost = original.portal == portal
        lst, is_new, price_changed = upsert_summary(session, portal, s, now, attach_to)
        session.flush()
        if is_new and repost:
            st.reposted += 1  # D2
        elif is_new and attach_to is not None:
            st.cross_linked += 1  # S1
        elif is_new:
            st.added(lst.id, s.published_at)  # W (D2/S2 — po scaleniu)
        else:
            st.known += 1  # D1 (także drugi raz w tym skanie)
        res.stat_of.setdefault(lst.id, (st.profile, st.portal))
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
            st.price_ids.add(lst.id)


def find_original(session: Session, url: str) -> Listing | None:
    """Ogłoszenie Otodom w bazie dla linku z kopii OLX (SCAN-10) — po kluczu `ID…` z adresu."""
    from realestate.portals.olx import otodom_key

    key = otodom_key(url)
    if key is None:
        return None
    q = select(Listing).where(Listing.portal == "otodom", Listing.url.like(f"%-{key}"))
    # LIKE w SQLite nie rozróżnia wielkości liter, a klucz tak — porównanie dokładne
    return next((x for x in session.scalars(q) if x.url.rstrip("/").endswith(f"-{key}")), None)


def find_by_source_ref(session: Session, ref: str, portal: str, portal_id: str) -> Listing | None:
    """DATA-14: najstarsze inne ogłoszenie z tym samym kluczem źródła; inaczej oryginał na
    portalu źródłowym (`gratka:<id>` → ogłoszenie `gratka` o ID `<id>`, gdy portal jest w bazie)."""
    other = ~and_(Listing.portal == portal, Listing.portal_id == portal_id)
    q = select(Listing).where(Listing.source_ref == ref, other)
    hit = session.scalars(q.order_by(Listing.first_seen_at, Listing.id).limit(1)).first()
    src, _, src_id = ref.partition(":")
    if hit is None and src_id and ":" not in src_id and src != portal:
        hit = session.scalar(
            select(Listing).where(Listing.portal == src, Listing.portal_id == src_id)
        )
    return hit


def _queue(portal: str):
    return select(Listing).where(
        Listing.portal == portal,
        Listing.details_fetched_at.is_(None),
        Listing.active.is_(True),
    )


def _pending(session: Session, portal: str) -> int:
    return session.scalar(select(func.count()).select_from(_queue(portal).subquery())) or 0


def fetch_property_details(
    session: Session, cfg: AppConfig, prop: Property, fetcher: PageFetcher,
    now: datetime | None = None,
) -> list[str]:  # fmt: skip
    """SCAN-05, LLM-03: szczegóły aktywnych ogłoszeń nieruchomości bez nich — na żądanie,
    przed analizą jednej nieruchomości (skan pobiera je z limitem `max_details_per_run`).
    Zwraca błędy pobierania."""
    now = now or utcnow()
    errors: list[str] = []
    todo = [x for x in prop.listings if x.active and x.details_fetched_at is None]
    for lst in todo:
        portal = get_portal(lst.portal)
        if portal is None:
            continue
        try:
            html = fetcher.get(lst.url, portal=portal.name, expect=detail_marker(portal))
            detail = portal.parse_detail(html)
        except NotFound:
            log.info("ogłoszenie usunięte: %s", lst.url)
            lst.details_fetched_at = now
            lst.active = False
            session.commit()
            continue
        except (PortalBlocked, FetchError, ParseError) as e:
            errors.append(f"szczegóły {lst.url}: {e}")
            log.error("szczegóły %s: %s", lst.url, e)
            continue
        apply_detail(lst, detail, now, cfg.snapshot_dir)
        if cfg.scan.phones_from_description:
            set_phone_from_description(lst)
        session.commit()
    return errors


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
    order = [Listing.first_seen_at.desc(), Listing.published_at.desc(), Listing.id.desc()]
    if getattr(portal, "id_dated", False):
        # numer ID rośnie w czasie (Adresowo) — najpierw najnowsze ogłoszenia
        order[1:1] = [func.length(Listing.portal_id).desc(), Listing.portal_id.desc()]
    queue = session.scalars(_queue(portal.name).order_by(*order).limit(limit)).all()
    for lst in queue:
        try:
            html = fetcher.get(lst.url, portal=portal.name, expect=detail_marker(portal))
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
            key = res.stat_of.get(lst.id)
            st = res.portal_stats.get(key) if key else res.first_stat(portal.name, "sale")
            if st is not None:
                st.price_ids.add(lst.id)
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
    st: PortalStat | None = None,
) -> None:
    st = st or PortalStat(prof.name, portal, prof.transaction)
    for s in items:
        st.fetched += 1
        if not matches(prof, s, now):
            res.filtered_out += 1
            st.filtered += 1
            continue
        st.accepted(s.published_at)
        if s.external_url:
            res.rentals_copies_skipped += 1  # kopia oferty z innego portalu (SCAN-10)
            st.cross_linked += 1  # S: oferta jest w portalu oryginału
            continue
        r, is_new, changed = upsert_rental(session, portal, s, now)
        session.flush()
        if is_new:
            st.added(r.id, s.published_at)
        else:
            st.known += 1
        if r.id in seen:
            continue
        seen.add(r.id)
        if is_new:
            res.rentals_new += 1
        else:
            res.rentals_updated += 1
        res.rentals_price_changes += changed
        if changed:
            st.price_ids.add(r.id)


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
        st = res.first_stat(pname, "rent")
        t0, n_err, n_map = time.monotonic(), len(res.errors), res.rentals_map_fetched
        nominatim_off = _fetch_rental_maps(
            session, geocoder, fetcher, pname, portal, budget, max_r, now, res, nominatim_off
        )
        if st is not None:
            st.details_s += time.monotonic() - t0
            st.details_fetched += res.rentals_map_fetched - n_map
            st.errors += res.errors[n_err:]
            st.finished_at = utcnow()

    res.rentals_locate_pending = _count_locate_pending(session)


def _fetch_rental_maps(
    session: Session,
    geocoder: Geocoder,
    fetcher: PageFetcher,
    pname: str,
    portal: Portal,
    budget: int,
    max_r: float,
    now: datetime,
    res: ScanResult,
    nominatim_off: bool,
) -> bool:
    """Pinezki z mapy na stronach ofert najmu jednego portalu. Zwraca `nominatim_off`."""
    for r in session.scalars(
        _map_queue(pname).order_by(Rental.first_seen_at.desc(), Rental.id)
    ).all():
        if res.rentals_map_fetched >= budget:
            break
        try:
            html = fetcher.get(r.url, portal=pname, expect=detail_marker(portal))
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
    return nominatim_off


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
