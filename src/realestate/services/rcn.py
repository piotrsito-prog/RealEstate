"""Synchronizacja Rejestru Cen Nieruchomości (RCN-01, RCN-02).

Źródło: WFS `ms:lokale` (GML 3.2) z filtrem FES 2.0 po powiecie (TERYT), funkcji lokalu
(`mieszkalna`) i dacie aktu (`rcn.sync_months`), stronicowanie `COUNT`/`STARTINDEX` z
sortowaniem po `gid` (stabilne strony). Zapasowo plik GeoPackage (`rcn_gpkg`). Rekordy są
aktualizowane po stabilnym ID (`<przestrzeń nazw>:<TRAN_LOKALNY_ID_IIP>:<LOK_ID_LOKALU>`);
nowe dostają `first_fetched_at` = czas synchronizacji. Transakcje bez punktu są geokodowane
po adresie (`LOK_ADRES`) przez Nominatim. Szczegóły: docs/knowledge/rcn.md.
"""

from __future__ import annotations

import hashlib
import logging
import random
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import GeoPrecision, Market, RcnTransaction
from realestate.geo import GeocodeBudgetExceeded, GeocodeUnavailable
from realestate.geo.crs import puwg92_to_wgs84

from .jobs import checkpoint

log = logging.getLogger(__name__)

NS = {
    "wfs": "http://www.opengis.net/wfs/2.0",
    "gml": "http://www.opengis.net/gml/3.2",
    "ms": "http://mapserver.gis.umn.edu/mapserver",
}
LAYER = "ms:lokale"
FUNCTION_RESIDENTIAL = "mieszkalna"
MARKETS = {"rynekPierwotny": Market.PRIMARY, "rynekWtorny": Market.SECONDARY}
ID_MAX = 100


class RcnError(RuntimeError):
    """Usługa RCN niedostępna lub odpowiedź niezrozumiała."""


# --- rekord ---------------------------------------------------------------------------


@dataclass
class RcnRecord:
    """Transakcja lokalu mieszkalnego — wspólna postać dla WFS i GeoPackage."""

    id: str
    teryt: str
    tran_key: str  # transakcja (kilka lokali → ten sam klucz)
    function: str | None
    deed_date: date | None
    version_id: str | None
    transaction_type: str | None
    market: Market | None
    price_gross: float | None
    nier_price: float | None
    unit_price_gross: float | None
    area_m2: float | None
    rooms: int | None
    floor: int | None
    share: float | None
    address_raw: str | None
    city: str | None
    street: str | None
    building_no: str | None
    lat: float | None
    lon: float | None
    unit_price_m2: float | None = None


def _num(v: Any) -> float | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def _int(v: Any) -> int | None:
    f = _num(v)
    return None if f is None else int(f)


def _str(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _date(v: Any) -> date | None:
    s = _str(v)
    if s is None:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def parse_share(v: Any) -> float | None:
    """Udział „1/2” → 0,5; „1/1” → 1."""
    s = _str(v)
    if s is None:
        return None
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)\s*", s)
    if m:
        a, b = _num(m.group(1)), _num(m.group(2))
        return a / b if a is not None and b else None
    return _num(s)


def parse_address(raw: str | None) -> tuple[str | None, str | None, str | None]:
    """`MSC:Warszawa;UL:ulica Geodezyjna;NR_PORZ:60A` → (miasto, ulica, numer).

    Przedrostek „ulica” jest pomijany (Nominatim i ogłoszenia go nie używają)."""
    if not raw:
        return None, None, None
    parts: dict[str, str] = {}
    for chunk in raw.split(";"):
        key, sep, value = chunk.partition(":")
        if sep and value.strip():
            parts[key.strip().upper()] = value.strip()
    street = parts.get("UL")
    if street:
        street = re.sub(r"^ulica\s+", "", street, flags=re.IGNORECASE)
    return parts.get("MSC"), street, parts.get("NR_PORZ")


