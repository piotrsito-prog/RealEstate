"""Ręczne zarządzanie ofertami najmu nieruchomości (RENT-05).

Wykluczenie dla nieruchomości, ignorowanie globalne, dodanie oferty po linku. Każda zmiana
przelicza analizę dotkniętych nieruchomości (CALC-08). Wykluczenia i ręczne powiązania
przetrwają ponowne dopasowanie (`matching.match_property`). Wariant `split` (RENT-06) — te
same akcje na próbie „po podziale” (osobne powiązania).
"""

from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import GeoPrecision, Property, Rental
from realestate.fetch import FetchError, NotFound, PortalBlocked
from realestate.geo import GeocodeBudgetExceeded, Geocoder, GeocodeUnavailable, haversine_m
from realestate.portals import get_portal
from realestate.portals.base import ParseError, detail_marker

from .matching import Variant, link_class, links_of
from .properties import effective_value
from .recalc import RecalcResult, recalc
from .scan import PageFetcher

log = logging.getLogger(__name__)

PORTAL_HOSTS = {"otodom.pl": "otodom", "olx.pl": "olx"}


class RentalAdminError(ValueError):
    pass


def _link(prop: Property, rental_id: int, variant: Variant = "whole"):
    for link in links_of(prop, variant):
        if link.rental_id == rental_id:
            return link
    raise RentalAdminError(f"Oferta {rental_id} nie jest powiązana z nieruchomością {prop.id}")


def set_excluded(
    session: Session, cfg: AppConfig, prop: Property, rental_id: int, excluded: bool,
    now: datetime | None = None, variant: Variant = "whole",
) -> RecalcResult:  # fmt: skip
    """Wyklucz / przywróć ofertę w porównaniu dla tej nieruchomości."""
    _link(prop, rental_id, variant).excluded = excluded
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)


def set_ignored(
    session: Session, cfg: AppConfig, rental_id: int, ignored: bool, now: datetime | None = None
) -> RecalcResult:
    """Ignoruj ofertę globalnie (np. pokój zamiast mieszkania) albo przywróć; przelicz."""
    rental = session.get(Rental, rental_id)
    if rental is None:
        raise RentalAdminError(f"Brak oferty najmu {rental_id}")
    rental.ignored = ignored
    # ignorowanie: przelicz powiązane; przywrócenie: oferta może pasować do wielu — wszystkie
    ids = (
        sorted({x.property_id for x in [*rental.property_links, *rental.split_links]})
        if ignored
        else None
    )
    session.commit()
    return recalc(session, cfg, ids, now)


def link_rentals(
    session: Session, cfg: AppConfig, prop: Property, rental_ids: list[int],
    now: datetime | None = None, variant: Variant = "whole",
) -> RecalcResult:  # fmt: skip
    """Dodaj oferty z bazy do porównania (np. z mapy — WEB-12): powiązanie ręczne, przelicz."""
    plat, plon = effective_value(prop, "lat"), effective_value(prop, "lon")
    links, cls = links_of(prop, variant), link_class(variant)
    existing = {link.rental_id: link for link in links}
    for rid in dict.fromkeys(rental_ids):
        r = session.get(Rental, rid)
        if r is None:
            raise RentalAdminError(f"Brak oferty najmu {rid}")
        link = existing.get(rid)
        if link is None:
            link = cls(property_id=prop.id, rental_id=rid, auto=False)
            links.append(link)
            existing[rid] = link
        link.manual, link.excluded = True, False
        if None not in (plat, plon, r.lat, r.lon):
            link.distance_m = haversine_m(float(plat), float(plon), r.lat, r.lon)
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)


