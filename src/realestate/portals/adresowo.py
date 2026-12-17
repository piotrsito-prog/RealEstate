"""Adresowo.pl: adresy list i parsowanie HTML (SCAN-12).

Portal renderuje HTML po stronie serwera; filtry ceny i metrażu są dostępne tylko przez
`/offer-list/ajax/`, którego zabrania `robots.txt`. Czytamy więc listy dzielnic (lub całego
miasta) i filtrujemy lokalnie (`local_filters_only`). Każda strona ma ukryty `g-recaptcha`
formularzy kontaktu — znaczniki danych (`page_marker`, `detail_marker`) chronią przed uznaniem
zwykłej strony za CAPTCHA. Telefonu („Pokaż numer”, reCAPTCHA) nie pobieramy (decyzja 0010).

Karta wyników ma metraż zaokrąglony do pełnych m² (`area_precision_m2`), strona ogłoszenia
— dokładny (nagłówek). Data dodania jest tylko na stronie ogłoszenia i tylko względna
(„dzisiaj”, „N dni temu”, „ponad tydzień temu”); przed szczegółami szacuje ją usługa skanu
z numeru ID (`id_dated`).

Rozpoznanie 2026-12-17 — docs/knowledge/adresowo.md.
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta
from typing import Any

from selectolax.lexbor import LexborHTMLParser, LexborNode

from realestate.config import SearchProfile
from realestate.db.base import utcnow

from .base import (
    ListingDetail,
    ListingSummary,
    ParseError,
    SearchPage,
    fold,
    register,
    split_street,
)
from .warsaw_areas import district_of, district_of_slug

BASE = "https://adresowo.pl"
CATEGORY_PATHS = {"sale": "mieszkania", "rent": "mieszkania-wynajem"}
CITY_SLUGS = {"warszawa": "warszawa"}
#: listy dzielnic (sufiks kodu z linków strony, 2026-12-17)
DISTRICT_SLUGS = {
    "bemowo": "bemowo-g", "bialoleka": "bialoleka-U", "bielany": "bielany-5",
    "mokotow": "mokotow-u", "ochota": "ochota-8", "praga-polnoc": "praga-polnoc",
    "praga-poludnie": "praga-poludnie", "rembertow": "rembertow-D",
    "srodmiescie": "srodmiescie-U", "targowek": "targowek", "ursus": "ursus",
    "ursynow": "ursynow-Q", "wawer": "wawer", "wesola": "wesola-I", "wilanow": "wilanow-K",
    "wlochy": "wlochy-W", "wola": "wola-yq", "zoliborz": "zoliborz",
}  # fmt: skip
#: portal pokazuje najwyżej 21 stron listy: 40 pozycji na pierwszej, dalej po 120
MAX_PAGES = 21
FIRST_PAGE_ITEMS = 40
PAGE_ITEMS = 120
MAX_ITEMS = FIRST_PAGE_ITEMS + (MAX_PAGES - 1) * PAGE_ITEMS  # 2440
#: współrzędne ze strony ogłoszenia są przybliżone (samokontrola: 0–440 m od budynku);
#: promień > `geocode.portal_max_radius_m` (500) — najem bez ulicy lokalizowany wg dzielnicy
APPROX_RADIUS_M = 600.0

#: zapasowa kalibracja daty z ID (SCAN-02), dopóki baza nie ma własnych punktów: ogłoszenie
#: 4398002 dodane 2026-12-17, przyrost ok. 1500 ID na dobę (rozpoznanie 2026-12-17)
ID_ANCHOR = (4_398_002, datetime(2026, 12, 17, 10, 0))
ID_PER_DAY = 1500

_NUM = re.compile(r"\d[\d\s\xa0]*(?:[.,]\d+)?")
_TOTAL = re.compile(r"re\.totalOffers\s*=\s*(\d+)")
_PAGE = re.compile(r"_l(\d+)/?$")
_REL_DAYS = {"dzisiaj": 0, "dziś": 0, "wczoraj": 1, "przedwczoraj": 2}
_FLOOR_RE = re.compile(r"-\s*(?:(\d+)\s*piętro|(parter))\s*$")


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


def _kids(node: LexborNode, *tags: str) -> list[LexborNode]:
    """Bezpośrednie dzieci-elementy (lexbor `css()` dopasowuje także sam węzeł)."""
    return [c for c in node.iter() if c.tag in tags]


def _tree(html: str) -> LexborHTMLParser:
    t = LexborHTMLParser(html)
    for s in t.css("svg,style"):
        s.decompose()
    return t


def total_pages(total: int) -> int:
    """Licznik ofert → liczba stron (40 + 120 + …), najwyżej 21."""
    if total <= FIRST_PAGE_ITEMS:
        return 1 if total > 0 else 0
    return min(MAX_PAGES, 1 + math.ceil((total - FIRST_PAGE_ITEMS) / PAGE_ITEMS))


def floor_from(text: str | None) -> int | None:
    """„2 piętro” → 2, „parter” → 0."""
    if not text:
        return None
    t = fold(text)
    if t.startswith("parter"):
        return 0
    if "suteren" in t:
        return -1
    m = re.match(r"(\d+)\s*pietro", t)
    return int(m.group(1)) if m else None


def published_from(
    text: str | None, fetched_at: datetime
) -> tuple[datetime | None, datetime | None]:
    """„dodana wczoraj [i zaktualizowana …]” → (data dodania, None);
    „dodana ponad tydzień/miesiąc temu” → (None, górna granica daty)."""
    if not text:
        return None, None
    t = fold(text)
    m = re.search(r"dodana\s+(.+?)(?:\s+i\s+zaktualizowana.*)?$", t)
    if not m:
        return None, None
    rel = m.group(1).strip()
    if rel in _REL_DAYS:
        return fetched_at - timedelta(days=_REL_DAYS[rel]), None
    if d := re.fullmatch(r"(\d+)\s+dni\s+temu", rel):
        return fetched_at - timedelta(days=int(d.group(1))), None
    if d := re.fullmatch(r"(\d{1,2})\.(\d{2})\.(\d{4})", rel):
        return datetime(int(d.group(3)), int(d.group(2)), int(d.group(1))), None
    if rel.startswith("ponad tydzien"):
        return None, fetched_at - timedelta(days=7)
    if rel.startswith("ponad miesiac"):
        return None, fetched_at - timedelta(days=30)
    return None, None


class AdresowoPortal:
    name = "adresowo"
    page_marker = "data-offer-card"
    detail_marker = "GeoCoordinates"
    #: portal nie przyjmuje filtrów ceny/metrażu/wieku w adresie (SCAN-11, wnioski)
    local_filters_only = True
    #: metraż w wynikach zaokrąglony do pełnych m² (DATA-12, decyzja 0013)
    area_precision_m2 = 1.0
    #: błąd położenia ze strony ogłoszenia (DATA-07: odległość kandydatów do scalenia)
    geo_error_m = APPROX_RADIUS_M
    #: numer ID rośnie w czasie — data szacowana z ID przed pobraniem szczegółów (SCAN-02)
    id_dated = True
    id_anchor = ID_ANCHOR
    id_per_day = ID_PER_DAY

    def search_urls(self, profile: SearchProfile) -> list[str]:
        city = CITY_SLUGS.get(fold(profile.city))
        if city is None:
            raise ValueError(f"adresowo: nieobsługiwane miasto {profile.city!r} (znane: Warszawa)")
        base = f"{BASE}/{CATEGORY_PATHS[profile.transaction]}/{city}/"
        districts = list(profile.districts)
        if not districts:
            if profile.transaction == "rent":
                return [base]  # najem: lista miasta mieści się w 21 stronach (1779, 2026-12)
            # sprzedaż: lista miasta (3228) przekracza limit 2440 — kolejno dzielnice
            return [f"{base}{slug}/" for slug in DISTRICT_SLUGS.values()]
        urls = []
        for d in districts:
            slug = DISTRICT_SLUGS.get(fold(d).replace(" ", "-"))
            if slug is None:
                raise ValueError(f"adresowo: nieznana dzielnica {d!r}")
            urls.append(f"{base}{slug}/")
        return urls

    def page_url(self, search_url: str, page: int) -> str:
        return search_url if page <= 1 else f"{search_url.rstrip('/')}/_l{page}"

    # --- wyniki -----------------------------------------------------------------------

    def parse_search(self, html: str) -> SearchPage:
        t = _tree(html)
        cards = t.css("div[data-offer-card]")
        m = _TOTAL.search(html)
        if m is None and not cards:
            raise ParseError("adresowo: brak kart ofert i licznika re.totalOffers")
        total = int(m.group(1)) if m else 0
        canon = t.css_first('link[rel="canonical"]')
        pm = _PAGE.search((canon.attributes.get("href") or "") if canon else "")
        items = [s for c in cards if (s := self.summary(c)) is not None]
        return SearchPage(
            items=items,
            current_page=int(pm.group(1)) if pm else 1,
            total_pages=total_pages(total),
            truncated=total > MAX_ITEMS,
        )

    def summary(self, card: LexborNode) -> ListingSummary | None:
        pid = card.attributes.get("data-id")
        link = card.css_first('a[href^="/o/"]')
        if not pid or link is None:
            return None
        price = area = None
        rooms = None
        for p in card.css("p"):
            txt = _text(p)
            if txt.endswith("zł") and price is None:
                price = _num(txt)
            elif txt.endswith("m²") and area is None:
                area = _num(txt)
            elif txt.endswith("pok.") and rooms is None:
                rooms = _int(txt)
        spans = [_text(s) for s in link.css("span") if not _kids(s, "span")]
        spans = [s for s in spans if s]
        loc = next((s for s in spans if s.startswith("Warszawa")), None)
        street_txt = next(
            (s for s in spans if re.match(r"^(ul\.|al\.|pl\.|os\.|rondo|skwer)", s, re.I)), None
        )
        street, number = split_street(street_txt)
        seller = " ".join(spans).lower()
        is_business = (
            False if "bez pośredników" in seller else True if "przez agenta" in seller else None
        )
        href = link.attributes.get("href") or ""
        img = card.css_first("img[alt]")
        title = (img.attributes.get("alt") or None) if img else None
        return ListingSummary(
            portal_id=pid,
            url=BASE + href,
            title=title,
            price=price,
            # cena/m² z metrażu zaokrąglonego (błąd ≤ 1 %) — tylko do filtra lokalnego
            price_m2=round(price / area) if price and area else None,
            area_m2=area,
            rooms=rooms,
            street=street,
            building_no=number,
            district=district_of(loc) or district_of_slug(href),
            city="Warszawa" if loc else None,
            is_business=is_business,
            # bez ulicy pinezka tylko przybliżona — lokalizacja najmu wg dzielnicy (GEO-01)
            map_radius_m=None if street else APPROX_RADIUS_M,
        )

    # --- ogłoszenie -------------------------------------------------------------------

    def parse_detail(self, html: str, fetched_at: datetime | None = None) -> ListingDetail:
        """Strona ogłoszenia → surowe dane (`raw`, do migawki) → dane ogłoszenia."""
        return self.parse_raw(self.raw_from_html(html, fetched_at or utcnow()))

    def raw_from_html(self, html: str, fetched_at: datetime) -> dict[str, Any]:
        t = _tree(html)
        ld: dict[str, Any] = {}
        for s in t.css('script[type="application/ld+json"]'):
            try:
                data = json.loads(s.text())
            except json.JSONDecodeError:
                continue
            for node in data.get("@graph") or [data]:
                if node.get("@type") in ("Offer", "Place"):
                    ld[node["@type"]] = node
        place = ld.get("Place")
        if not place:
            raise ParseError("adresowo: brak JSON-LD Place")
        for s in t.css("script"):
            s.decompose()
        header = t.css_first("header#offer-navigation")
        raw: dict[str, Any] = {
            "fetched_at": fetched_at.isoformat(timespec="seconds"),
            "offer": ld.get("Offer") or {},
            "place": place,
            "header": self._header(header) if header is not None else {},
        }
        facts: dict[str, str] = {}
        for div in t.css("li > div"):
            spans = _kids(div, "span")
            if len(spans) == 2 and not _kids(spans[0], "span"):
                label, value = _text(spans[0]), _text(spans[1])
                if label and value and len(label) < 60:
                    facts.setdefault(label, value)
        raw["facts"] = {
            k: v for k, v in facts.items()
            if k in ("Opłaty", "Kaucja") or k.startswith("Oferta")
        }  # fmt: skip
        body = _text(t.body)
        agency = t.css_first('a[href^="/biuro-nieruchomosci/firma/"]')
        if agency is not None and _text(agency):
            raw["agency"] = _text(agency)
        if "Ogłoszenie biura nieruchomości" in body:
            raw["seller"] = "agency"
        elif "Oferta bezpośrednio od właściciela" in body:
            raw["seller"] = "private"
        return raw

    @staticmethod
    def _header(header: LexborNode) -> dict[str, Any]:
        """Nagłówek strony: tytuł, adres, cena, dokładny metraż, pokoje, piętro, rok budowy."""
        out: dict[str, Any] = {}
        h1 = header.css_first("h1")
        if h1 is not None:
            parts = [_text(x) for x in h1.css("div, span")]
            out["h1"] = [p for p in parts if p]
        for sp in header.css("span"):
            kids = _kids(sp, "span", "b")
            own = _text(sp)
            if kids:
                label = _text(kids[-1])
                if label in ("zł", "zł / miesiąc"):
                    out.setdefault("price", own)
                elif label == "m²":
                    out.setdefault("area", own)
                elif label.startswith("pok"):
                    out.setdefault("rooms", own)
                elif label == "piętro":
                    out.setdefault("floor", own)
            elif own == "parter" or re.fullmatch(r"\d+ piętro", own):
                out.setdefault("floor", own)
            elif own.startswith("+ opłaty"):
                out.setdefault("fees", own)
        for div in header.css("div"):
            spans = _kids(div, "span")
            if len(spans) == 2 and _text(spans[1]) == "rok budowy":
                out.setdefault("build_year", _text(spans[0]))
        return out

    def parse_raw(self, raw: dict[str, Any]) -> ListingDetail:
        place = raw.get("place") or {}
        offer = raw.get("offer") or {}
        head = raw.get("header") or {}
        facts = raw.get("facts") or {}
        fetched = datetime.fromisoformat(raw["fetched_at"]) if raw.get("fetched_at") else utcnow()
        url = str(offer.get("url") or "")
        pid = raw.get("id") or None
        name = str(place.get("name") or "")
        # adres: „ul. Nowolipki, Warszawa Śródmieście, mazowieckie”
        street_address = str((place.get("address") or {}).get("streetAddress") or "")
        addr = [x.strip() for x in street_address.split(",")]
        street_txt = next((x for x in addr if re.match(r"^(ul\.|al\.|pl\.|os\.)", x, re.I)), None)
        h1 = head.get("h1") or []
        h1_street = next((x for x in h1 if re.match(r"^(ul\.|al\.|pl\.|os\.)", x, re.I)), None)
        street, number = split_street(h1_street or street_txt)
        loc = next((x for x in [*addr, *h1] if x.startswith("Warszawa")), None)
        geo = place.get("geo") or {}
        price = _num(head.get("price"))
        if price is None:
            p = _num(str(offer.get("price") or ""))
            price = p if p else None  # najem: JSON-LD ma cenę 0
        floor = floor_from(head.get("floor"))
        if floor is None and (fm := _FLOOR_RE.search(name)):
            floor = 0 if fm.group(2) else int(fm.group(1))
        area = _num(head.get("area"))
        if area is None and (am := re.search(r"(\d+(?:[.,]\d+)?)\s*m²", name)):
            area = _num(am.group(1))
        rooms = _int(head.get("rooms"))
        if rooms is None and (rm := re.search(r"(\d+)\s*pok", name)):
            rooms = int(rm.group(1))
        added = next((v for k, v in facts.items() if k.startswith("Oferta")), None)
        published, before = published_from(added, fetched)
        seller = raw.get("seller")
        fee = _num(facts.get("Opłaty") or head.get("fees"))
        build_year = _int(head.get("build_year"))
        if build_year is not None and not 1800 <= build_year <= fetched.year + 5:
            build_year = None
        return ListingDetail(
            portal_id=str(pid or _id_from_url(url) or ""),
            title=name or None,
            price=price,
            area_m2=area,
            rooms=rooms,
            floor=floor,
            admin_fee=fee if fee else None,
            build_year=build_year,
            lat=_float(geo.get("latitude")),
            lon=_float(geo.get("longitude")),
            map_radius_m=APPROX_RADIUS_M,
            street=street,
            building_no=number,
            district=district_of(loc) or district_of_slug(url),
            city="Warszawa" if loc else None,
            description=(place.get("description") or None),
            agency_name=raw.get("agency") if seller == "agency" else None,
            is_business={"agency": True, "private": False}.get(str(seller)),
            published_at=published,
            published_before=before,
            raw=raw,
        )


def _float(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except TypeError, ValueError:
        return None


def _id_from_url(url: str) -> str | None:
    """Strona ogłoszenia nie ma numeru ID — kod z końca adresu (`…-2-pokojowe-j1q0p6`)."""
    m = re.search(r"-([a-z0-9]+)/?$", url)
    return m.group(1) if m else None


adresowo = register(AdresowoPortal())