def record_id(namespace: str | None, iip: str | None, lok_id: str | None, gid: str | None) -> str:
    """Stabilne ID: numer przestrzeni nazw (PL.PZGiK.5346.RCN → 5346), ID transakcji, ID lokalu.

    `gid` (numer wiersza serwera) tylko zastępczo, gdy brak ID lokalu."""
    ns = _str(namespace) or ""
    m = re.search(r"\.(\d+)\.", ns + ".")
    ns_short = m.group(1) if m else ns
    rid = f"{ns_short}:{_str(iip) or ''}:{_str(lok_id) or 'gid' + (_str(gid) or '')}"
    rid = rid.replace("/", "_")
    if len(rid) > ID_MAX:
        rid = "h:" + hashlib.sha1(rid.encode()).hexdigest()
    return rid


def record_from_props(props: dict[str, Any], point: tuple[float, float] | None) -> RcnRecord:
    """Pola `ms:lokale` (nazwy jak w WFS, wartości tekstowe) + punkt (lat, lon) → rekord."""
    p = {k.upper(): v for k, v in props.items()}
    address = _str(p.get("LOK_ADRES"))
    city, street, number = parse_address(address)
    ns, iip = _str(p.get("TRAN_PRZESTRZEN_NAZW")), _str(p.get("TRAN_LOKALNY_ID_IIP"))
    return RcnRecord(
        id=record_id(ns, iip, _str(p.get("LOK_ID_LOKALU")), _str(p.get("GID"))),
        teryt=_str(p.get("TERYT")) or "",
        tran_key=f"{ns}:{iip}",
        function=_str(p.get("LOK_FUNKCJA")),
        deed_date=_date(p.get("DOK_DATA")),
        version_id=_str(p.get("TRAN_WERSJA_ID")),
        transaction_type=_str(p.get("TRAN_RODZAJ_TRANS")),
        market=MARKETS.get(_str(p.get("TRAN_RODZAJ_RYNKU")) or ""),
        price_gross=_num(p.get("TRAN_CENA_BRUTTO")),
        nier_price=_num(p.get("NIER_CENA_BRUTTO")),
        unit_price_gross=_num(p.get("LOK_CENA_BRUTTO")),
        area_m2=_num(p.get("LOK_POW_UZYT")),
        rooms=_int(p.get("LOK_LICZBA_IZB")),
        floor=_int(p.get("LOK_NR_KOND")),
        share=parse_share(p.get("NIER_UDZIAL")),
        address_raw=address,
        city=city,
        street=street,
        building_no=number,
        lat=point[0] if point else None,
        lon=point[1] if point else None,
    )


def assign_unit_prices(records: list[RcnRecord]) -> None:
    """Cena/m² lokalu (RCN-03): cena lokalu / powierzchnia; bez ceny lokalu — cena
    nieruchomości lub transakcji, ale tylko gdy transakcja dotyczy jednego lokalu."""
    lokale = Counter(r.tran_key for r in records)
    for r in records:
        r.unit_price_m2 = None
        if not r.area_m2 or r.area_m2 <= 0:
            continue
        price = r.unit_price_gross if r.unit_price_gross and r.unit_price_gross > 0 else None
        if price is None and lokale[r.tran_key] == 1:
            for alt in (r.nier_price, r.price_gross):
                if alt and alt > 0:
                    price = alt
                    break
        if price is not None:
            r.unit_price_m2 = price / r.area_m2


# --- WFS ------------------------------------------------------------------------------


def months_ago(today: date, months: int) -> date:
    y, m = divmod(today.year * 12 + today.month - 1 - months, 12)
    m += 1
    days = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31,
            30, 31, 30, 31][m - 1]  # fmt: skip
    return date(y, m, min(today.day, days))


def fes_filter(teryt: str, since: date) -> str:
    """Filtr FES 2.0 (CQL_FILTER serwer ignoruje — knowledge/rcn.md)."""

    def eq(name: str, value: str) -> str:
        return (f"<fes:PropertyIsEqualTo><fes:ValueReference>{name}</fes:ValueReference>"
                f"<fes:Literal>{value}</fes:Literal></fes:PropertyIsEqualTo>")  # fmt: skip

    return (
        '<fes:Filter xmlns:fes="http://www.opengis.net/fes/2.0"><fes:And>'
        + eq("TERYT", teryt)
        + eq("LOK_FUNKCJA", FUNCTION_RESIDENTIAL)
        + "<fes:PropertyIsGreaterThanOrEqualTo><fes:ValueReference>DOK_DATA</fes:ValueReference>"
        f"<fes:Literal>{since.isoformat()}</fes:Literal></fes:PropertyIsGreaterThanOrEqualTo>"
        "</fes:And></fes:Filter>"
    )


