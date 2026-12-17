"""Oferty.net: adresy wyszukiwań i parsowanie HTML (SCAN-13).

Portal Grupy Morizon-Gratka; agreguje eksporty biur (CRM przez domy.pl), deweloperów i ogłoszenia
prywatne z Gratki. HTML po stronie serwera, zwykły GET (rozpoznanie 2026-12-17,
docs/knowledge/oferty-net.md).

- Filtry w adresie: transakcja, cena, metraż, okno dodania (1/7/30/90/180/360 dni), typ
  ogłoszeniodawcy (`ps[owner][]`, wartości łączone przez OR), dzielnice (`text_queue[]`, lista).
  Pokoje i cena/m² — filtr lokalny.
- Sortowanie wg daty dodania (`added_at_desc`): najpierw wyróżnione (`highlight`, strona 1),
  potem zwykłe od najnowszych (`sorted_by_date` — wczesny koniec listy, SCAN-02).
- Strona: 19 ofert + wiersz reklamy; licznik „Znaleziono N” nieco zawyżony.
- Klucz źródła (`source_ref`, SCAN-10/DATA-14): `gratka:<id>` (ogłoszenia prywatne z Gratki),
  `domy:<konto biura>:<numer CRM>` (konto z adresu miniatury), `domy:f-<id>` (deweloperzy).
  Same numery CRM („NET-102”) nie są unikalne między biurami.
- Współrzędne ze strony ogłoszenia (`data-prc`): 0 — dokładne; -1 (Gratka) i 3 (dzielnica)
  — pomijane (geokodowanie ulicy lub dzielnicy).
"""

from __future__ import annotations

import base64
import math
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from selectolax.lexbor import LexborHTMLParser, LexborNode

from realestate.config import SearchProfile
from realestate.db.base import utcnow
from realestate.db.models import Heating, Market, Renovation

from .base import (
    ListingDetail,
    ListingSummary,
    ParseError,
    SearchPage,
    fold,
    normalize_phone,
    register,
    split_street,
)
from .warsaw_areas import DISTRICTS, district_of, district_of_slug

BASE = "https://www.oferty.net"
SEARCH = f"{BASE}/mieszkania/szukaj"
TRANSACTIONS = {"sale": "1", "rent": "2"}
#: okna „dodane w ciągu …” (`ps[date_filter]=added_at_N`)
DATE_FILTERS = (1, 7, 30, 90, 180, 360)
#: typ ogłoszeniodawcy → wartości `ps[owner][]` (1 agencje, 4 bezpośrednie, 2 deweloperzy,
#: 128 gminy); „33” (agencje bez prowizji) to podzbiór agencji — pomijany
OWNER_CODES = {"agency": ("1",), "private": ("4",), "developer": ("2",), "municipality": ("128",)}
PAGE_ITEMS = 19
#: promień pinezki niedokładnej (`data-prc` ≠ 0: Gratka — punkt ~500 m od ulicy albo środek
#: miasta; 3 — środek dzielnicy); > `geocode.portal_max_radius_m` → geokodowanie
APPROX_RADIUS_M = 2000.0
CITY_SLUGS = {"warszawa": "Warszawa"}
#: sufiks adresu ogłoszenia → typ ogłoszeniodawcy
URL_SELLER = {"ba": "agency", "fb": "private", "bd": "developer"}
ICON_SELLER = {"Oferta bezpośrednia": "private", "Oferta z rynku pierwotnego": "developer"}
ADVERT_SELLER = {"agencja": "agency", "deweloper": "developer", "dodane": "private"}