def unlink(
    session: Session, cfg: AppConfig, prop: Property, rental_id: int,
    now: datetime | None = None, variant: Variant = "whole",
) -> RecalcResult:  # fmt: skip
    """Usuń ofertę z porównania: dodana tylko ręcznie — powiązanie usuwane; dopasowana
    automatycznie — wykluczona (inaczej wróciłaby przy następnym dopasowaniu)."""
    link = _link(prop, rental_id, variant)
    if link.manual and not link.auto:
        links_of(prop, variant).remove(link)
    else:
        link.excluded, link.manual = True, False
    session.commit()
    return recalc(session, cfg, [prop.id], now, any_state=True)


def portal_for_url(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    for suffix, name in PORTAL_HOSTS.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    raise RentalAdminError(f"Nieobsługiwany portal: {host or url}")


def add_by_url(
    session: Session,
    cfg: AppConfig,
    prop: Property,
    url: str,
    fetcher: PageFetcher,
    geocoder: Geocoder | None = None,
    now: datetime | None = None,
    variant: Variant = "whole",
) -> tuple[Rental, RecalcResult]:
    """Pobierz ofertę najmu po linku, zapisz `rental` i powiąż ręcznie (`manual = true`)."""
    now = now or utcnow()
    pname = portal_for_url(url)
    portal = get_portal(pname)
    if portal is None:
        raise RentalAdminError(f"Brak wtyczki portalu {pname}")
    try:
        d = portal.parse_detail(fetcher.get(url, portal=pname, expect=detail_marker(portal)))
    except NotFound as e:
        raise RentalAdminError("Oferta nie istnieje (404)") from e
    except (PortalBlocked, FetchError, ParseError) as e:
        raise RentalAdminError(f"Nie udało się pobrać oferty: {e}") from e
    if d.price is None:
        raise RentalAdminError("Strona nie zawiera ceny najmu")

    r = session.scalar(
        select(Rental).where(Rental.portal == pname, Rental.portal_id == d.portal_id)
    )
    if r is None:
        r = Rental(portal=pname, portal_id=d.portal_id, first_seen_at=now)
        session.add(r)
    r.url = url.split("?")[0]
    r.title = d.title
    r.last_seen_at = now
    r.active = True
    r.rent = d.price
    r.admin_fee = d.admin_fee
    r.area_m2 = d.area_m2
    r.rooms = d.rooms
    r.street, r.building_no, r.district, r.city = d.street, d.building_no, d.district, d.city
    r.is_business = d.is_business
    r.map_radius_m = d.map_radius_m
    _locate(session, cfg, r, d.lat, d.lon, geocoder, now)

    session.flush()  # ID oferty przed powiązaniem
    try:
        link = _link(prop, r.id, variant)
    except RentalAdminError:
        link = link_class(variant)(property_id=prop.id, rental_id=r.id, auto=False)
        session.add(link)
        links_of(prop, variant).append(link)
    link.manual, link.excluded = True, False
    plat, plon = effective_value(prop, "lat"), effective_value(prop, "lon")
    if None not in (plat, plon, r.lat, r.lon):
        link.distance_m = haversine_m(float(plat), float(plon), r.lat, r.lon)
    session.commit()
    log.info("dodano ręcznie ofertę najmu %s do nieruchomości %s", r.portal_id, prop.id)
    return r, recalc(session, cfg, [prop.id], now, any_state=True)


def _locate(session, cfg, r: Rental, lat, lon, geocoder, now) -> None:
    exact = r.map_radius_m is not None and r.map_radius_m <= cfg.geocode.portal_max_radius_m
    if lat is not None and lon is not None and exact:
        r.lat, r.lon, r.geo_precision = lat, lon, GeoPrecision.STREET
    elif geocoder is not None:
        try:
            hit = geocoder.geocode(session, street=r.street, building_no=r.building_no,
                                   district=r.district, city=r.city,
                                   within_district=r.district)  # fmt: skip
        except (GeocodeBudgetExceeded, GeocodeUnavailable) as e:
            log.warning("geokodowanie oferty najmu: %s", e)
            hit = None
        if hit is not None:
            r.lat, r.lon, r.geo_precision = hit.lat, hit.lon, hit.precision
    r.geocoded_at = now
    r.needs_map = False