def page_params(teryt: str, since: date, count: int, start: int) -> dict[str, str]:
    return {
        "SERVICE": "WFS",
        "REQUEST": "GetFeature",
        "VERSION": "2.0.0",
        "TYPENAMES": LAYER,
        "COUNT": str(count),
        "STARTINDEX": str(start),
        "SORTBY": "gid ASC",
        "FILTER": fes_filter(teryt, since),
    }


@dataclass
class WfsPage:
    features: list[tuple[dict[str, str | None], tuple[float, float] | None]]
    returned: int


def parse_page(content: bytes) -> WfsPage:
    """Strona GML: atrybuty (tekst) i punkt (lat, lon) każdego lokalu."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise RcnError(f"RCN: niepoprawny XML: {e}") from e
    if root.tag.endswith("ExceptionReport"):
        texts = [t.text or "" for t in root.iter() if t.tag.endswith("ExceptionText")]
        raise RcnError(f"RCN: błąd usługi: {' '.join(texts)[:300]}")
    features = []
    for member in root.iterfind("wfs:member", NS):
        for feat in member:
            props: dict[str, str | None] = {}
            point = None
            for ch in feat:
                name = ch.tag.rsplit("}", 1)[-1]
                if name == "boundedBy":
                    continue
                if name == "GEOMETRIA":
                    pos = ch.find(".//gml:pos", NS)
                    if pos is not None and pos.text:
                        # EPSG:2180 w GML (urn) — kolejność osi: północ, wschód
                        northing, easting = (float(x) for x in pos.text.split()[:2])
                        point = puwg92_to_wgs84(easting, northing)
                    continue
                tp = ch.find(".//gml:timePosition", NS)
                text = tp.text if tp is not None else ch.text
                props[name] = text.strip() if text and text.strip() else None
            features.append((props, point))
    returned = int(root.get("numberReturned") or len(features))
    return WfsPage(features=features, returned=returned)


class WfsClient:
    """Pobieranie stron WFS z ponowieniami i opóźnieniem między stronami (decyzja 0005)."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cfg = cfg
        self._sleep = sleep
        self.requests = 0
        self.client = httpx.Client(
            transport=transport,
            timeout=max(cfg.scan.timeout_s, 120),  # strona 1000 rekordów: kilka sekund
            headers={"User-Agent": cfg.geocode.user_agent},  # identyfikujący, bez danych osobowych
            follow_redirects=True,
        )

    def close(self) -> None:
        self.client.close()

    def _pause(self) -> None:
        lo, hi = self.cfg.scan.delay_s
        if hi > 0:
            self._sleep(random.uniform(lo, hi))

    def _get(self, url: str, params: dict[str, str]) -> bytes:
        attempts = self.cfg.scan.max_retries + 1
        last: Exception | None = None
        for i in range(attempts):
            if i:
                self._sleep(min(60.0, 5.0 * 2 ** (i - 1)))
            self.requests += 1
            try:
                r = self.client.get(url, params=params)
            except httpx.TransportError as e:  # serwer zdarza się zerwać połączenie
                last = e
                log.warning("RCN: błąd połączenia (próba %d/%d): %s", i + 1, attempts, e)
                continue
            if r.status_code >= 500 or r.status_code == 429:
                last = RcnError(f"HTTP {r.status_code}")
                log.warning("RCN: HTTP %s (próba %d/%d)", r.status_code, i + 1, attempts)
                continue
            if r.status_code != 200:
                raise RcnError(f"RCN: HTTP {r.status_code}: {r.text[:300]}")
            return r.content
        raise RcnError(f"RCN: usługa niedostępna po {attempts} próbach: {last}")

    def hits(self, teryt: str, since: date) -> int:
        """Liczba rekordów spełniających filtr (`RESULTTYPE=hits`)."""
        params = page_params(teryt, since, 1, 0)
        for key in ("COUNT", "STARTINDEX", "SORTBY"):
            params.pop(key)
        params["RESULTTYPE"] = "hits"
        content = self._get(self.cfg.rcn.wfs_url, params)
        m = re.search(rb'numberMatched="(\d+)"', content)
        if m is None:
            parse_page(content)  # komunikat błędu usługi, jeśli to ExceptionReport
            raise RcnError("RCN: odpowiedź hits bez numberMatched")
        return int(m.group(1))

    def pages(self, teryt: str, since: date) -> Iterator[WfsPage]:
        """Kolejne strony powiatu: `STARTINDEX` += `COUNT` aż do liczby rekordów z `hits`.

        Strona bywa krótsza niż `COUNT` także w środku (serwer pomija część rekordów strony —
        sprawdzone 2026-12-16 na powiecie 1418), więc niepełna strona nie oznacza końca.
        Z `SORTBY` serwer nie podaje linku `next`."""
        count = self.cfg.rcn.page_size
        total = self.hits(teryt, since)
        log.info("RCN %s: %d rekordów wg hits", teryt, total)
        for start in range(0, total, count):
            self._pause()
            params = page_params(teryt, since, count, start)
            yield parse_page(self._get(self.cfg.rcn.wfs_url, params))