_NUM = re.compile(r"\d[\d\s\xa0]*(?:[.,]\d+)?")
_TOTAL = re.compile(r"Znaleziono\s*<b>\s*([\d\s\xa0]+)\s*</b>")
_ADDED = re.compile(
    r"dodano:\s*(?:(dziś|wczoraj)(?:\s*o\s*(\d{1,2}):(\d{2}))?|(\d{2})-(\d{2})-(\d{4}))"
)
_ID_URL = re.compile(r",(\d+)(?:[/?#]|$)")
_SELLER_URL = re.compile(r"-([a-z]{2}),\d+(?:[/?#]|$)")
_THUMB = re.compile(r"/thumbnail/([A-Za-z0-9+/=_-]+?)/\d+/\d+/\d+/thumbnail\.")
_INVESTMENT = re.compile(r"/inwestycja/[^\"',]*,(\d+)")


def _num(text: str | None) -> float | None:
    if not text:
        return None
    m = _NUM.search(text)
    if not m:
        return None
    return float(re.sub(r"[\s\xa0]", "", m.group(0)).replace(",", "."))


def _int(text: str | None) -> int | None:
    v = _num(text)
    return None if v is None else int(v)


def _text(node: LexborNode | None) -> str:
    if node is None:
        return ""
    return re.sub(r"\s+", " ", node.text(separator=" ")).replace("\xa0", " ").strip()


# --- czas -------------------------------------------------------------------------------