# --- zapis ----------------------------------------------------------------------------


@dataclass
class SyncResult:
    teryt: list[str] = field(default_factory=list)
    source: str = "wfs"
    fetched: int = 0
    skipped: int = 0  # inna funkcja lokalu / poza oknem / poza powiatami (plik)
    added: int = 0
    updated: int = 0
    without_price_m2: int = 0
    without_location: int = 0
    geocoded: int = 0
    geocode_not_found: int = 0
    geocode_requests: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)


def _apply(t: RcnTransaction, r: RcnRecord, now: datetime) -> None:
    t.teryt = r.teryt
    t.deed_date = r.deed_date
    t.price_gross = r.price_gross
    t.unit_price_gross = r.unit_price_gross
    t.unit_price_m2 = r.unit_price_m2
    t.area_m2 = r.area_m2
    t.rooms = r.rooms
    t.floor = r.floor
    t.market = r.market
    t.transaction_type = r.transaction_type
    t.share = r.share
    t.version_id = r.version_id
    t.fetched_at = now
    if r.lat is not None and r.lon is not None:
        t.lat, t.lon = r.lat, r.lon
        t.geo_precision = GeoPrecision.BUILDING  # punkt budynku z RCN
        t.geocoded_at = now
    elif t.address_raw != r.address_raw:  # bez punktu, zmieniony adres → geokodowanie od nowa
        t.lat = t.lon = None
        t.geo_precision = None
        t.geocoded_at = None
    t.address_raw = r.address_raw
    t.city = r.city
    t.street = r.street
    t.building_no = r.building_no


def upsert(session: Session, records: Iterable[RcnRecord], now: datetime) -> tuple[int, int]:
    """Zapisz rekordy (RCN-02): istniejące aktualizowane, nowe z `first_fetched_at = now`."""
    records = list(records)
    ids = [r.id for r in records]
    existing: dict[str, RcnTransaction] = {}
    for i in range(0, len(ids), 500):
        q = select(RcnTransaction).where(RcnTransaction.id.in_(ids[i : i + 500]))
        existing.update((t.id, t) for t in session.scalars(q))
    added = updated = 0
    for r in records:
        t = existing.get(r.id)
        if t is None:
            t = RcnTransaction(id=r.id, first_fetched_at=now)
            session.add(t)
            existing[r.id] = t
            added += 1
        else:
            updated += 1
        _apply(t, r, now)
    session.flush()
    return added, updated


def _keep(r: RcnRecord, teryt: set[str], since: date) -> bool:
    return (
        r.teryt in teryt
        and (r.function or "").lower() == FUNCTION_RESIDENTIAL
        and r.deed_date is not None
        and r.deed_date >= since
    )


def store(
    session: Session, records: list[RcnRecord], teryt: Iterable[str], since: date,
    now: datetime, res: SyncResult,
) -> None:  # fmt: skip
    """Filtr (powiat, funkcja, okno), cena/m², zapis i liczniki."""
    keep = [r for r in records if _keep(r, set(teryt), since)]
    res.skipped += len(records) - len(keep)
    assign_unit_prices(keep)
    added, updated = upsert(session, keep, now)
    res.added += added
    res.updated += updated
    res.without_price_m2 += sum(1 for r in keep if r.unit_price_m2 is None)
    res.without_location += sum(1 for r in keep if r.lat is None)
    session.commit()


def geocode_missing(
    session: Session, cfg: AppConfig, geocoder: Any, since: date, now: datetime, res: SyncResult
) -> None:
    """Transakcje bez punktu: geokodowanie adresu (ulica + numer) przez Nominatim (RCN-01).

    Najnowsze akty najpierw; limit zapytań sieciowych — `geocoder` (rcn.max_geocode_per_run).
    Nieznaleziony adres oznaczany `geocoded_at` (bez ponawiania)."""
    q = (
        select(RcnTransaction)
        .where(
            RcnTransaction.lat.is_(None),
            RcnTransaction.geocoded_at.is_(None),
            RcnTransaction.street.is_not(None),
            RcnTransaction.deed_date >= since,
        )
        .order_by(RcnTransaction.deed_date.desc())
    )
    before = getattr(geocoder, "requests", 0)
    for t in session.scalars(q).all():
        try:
            g = geocoder.geocode(session, street=t.street, building_no=t.building_no,
                                 city=t.city or "Warszawa")  # fmt: skip
        except GeocodeBudgetExceeded:
            log.info("RCN: limit geokodowania w przebiegu — reszta w kolejnym")
            break
        except GeocodeUnavailable as e:
            res.errors.append(f"geokodowanie RCN: {e}")
            break
        t.geocoded_at = now
        if g is None:
            res.geocode_not_found += 1
        else:
            t.lat, t.lon, t.geo_precision = g.lat, g.lon, g.precision
            res.geocoded += 1
        session.commit()
        checkpoint()
    res.geocode_requests = getattr(geocoder, "requests", 0) - before


def sync(
    session: Session,
    cfg: AppConfig,
    client: WfsClient,
    *,
    geocoder: Any = None,
    teryt: list[str] | None = None,
    now: datetime | None = None,
    today: date | None = None,
    progress: Callable[[float], None] | None = None,
) -> SyncResult:
    """Synchronizacja z WFS: powiat po powiecie (błąd jednego nie zatrzymuje pozostałych)."""
    now = now or utcnow()
    since = months_ago(today or date.today(), cfg.rcn.sync_months)
    codes = teryt or list(cfg.rcn.teryt)
    res = SyncResult(teryt=codes)
    for i, code in enumerate(codes):
        records: list[RcnRecord] = []
        try:
            for page in client.pages(code, since):
                records += [record_from_props(p, pt) for p, pt in page.features]
                log.info("RCN %s: pobrano %d rekordów", code, len(records))
                checkpoint()
        except RcnError as e:
            res.errors.append(f"powiat {code}: {e}")
            log.error("RCN %s: %s", code, e)
            continue
        res.fetched += len(records)
        store(session, records, [code], since, now, res)
        log.info("RCN %s: zapisano %d rekordów", code, len(records))
        if progress:
            progress((i + 1) / len(codes))
    res.requests = client.requests
    if geocoder is not None:
        geocode_missing(session, cfg, geocoder, months_ago(today or date.today(), cfg.rcn.months),
                        now, res)  # fmt: skip
    return res


def import_file(
    session: Session,
    cfg: AppConfig,
    path: Any,
    *,
    geocoder: Any = None,
    teryt: list[str] | None = None,
    now: datetime | None = None,
    today: date | None = None,
) -> SyncResult:
    """Import paczki GeoPackage z geoportalu (RCN-01) — ta sama ścieżka zapisu co WFS."""
    from .rcn_gpkg import read_records

    now = now or utcnow()
    since = months_ago(today or date.today(), cfg.rcn.sync_months)
    codes = teryt or list(cfg.rcn.teryt)
    res = SyncResult(teryt=codes, source="file")
    records = list(read_records(path))
    res.fetched = len(records)
    store(session, records, codes, since, now, res)
    if geocoder is not None:
        geocode_missing(session, cfg, geocoder, months_ago(today or date.today(), cfg.rcn.months),
                        now, res)  # fmt: skip
    return res


def last_sync_at(session: Session) -> datetime | None:
    """Czas ostatniej synchronizacji = najnowsze `fetched_at` (RCN-02)."""
    return session.scalar(select(func.max(RcnTransaction.fetched_at)))


def is_new(t: RcnTransaction, last_sync: datetime | None) -> bool:
    """Transakcja „nowa”: pierwszy raz zobaczona w ostatniej synchronizacji (RCN-02)."""
    return last_sync is not None and t.first_fetched_at == last_sync