def _last_sunday(year: int, month: int) -> datetime:
    d = datetime(year, month + 1, 1) - timedelta(days=1) if month < 12 else datetime(year, 12, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def warsaw_offset(utc: datetime) -> timedelta:
    """Przesunięcie czasu Warszawy (CET/CEST) dla chwili UTC — bez bazy stref (Windows)."""
    start = _last_sunday(utc.year, 3).replace(hour=1)  # 01:00 UTC
    end = _last_sunday(utc.year, 10).replace(hour=1)
    return timedelta(hours=2 if start <= utc < end else 1)


def local_to_utc(local: datetime) -> datetime:
    """Czas lokalny Warszawy → naiwny UTC (realestate.db.utcnow)."""
    return local - warsaw_offset(local - timedelta(hours=1))


def utc_to_local(utc: datetime) -> datetime:
    return utc + warsaw_offset(utc)


def added_from(text: str | None, now: datetime) -> datetime | None:
    """„dodano: dziś o 13:05” / „wczoraj o 9:10” / „15-12-2026” → naiwny UTC (`now` — UTC)."""
    m = _ADDED.search(text or "")
    if not m:
        return None
    if m.group(1):
        day = utc_to_local(now).date() - timedelta(days=1 if m.group(1) == "wczoraj" else 0)
        hour, minute = int(m.group(2) or 0), int(m.group(3) or 0)
        local = datetime(day.year, day.month, day.day, hour, minute)
    else:
        local = datetime(int(m.group(6)), int(m.group(5)), int(m.group(4)))
    return local_to_utc(local)


# --- pola ---------------------------------------------------------------------------------


def floor_from(text: str | None) -> int | None:
    """„parter” → 0, „3” → 3, „suterena” → -1."""
    t = fold(text or "")
    if not t:
        return None
    if t.startswith("parter"):
        return 0
    if "suteren" in t or "piwnic" in t:
        return -1
    return _int(t)


def heating_from(text: str | None) -> Heating | None:
    t = fold(text or "")
    if not t:
        return None
    for keys, value in (
        (("miejsk", "z sieci", "cieplown", "mpec", "sieciow"), Heating.URBAN),
        (("gaz",), Heating.GAS),
        (("elektr",), Heating.ELECTRIC),
        (("kotlown",), Heating.BOILER_ROOM),
        (("kafl", "piec"), Heating.TILED_STOVE),
        (("pomp",), Heating.HEAT_PUMP),
    ):
        if any(k in t for k in keys):
            return value
    return Heating.OTHER


def renovation_from(text: str | None) -> Renovation | None:
    """Stan wykończenia, gdy jednoznaczny; „do remontu” zostaje dla LLM (pełny czy częściowy)."""
    t = fold(text or "")
    if any(k in t for k in ("deweloper", "do wykonczenia", "surowy")):
        return Renovation.DEVELOPER
    if any(k in t for k in ("do zamieszkania", "po remoncie", "wysoki standard", "wykonczon")):
        return Renovation.READY
    return None


def thumb_url(img: LexborNode | None) -> str | None:
    """Adres zdjęcia z miniatury (base64 w ścieżce): `http://media.domy.pl/img/…`."""
    src = (img.attributes.get("data-original") or "") if img is not None else ""
    m = _THUMB.search(src)
    if not m:
        return None
    try:
        return base64.b64decode(m.group(1) + "=" * (-len(m.group(1)) % 4)).decode()
    except ValueError, UnicodeDecodeError:
        return None


def source_ref(code: str | None, thumb: str | None) -> str | None:
    """Klucz źródła oferty (DATA-14): `gratka:<id>`, `domy:<konto>:<numer>`, `domy:f-<id>`."""
    code = (code or "").strip()
    if not code.startswith("NET-"):
        return None
    ref = code[4:]
    if m := re.fullmatch(r"gratka-(\d+)", ref):
        return f"gratka:{m.group(1)}"
    if re.fullmatch(r"f-\d+", ref):
        return f"domy:{ref}"
    m = re.search(r"/img/zdjecia/([A-Za-z0-9_.-]+)/", thumb or "")
    if not m or m.group(1) == "zgloszenia":
        return None  # numer CRM bez konta biura nie jest unikalny
    return f"domy:{m.group(1)}:{ref}"[:100]


def investment_id(thumb: str | None) -> str | None:
    m = re.search(r"/img/deweloperzy/(\d+)_", thumb or "")
    return m.group(1) if m else None


def _district(*texts: str | None, url: str | None = None) -> str | None:
    """Dzielnica: nazwa dzielnicy wprost wśród części opisu, potem osiedle (MSI), potem adres."""
    known = {fold(d): d for d in DISTRICTS}
    for t in texts:
        for part in re.split(r",", t or ""):
            if (d := known.get(fold(part))) is not None:
                return d
    for t in texts:
        if (d := district_of(t)) is not None:
            return d
    return district_of_slug(url)


def total_pages(total: int) -> int:
    return math.ceil(total / PAGE_ITEMS) if total > 0 else 0


class OfertyNetPortal:
    name = "oferty_net"
    #: pole formularza obecne na każdej stronie wyników
    page_marker = 'id="ps_transaction"'
    #: blok „Data dodania / Numer oferty” strony ogłoszenia
    detail_marker = 'class="baseParam"'
    #: zwykłe pozycje od najnowszych — wczesny koniec listy przy oknie wieku (SCAN-02)
    sorted_by_date = True
    #: daty względne w wynikach („dziś o 13:05”) — `parse_search` dostaje chwilę skanu
    relative_dates = True

    # --- wyszukiwanie ----------------------------------------------------------------

    @staticmethod
    def sent_max_age_days(profile: SearchProfile) -> int | None:
        """`max_age_days` zaokrąglone w górę do 1/7/30/90/180/360; dokładne cięcie — filtr
        lokalny (SCAN-11)."""
        if profile.max_age_days is None:
            return None
        return next((d for d in DATE_FILTERS if d >= profile.max_age_days), None)

    @staticmethod
    def owner_codes(profile: SearchProfile) -> list[str]:
        """`ps[owner][]` z `exclude_owner` (pusta lista — wszyscy ogłoszeniodawcy)."""
        if not profile.exclude_owner:
            return []
        keep = [k for k in OWNER_CODES if k not in profile.exclude_owner]
        return [c for k in keep for c in OWNER_CODES[k]]

    def search_urls(self, profile: SearchProfile) -> list[str]:
        city = CITY_SLUGS.get(fold(profile.city))
        if city is None:
            raise ValueError(f"oferty_net: nieobsługiwane miasto {profile.city!r} (tylko Warszawa)")
        q: list[tuple[str, str]] = [("ps[location][type]", "1")]
        if profile.districts:
            known = {fold(d): d for d in DISTRICTS}
            for d in profile.districts:
                name = known.get(fold(d))
                if name is None:
                    raise ValueError(f"oferty_net: nieznana dzielnica {d!r}")
                q.append(("ps[location][text_queue][]", f"{city}, {name}"))
        else:
            q.append(("ps[location][text]", city))
        q += [("ps[type]", "1"), ("ps[transaction]", TRANSACTIONS[profile.transaction])]
        for key, val in (
            ("ps[price_from]", profile.price_min),
            ("ps[price_to]", profile.price_max),
            ("ps[living_area_from]", profile.area_min),
            ("ps[living_area_to]", profile.area_max),
        ):
            if val is not None:
                q.append((key, f"{val:g}"))
        if (days := self.sent_max_age_days(profile)) is not None:
            q.append(("ps[date_filter]", f"added_at_{days}"))
        q += [("ps[owner][]", c) for c in self.owner_codes(profile)]
        q.append(("ps[sort_order]", "added_at_desc"))
        return [f"{SEARCH}?{urlencode(q, safe='[],')}"]

    def page_url(self, search_url: str, page: int) -> str:
        return search_url if page <= 1 else f"{search_url}&page={page}"

    # --- wyniki ------------------------------------------------------------------------

    def parse_search(self, html: str, now: datetime | None = None) -> SearchPage:
        now = now or utcnow()
        t = LexborHTMLParser(html)
        rows = t.css("tr.property")
        m = _TOTAL.search(html)
        if m is None and not rows:
            if self.page_marker in html:
                return SearchPage(items=[], current_page=1, total_pages=0, sorted_by_date=True)
            raise ParseError("oferty_net: brak wierszy ofert i licznika")
        total = int(re.sub(r"\D", "", m.group(1))) if m else len(rows)
        canon = t.css_first('link[rel="canonical"]')
        pm = re.search(r"[?&]page=(\d+)", (canon.attributes.get("href") or "") if canon else "")
        current = int(pm.group(1)) if pm else 1
        has_next = t.css_first('link[rel="next"]') is not None
        pages = max(total_pages(total), current + 1) if has_next else current
        items = [s for r in rows if (s := self.summary(r, now)) is not None]
        return SearchPage(items=items, current_page=current, total_pages=pages, sorted_by_date=True)

    def summary(self, row: LexborNode, now: datetime) -> ListingSummary | None:
        rid = (row.attributes.get("id") or "").removeprefix("id_")
        loc = row.css_first("td.cell_location")
        link = loc.css_first("a[href]") if loc is not None else None
        if not rid.isdigit() or link is None:
            return None
        url = link.attributes.get("href") or ""
        if url.startswith("/"):
            url = BASE + url
        cell = {
            c: _text(row.css_first(f"td.cell_{c}"))
            for c in ("street", "rooms", "area", "floor", "price", "price_m2")
        }
        img = row.css_first("td.cell_photo img")
        alt = (img.attributes.get("alt") or "") if img is not None else ""
        # „Mieszkanie na sprzedaż - Miła Muranów, Wola, Warszawa, 44 m², 880 000 PLN, NET-…”
        desc, _, code = alt.rpartition(", ")
        if not code.startswith("NET-"):
            desc, code = alt, ""
        place = desc.split(" - ", 1)[-1]
        title = desc or None
        thumb = thumb_url(img)
        icons = {i.attributes.get("title") for i in loc.css("img[title]")}
        sm = _SELLER_URL.search(url)
        seller = URL_SELLER.get(sm.group(1)) if sm else None
        if seller is None:
            seller = next((v for k, v in ICON_SELLER.items() if k in icons), "agency")
        loc_text = _text(link)
        street, number = split_street(re.sub(r"^ul\.\s*", "", cell["street"]) or None)
        return ListingSummary(
            portal_id=rid,
            url=url,
            title=title,
            price=_num(cell["price"]),
            price_m2=_num(cell["price_m2"]),
            area_m2=_num(cell["area"]),
            rooms=_int(cell["rooms"]),
            floor=floor_from(cell["floor"]),
            street=street,
            building_no=number,
            district=_district(place, loc_text, url=url),
            city="Warszawa" if "Warszawa" in f"{loc_text} {place}" else None,
            is_business=seller != "private",
            seller=seller,
            published_at=added_from(_text(loc), now),
            market=Market.PRIMARY if seller == "developer" else None,
            promoted="highlight" in (row.attributes.get("class") or "").split(),
            source_ref=source_ref(code, thumb),
        )

    # --- ogłoszenie --------------------------------------------------------------------

    def parse_detail(self, html: str, fetched_at: datetime | None = None) -> ListingDetail:
        """Strona ogłoszenia → surowe dane (`raw`, do migawki) → dane ogłoszenia."""
        return self.parse_raw(self.raw_from_html(html, fetched_at or utcnow()))

    def raw_from_html(self, html: str, fetched_at: datetime) -> dict[str, Any]:
        t = LexborHTMLParser(html)
        base = t.css_first("div.baseParam")
        if base is None:
            raise ParseError("oferty_net: brak bloku baseParam strony ogłoszenia")
        raw: dict[str, Any] = {"fetched_at": fetched_at.isoformat(timespec="seconds")}
        for div in (c for c in base.iter() if c.tag == "div"):
            b = next((c for c in div.iter() if c.tag == "b"), None)
            if b is None:
                continue
            label = _text(b).rstrip(":").strip()
            value = _text(div)[len(_text(b)) :].strip()
            if label in ("Data dodania", "Data aktualizacji", "Numer oferty", "Forma własności"):
                raw.setdefault("base", {})[label] = value
            elif label == "Link do oferty":
                a = div.css_first("a[href]")
                raw["url"] = a.attributes.get("href") if a is not None else value
        header = t.css_first("div.header")
        if header is not None:
            raw["h1"] = _text(header.css_first("h1"))
            raw["header"] = _text(header)
        params: dict[str, str] = {}
        for dl in t.css("div.param dl"):
            dts = [c for c in dl.iter() if c.tag == "dt"]
            dds = [c for c in dl.iter() if c.tag == "dd"]
            for dt, dd in zip(dts, dds, strict=False):
                label = _text(dt).rstrip(":").strip()
                if label and label not in ("Województwo", "Lokalizacja"):
                    params.setdefault(label, _text(dd))
                inv = _INVESTMENT.search(dd.html or "")
                if label == "Inwestycja" and inv:
                    raw["investment_id"] = inv.group(1)
        raw["params"] = params
        desc = t.css_first("#description")
        if desc is not None:
            raw["description"] = _text(desc)
        mp = t.css_first("#property-map")
        if mp is not None:
            raw["map"] = {k: mp.attributes.get(f"data-{k}") for k in ("lat", "lng", "prc", "zoom")}
        if m := re.search(r"new Advert\('(\d+)',\s*'[a-z]+',\s*'([^']+)'", html):
            # typ: „agencja nieruchomości”, „deweloper”, „dodane online” → pierwsze słowo
            raw["id"], raw["advert"] = m.group(1), m.group(2).split()[0]
        company = t.css_first("span.propertyCompanyName")
        if company is not None and _text(company):
            raw["company"] = _text(company)
        name = t.css_first("span.propertyName")
        if name is not None and _text(name):
            raw["person"] = _text(name)
        phone = t.css_first("span.propertyCompanyPhones span.visible-contact")
        if phone is not None:
            # numery rozdzielone <br> (biuro: kilka)
            lines = re.split(r"<br\s*/?>", phone.html or "")
            phones = [_text(LexborHTMLParser(x).body) for x in lines]
            raw["phones"] = [x for x in phones if x]
        return raw

    def parse_raw(self, raw: dict[str, Any]) -> ListingDetail:
        p = raw.get("params") or {}
        url = str(raw.get("url") or "")
        seller = ADVERT_SELLER.get(str(raw.get("advert") or ""))
        if seller is None and (sm := _SELLER_URL.search(url)):
            seller = URL_SELLER.get(sm.group(1))
        header = str(raw.get("header") or "")
        h1 = str(raw.get("h1") or "")
        price = None
        if hm := re.search(r"Cena:\s*([\d\s\xa0]+)", header):
            price = _num(hm.group(1))
        area = _num(p.get("Powierzchnia użytkowa") or p.get("Powierzchnia mieszkalna"))
        market = {"tak": Market.PRIMARY, "nie": Market.SECONDARY}.get(
            fold(p.get("Rynek pierwotny") or "")
        )
        if seller == "developer":
            market = Market.PRIMARY
        geo = raw.get("map") or {}
        exact = str(geo.get("prc")) == "0"
        # h1: „Warszawa, Wola” / „Inwestycja, Warszawa, Mokotów, ul. Antoniewska 6” /
        # „mazowieckie, Warszawa, Mokotów, Sielce, Czerniakowska”
        parts = [x.strip() for x in h1.split(",") if x.strip()]
        street_txt = street_of(parts)
        street, number = split_street(street_txt)
        fee = _num(p.get("Czynsz dla adm.") or p.get("Czynsz"))
        year = _int(p.get("Rok budowy"))
        fetched = datetime.fromisoformat(raw["fetched_at"]) if raw.get("fetched_at") else utcnow()
        if year is not None and not 1800 <= year <= fetched.year + 5:
            year = None
        renovation = renovation_from(p.get("Stan nieruchomości") or p.get("Stan wykończenia"))
        return ListingDetail(
            portal_id=str(raw.get("id") or _id_from_url(url) or ""),
            title=h1 or None,
            price=price,
            area_m2=area,
            rooms=_int(p.get("Liczba pokoi")),
            floor=floor_from(p.get("Piętro")),
            floors_total=_int(p.get("Liczba pięter")),
            market=market,
            admin_fee=fee if fee else None,
            build_year=year,
            heating=heating_from(p.get("Ogrzewanie")),
            renovation=renovation,
            lat=_float(geo.get("lat")) if exact else None,
            lon=_float(geo.get("lng")) if exact else None,
            # 0 — pinezka dokładna; inaczej przybliżona (bez współrzędnych: geokodowanie)
            map_radius_m=0.0 if exact else APPROX_RADIUS_M,
            street=street,
            building_no=number,
            district=_district(*parts, url=url),
            city="Warszawa" if "Warszawa" in parts else None,
            description=raw.get("description") or None,
            agency_name=raw.get("company") if seller == "agency" else None,
            is_business=None if seller is None else seller != "private",
            agent_name=raw.get("person") if seller in ("agency", "developer") else None,
            phone=next((n for x in raw.get("phones") or [] if (n := normalize_phone(x))), None),
            # data dodania: dokładniejsza (z godziną) jest na liście wyników — tu tylko w `raw`
            raw=raw,
        )


def street_of(parts: list[str]) -> str | None:
    """Ulica z nagłówka: część „ul. …” albo ostatnia część po „Warszawa”, gdy nie jest
    dzielnicą ani osiedlem („mazowieckie, Warszawa, Mokotów, Sielce, Czerniakowska”)."""
    if (ul := next((x for x in parts if re.match(r"^ul\.\s", x)), None)) is not None:
        return ul
    if "Warszawa" not in parts or parts[-1] == "Warszawa":
        return None
    last = parts[-1]
    known = {fold(d) for d in DISTRICTS}
    return None if fold(last) in known or district_of(last) is not None else last


def _id_from_url(url: str) -> str | None:
    m = _ID_URL.search(url)
    return m.group(1) if m else None


def _float(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except TypeError, ValueError:
        return None


register(OfertyNetPortal())
