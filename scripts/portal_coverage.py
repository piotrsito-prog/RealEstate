"""Jednorazowa analiza pokrycia: czy Adresowo.pl i Oferty.net wnoszą oferty spoza bazy.

Bez zmian w aplikacji (wariant A). Podkomendy:

    fetch   PORTAL KIND   pobranie stron wyników/ogłoszeń do katalogu surowego (sieć)
    parse   PORTAL        surowe strony wyników -> CSV (bez opisów i danych osobowych)
    verify  PORTAL        zapytania wyszukiwania Otodom bez filtra wieku dla podpróby (sieć)
    measure               klasyfikacja wobec kopii bazy, wskaźniki, kontrola.md (bez sieci)

Zasady pobierania wg decyzji 0005: `Fetcher` z opóźnieniami 2-5 s, zwykły HTTP, CAPTCHA lub
blokada przerywa pobieranie portalu. Bazę czytamy tylko z kopii (sqlite3 backup API).

Przykład:
    uv run python scripts/portal_coverage.py fetch adresowo sale --pages 30 --raw RAW
    uv run python scripts/portal_coverage.py parse adresowo --raw RAW --out docs/sources/...
    uv run python scripts/portal_coverage.py measure --db KOPIA.db --config config.yaml ...
"""

from __future__ import annotations

import argparse
import csv
import html as html_lib
import itertools
import json
import random
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

SEED = 20261216
APP = "http://127.0.0.1:8000/properties/{id}"
TODAY = date(2026, 12, 16)

# --- dzielnice Warszawy i osiedla (portale podają często osiedle zamiast dzielnicy) ---------

DISTRICTS = [
    "Bemowo", "Białołęka", "Bielany", "Mokotów", "Ochota", "Praga-Południe", "Praga-Północ",
    "Rembertów", "Śródmieście", "Targówek", "Ursus", "Ursynów", "Wawer", "Wesoła", "Wilanów",
    "Włochy", "Wola", "Żoliborz",
]  # fmt: skip

OSIEDLA = {
    "Bemowo": "Chrzanów Jelonki Boernerowo Górce Lotnisko Groty Fort Radiowo Bemowo-Lotnisko "
    "Fort Bema Jelonki Północne Jelonki Południowe Szeligi",
    "Białołęka": "Tarchomin Nowodwory Choszczówka Brzeziny Żerań Kobiałka Białołęka Dworska "
    "Grodzisk Henryków Annopol Marywil Szamocin Strumykowa Piekiełko Dąbrówka Szlachecka",
    "Bielany": "Chomiczówka Wawrzyszew Młociny Piaski Słodowiec Wrzeciono Huta Marymont "
    "Radiowo Las Bielański Ruda Placówka Stare Bielany Wólka Węglowa",
    "Mokotów": "Służewiec Stegny Sielce Wierzbno Ksawerów Czerniaków Sadyba Siekierki "
    "Stary Mokotów Górny Mokotów Dolny Mokotów Służew Wyględów Augustówka Królikarnia "
    "Wierzbno Sadyba Stary Służew Mokotów Służewiec Przemysłowy",
    "Ochota": "Rakowiec Szczęśliwice Stara Ochota Filtry Okęcie Ochota Rakowiec",
    "Praga-Południe": "Gocław Grochów Saska Kępa Kamionek Gocławek Przyczółek Grochowski "
    "Olszynka Grochowska Kawęczyn",
    "Praga-Północ": "Nowa Praga Stara Praga Pelcowizna Praga Szmulowizna",
    "Rembertów": "Kawęczyn-Wygoda Wygoda Nowy Rembertów Stary Rembertów Kawęczyn",
    "Śródmieście": "Muranów Powiśle Mirów Solec Ujazdów Nowe Miasto Stare Miasto "
    "Śródmieście Północne Śródmieście Południowe Centrum",
    "Targówek": "Bródno Zacisze Targówek Mieszkaniowy Targówek Fabryczny Elsnerów Utrata "
    "Bródno-Podgrodzie",
    "Ursus": "Skorosze Szamoty Niedźwiadek Czechowice Gołąbki Ursus-Północny Ursus Północny",
    "Ursynów": "Kabaty Natolin Imielin Stokłosy Ursynów Północny Pyry Wolica Jeziorki "
    "Grabów Dąbrówka Skarpa Powsińska Ursynów-Centrum Ursynów Centrum",
    "Wawer": "Anin Falenica Marysin Wawerski Międzylesie Radość Miedzeszyn Sadul "
    "Zerzeń Las Aleksandrów Wawer Nadwiśle Gocławek",
    "Wesoła": "Stara Miłosna Zielona Grzybowa Groszówka Plac Wojska Polskiego",
    "Wilanów": "Miasteczko Wilanów Zawady Powsin Kępa Zawadowska Błonia Wilanowskie "
    "Wilanów Wysoki Wilanów Niski Wilanów Królewski Powsinek",
    "Włochy": "Okęcie Salomea Opacz Raków Paluch Nowe Włochy Stare Włochy Załuski",
    "Wola": "Mirów Odolany Koło Ulrychów Młynów Czyste Nowolipki Powązki Wola Park",
    "Żoliborz": "Sady Żoliborskie Marymont-Potok Stary Żoliborz Żoliborz Oficerski "
    "Żoliborz Dziennikarski Powązki",
}


def _fold(text: str) -> str:
    from realestate.portals.base import fold

    return fold(text)


def _osiedla_map() -> dict[str, str]:
    """{osiedle/dzielnica bez polskich znaków: dzielnica}; wieloczłonowe nazwy osiedli
    rozpoznawane po całych frazach (lista uproszczona, część nazw powtarza się)."""
    out: dict[str, str] = {}
    phrases = [
        "Chrzanów", "Jelonki Północne", "Jelonki Południowe", "Fort Bema", "Bemowo-Lotnisko",
        "Stary Mokotów", "Górny Mokotów", "Dolny Mokotów", "Stary Służew", "Stara Ochota",
        "Saska Kępa", "Nowa Praga", "Stara Praga", "Nowe Miasto", "Stare Miasto",
        "Śródmieście Północne", "Śródmieście Południowe", "Targówek Mieszkaniowy",
        "Targówek Fabryczny", "Ursynów Północny", "Ursynów-Centrum", "Stara Miłosna",
        "Miasteczko Wilanów", "Kępa Zawadowska", "Błonia Wilanowskie", "Wilanów Wysoki",
        "Wilanów Niski", "Wilanów Królewski", "Nowe Włochy", "Stare Włochy", "Sady Żoliborskie",
        "Żoliborz Oficerski", "Żoliborz Dziennikarski", "Marysin Wawerski", "Stare Bielany",
        "Wólka Węglowa", "Las Bielański", "Służewiec Przemysłowy", "Dąbrówka Szlachecka",
        "Ursus Północny", "Ursus-Północny", "Wola Park", "Skarpa Powsińska",
    ]  # fmt: skip
    for district, text in OSIEDLA.items():
        for p in phrases:
            if p in text:
                out.setdefault(_fold(p), district)
        for w in text.split():
            out.setdefault(_fold(w), district)
    for d in DISTRICTS:
        out[_fold(d)] = d
    return out


def to_district(name: str | None) -> tuple[str | None, str | None]:
    """(dzielnica, osiedle z portalu) — nazwa spoza listy daje (None, nazwa)."""
    if not name:
        return None, None
    name = re.sub(r"^\s*Warszawa[,\s]*", "", name).strip(" ,")
    if not name:
        return None, None
    m = _osiedla_map()
    key = _fold(name)
    if key in m:
        return m[key], name
    for part in re.split(r"[,/]", name):
        if _fold(part.strip()) in m:
            return m[_fold(part.strip())], name
    return None, name


def district_from_slug(url: str) -> str | None:
    """Dzielnica z adresu ogłoszenia (`...-warszawa-mokotow-3-pokojowe-...`)."""
    m = re.search(r"warszawa-([a-z-]+?)-(?:ul-|al-|pl-|os-|\d|kawalerka|\d+m2)", url)
    if not m:
        return None
    words = m.group(1).split("-")
    table = {k.replace(" ", "-"): v for k, v in _osiedla_map().items()}
    for n in range(len(words), 0, -1):  # najdłuższy pasujący przedrostek
        d = table.get("-".join(words[:n]))
        if d:
            return d
    return None


# --- pobieranie -------------------------------------------------------------------------

ADRESOWO = "https://adresowo.pl"
OFERTY = "https://www.oferty.net"


def adresowo_list_url(kind: str, page: int) -> str:
    base = (
        f"{ADRESOWO}/mieszkania/warszawa/"
        if kind == "sale"
        else (f"{ADRESOWO}/mieszkania-wynajem/warszawa/")
    )
    return base if page == 1 else f"{base}_l{page}"


def oferty_list_url(kind: str, page: int) -> str:
    q: dict[str, str] = {
        "ps[location][type]": "1",
        "ps[location][text]": "Warszawa",
        "ps[type]": "1",
        "ps[transaction]": "1" if kind == "sale" else "2",
    }
    if kind == "sale":  # kryteria profilu 2 (szerszego) dostępne w formularzu + 7 dni
        q |= {"ps[price_to]": "900000", "ps[living_area_from]": "25",
              "ps[living_area_to]": "70", "ps[date_filter]": "added_at_7"}  # fmt: skip
    else:
        q |= {"ps[date_filter]": "added_at_7"}
    q["ps[sort_order]"] = "added_at_desc"
    if page > 1:
        q["page"] = str(page)
    return f"{OFERTY}/mieszkania/szukaj?{urlencode(q)}"


EXPECT = {"adresowo": "data-offer-card", "oferty-net": "Znaleziono"}
EXPECT_DETAIL = {"adresowo": "GeoCoordinates", "oferty-net": "oferty.net"}


def _fetcher():
    from realestate.config import Scan
    from realestate.fetch import Fetcher

    return Fetcher(Scan())  # opóźnienia 2-5 s, zwykły User-Agent przeglądarki, bez Playwright


def cmd_fetch(a: argparse.Namespace) -> int:
    from realestate.fetch import FetchError, PortalBlocked

    raw = Path(a.raw)
    raw.mkdir(parents=True, exist_ok=True)
    log = raw / "fetch-log.jsonl"
    urls: list[tuple[str, str]] = []
    if a.kind in ("sale", "rent"):
        make = adresowo_list_url if a.portal == "adresowo" else oferty_list_url
        for p in range(a.first, a.pages + 1):
            urls.append((make(a.kind, p), f"{a.kind}-p{p:02d}.html"))
        expect = EXPECT[a.portal]
    else:  # detail: URL-e z pliku (jeden na wiersz)
        for line in Path(a.urls).read_text(encoding="utf-8").split():
            name = "detail-" + re.sub(r"[^A-Za-z0-9]+", "_", line.rsplit("/", 1)[-1])[-60:]
            urls.append((line, name + ".html"))
        expect = EXPECT_DETAIL[a.portal]
    done = 0
    with _fetcher() as f, log.open("a", encoding="utf-8") as lf:
        for url, name in urls:
            target = raw / name
            if target.exists() and not a.force:
                continue
            rec = {"url": url, "file": name, "at": datetime.now().isoformat(timespec="seconds")}
            try:
                html = f.get(url, portal=a.portal, expect=expect)
            except PortalBlocked as e:
                rec["blocked"] = e.reason
                lf.write(json.dumps(rec) + "\n")
                print(f"BLOKADA {a.portal}: {e.reason} {url} - przerwano (decyzja 0005)")
                return 1
            except FetchError as e:
                rec["error"] = str(e)
                lf.write(json.dumps(rec) + "\n")
                print(f"blad: {e}")
                continue
            target.write_text(html, encoding="utf-8")
            rec["bytes"] = len(html)
            lf.write(json.dumps(rec) + "\n")
            done += 1
            print(f"ok {name} ({len(html)} B)")
            if a.kind in ("sale", "rent"):
                parse = parse_adresowo if a.portal == "adresowo" else parse_oferty
                if not parse(html, a.kind, 0):
                    print("pusta strona - koniec stronicowania")
                    break
    print(f"pobrano {done} stron")
    return 0


# --- parsowanie -------------------------------------------------------------------------

FIELDS = ["portal", "kind", "id", "url", "page", "added", "date_source", "district",
          "osiedle", "street", "area", "rooms", "floor", "price", "seller", "market",
          "source_code", "lat", "lon"]  # fmt: skip


def _num(s: str | None) -> float | None:
    if s is None:
        return None
    s = html_lib.unescape(s).replace("\xa0", "").replace(" ", "").replace(",", ".")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _txt(s: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse_adresowo(html: str, kind: str, page: int) -> list[dict]:
    rows = []
    for card in html.split("data-offer-card")[1:]:
        card = card.split("data-offer-expand")[0]
        m_id = re.search(r'data-id="(\d+)"', card)
        m_url = re.search(r'href="(/o/[^"]+)"', card)
        if not m_id or not m_url:
            continue
        ps = [_txt(x) for x in re.findall(r"<p[^>]*>(.*?)</p>", card, re.S)]
        price = area = rooms = None
        for p in ps:
            if p.endswith("zł") and price is None:
                price = _num(p)
            elif p.endswith("m²") and area is None:
                area = _num(p)
            elif p.endswith("pok.") and rooms is None:
                rooms = _num(p)
        h2 = re.search(r"<h2[^>]*>(.*?)</h2>", card, re.S)
        spans = (
            [_txt(x) for x in re.findall(r"<span[^>]*>([^<]*)</span>", h2.group(1))] if h2 else []
        )
        spans = [s for s in spans if s]
        loc = next((s for s in spans if s.startswith("Warszawa")), None)
        street = next(
            (s for s in spans if re.match(r"^(ul\.|al\.|pl\.|os\.|rondo|skwer)", s, re.I)), None
        )
        seller_txt = " ".join(spans).lower()
        seller = ("private" if "bez pośredników" in seller_txt else
                  "agency" if ("agent" in seller_txt or "biur" in seller_txt) else
                  "developer" if "dewelop" in seller_txt else "unknown")  # fmt: skip
        district, osiedle = to_district(loc)
        district = district or district_from_slug(m_url.group(1))
        rows.append({
            "portal": "adresowo", "kind": kind, "id": m_id.group(1),
            "url": ADRESOWO + m_url.group(1), "page": page, "added": "", "date_source": "",
            "district": district or "", "osiedle": osiedle or "", "street": street or "",
            "area": area, "rooms": int(rooms) if rooms else "", "floor": "", "price": price,
            "seller": seller, "market": "primary" if seller == "developer" else "",
            "source_code": "", "lat": "", "lon": "",
        })  # fmt: skip
    return rows


_OFERTY_ROW = re.compile(r'<tr id="id_(\d+)" class="property[^"]*"(.*?)</tr>', re.S)


def parse_oferty(html: str, kind: str, page: int) -> list[dict]:
    rows = []
    for pid, body in _OFERTY_ROW.findall(html):
        cell = {k: _txt(v) for k, v in re.findall(r'<td class="cell_(\w+)">(.*?)</td>', body, re.S)}
        m_url = re.search(r"openOffer\(event,'([^']+)'", body) or re.search(
            r'href="(https://www\.oferty\.net/[^"]+)"', body
        )
        titles = re.findall(r'title="(Oferta[^"]*)"', body)
        loc = re.search(r'<td class="cell_location">\s*<a[^>]*>([^<]*)</a>', body)
        added = re.search(r"dodano:\s*(?:(\d\d)-(\d\d)-(\d{4})|(dziś|wczoraj))", body)
        added_iso = ""
        if added and added.group(4):
            added_iso = (TODAY - timedelta(days=added.group(4) == "wczoraj")).isoformat()
        elif added:
            added_iso = f"{added.group(3)}-{added.group(2)}-{added.group(1)}"
        code = re.search(r"NET-([\w-]+)", body)
        t = " ".join(titles).lower()
        seller = ("private" if "bezpośrednia" in t else "developer" if "pierwotnego" in t
                  else "agency")  # fmt: skip
        district, osiedle = to_district(loc.group(1) if loc else None)
        district = district or (district_from_slug(m_url.group(1)) if m_url else None)
        street = cell.get("street", "")
        floor = cell.get("floor", "")
        fl = None
        if floor:
            fl = 0 if floor.lower().startswith("parter") else _num(floor)
        rows.append({
            "portal": "oferty-net", "kind": kind, "id": pid,
            "url": m_url.group(1) if m_url else "", "page": page,
            "added": added_iso, "date_source": "list" if added_iso else "",
            "district": district or "", "osiedle": osiedle or "", "street": street,
            "area": _num(cell.get("area")), "rooms": int(_num(cell.get("rooms")) or 0) or "",
            "floor": "" if fl is None else int(fl), "price": _num(cell.get("price")),
            "seller": seller, "market": "primary" if seller == "developer" else "secondary",
            "source_code": code.group(1) if code else "", "lat": "", "lon": "",
        })  # fmt: skip
    return rows


def counter(portal: str, html: str) -> int | None:
    if portal == "adresowo":
        m = re.search(r"re\.totalOffers\s*=\s*(\d+)", html)
    else:
        m = re.search(r"Znaleziono <b>(\d+)</b>", html)
    return int(m.group(1)) if m else None


_REL = re.compile(
    r"dodana\s+(dzisiaj|wczoraj|przedwczoraj|(\d+)\s+dni\s+temu|(\d{1,2})\.(\d\d)\.(\d{4}))"
)
_REL_DAYS = {"dzisiaj": 0, "wczoraj": 1, "przedwczoraj": 2}


def adresowo_detail(html: str) -> dict:
    """Pola strony ogłoszenia Adresowo: data dodania (względna; „ponad tydzień/miesiąc temu”
    nie daje daty), współrzędne, piętro, typ ogłoszeniodawcy."""
    out: dict = {}
    text = _txt(re.sub(r"<script.*?</script>", " ", html, flags=re.S))
    m = _REL.search(text)
    if m:
        if m.group(1) in _REL_DAYS:
            out["added"] = (TODAY - timedelta(days=_REL_DAYS[m.group(1)])).isoformat()
        elif m.group(2):
            out["added"] = (TODAY - timedelta(days=int(m.group(2)))).isoformat()
        else:
            out["added"] = f"{m.group(5)}-{int(m.group(4)):02d}-{int(m.group(3)):02d}"
    rel = re.search(r"dodana\s+([^.]{0,40}?temu|dzisiaj|wczoraj|przedwczoraj)", text)
    if rel:
        out["added_text"] = rel.group(0)
    g = re.search(r'"latitude":\s*([\d.]+),\s*"longitude":\s*([\d.]+)', html)
    if g:
        out["lat"], out["lon"] = float(g.group(1)), float(g.group(2))
    # piętro z JSON-LD: "... - 50 m² - 5 piętro" / "... - parter" (tekst strony bywa mylący:
    # „8 piętrowym budynku”)
    name = re.search(r'"name":\s*"Warszawa[^"]*?- (?:(\d+) pi\\u0119tro|(parter))"', html)
    fl = (name.group(1) or name.group(2)) if name else None
    if fl is not None:
        out["floor"] = 0 if fl == "parter" else int(fl)
    out["seller"] = (
        "agency"
        if "Ogłoszenie biura nieruchomości" in text
        else ("private" if "bez pośredników" in text.lower() else "unknown")
    )
    out["otodom_link"] = "otodom.pl" in html
    return out


def oferty_detail(html: str) -> dict:
    out: dict = {}
    g = re.search(r'lat="([\d.]+)"[^>]*lng="([\d.]+)"', html)
    if g:
        out["lat"], out["lon"] = float(g.group(1)), float(g.group(2))
    out["otodom_link"] = "otodom.pl" in html
    m = re.search(r"(?:Źródło|źródło)[^<]{0,40}<[^>]*>([^<]{2,60})", html)
    if m:
        out["source"] = _txt(m.group(1))
    return out


def cmd_parse(a: argparse.Namespace) -> int:
    raw, out = Path(a.raw), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    meta: dict = {}
    for kind in ("sale", "rent"):
        rows: list[dict] = []
        seen: set[str] = set()
        files = sorted(raw.glob(f"{kind}-p*.html"))
        for fp in files:
            html = fp.read_text(encoding="utf-8")
            page = int(fp.stem.split("-p")[1])
            if page == 1:
                meta[kind] = {"counter": counter(a.portal, html), "pages": len(files)}
            parsed = (parse_adresowo if a.portal == "adresowo" else parse_oferty)(html, kind, page)
            for r in parsed:
                if r["id"] not in seen:
                    seen.add(r["id"])
                    rows.append(r)
        if not rows:
            continue
        meta[kind]["rows"] = len(rows)
        # dane ze stron ogłoszeń (podpróba): data, współrzędne, piętro
        det = {}
        for fp in raw.glob("detail-*.html"):
            html = fp.read_text(encoding="utf-8")
            d = adresowo_detail(html) if a.portal == "adresowo" else oferty_detail(html)
            key = fp.stem.removeprefix("detail-")
            det[key] = d
        for r in rows:
            key = re.sub(r"[^A-Za-z0-9]+", "_", r["url"].rsplit("/", 1)[-1])[-60:]
            d = det.get(key)
            if d:
                for k in ("lat", "lon", "floor"):
                    if d.get(k) not in (None, "") and r.get(k) in (None, ""):
                        r[k] = d[k]
                if d.get("added") and not r["added"]:
                    r["added"], r["date_source"] = d["added"], "detail"
        if a.portal == "adresowo":
            calibrate_dates(rows)
        path = out / f"{a.portal}-{kind}.csv"
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, FIELDS)
            w.writeheader()
            w.writerows(rows)
        print(f"{path}: {len(rows)} wierszy")
    (out / f"{a.portal}-meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return 0


def calibrate_dates(rows: list[dict]) -> None:
    """Adresowo: data dodania tylko na stronie ogłoszenia — ID rosną w czasie, więc dla
    pozostałych data z interpolacji ID między ogłoszeniami z datą (`date_source = id`)."""
    pts = sorted(
        (int(r["id"]), date.fromisoformat(r["added"]).toordinal())
        for r in rows
        if r["date_source"] == "detail"
    )
    if len(pts) < 2:
        return
    # wymuszenie monotoniczności (odświeżone ogłoszenia z datą odświeżenia psują krzywą)
    mono: list[tuple[int, int]] = []
    for i, d in pts:
        if mono and d < mono[-1][1]:
            continue
        mono.append((i, d))
    (i_a, d_a), (i_b, d_b) = mono[0], mono[-1]
    slope = (d_b - d_a) / max(1, i_b - i_a)  # dni na jedno ID (ekstrapolacja poza punkty)
    for r in rows:
        if r["date_source"]:
            continue
        i = int(r["id"])
        if i <= i_a or i >= i_b:
            ref_i, ref_d = (i_a, d_a) if i <= i_a else (i_b, d_b)
            d = round(ref_d + slope * (i - ref_i))
        else:
            for (i0, d0), (i1, d1) in itertools.pairwise(mono):
                if i0 <= i <= i1:
                    d = round(d0 + (d1 - d0) * (i - i0) / max(1, i1 - i0))
                    break
        d = min(d, TODAY.toordinal())
        r["added"], r["date_source"] = date.fromordinal(d).isoformat(), "id"


# --- weryfikacja na Otodom ----------------------------------------------------------------


def otodom_query(r: dict) -> str | None:
    from realestate.portals.base import slugify
    from realestate.portals.otodom import _WORDS, BASE, CITY_PATHS

    if not r.get("district") or not r.get("area") or not r.get("price"):
        return None
    area, price = float(r["area"]), float(r["price"])
    q = {
        "limit": "72",
        "areaMin": f"{area - 1:.0f}", "areaMax": f"{area + 1:.0f}",
        "priceMin": f"{price * 0.97:.0f}", "priceMax": f"{price * 1.03:.0f}",
    }  # fmt: skip
    if r.get("rooms"):
        q["roomsNumber"] = f"[{_WORDS[min(int(r['rooms']), 10)]}]"
    base = f"{BASE}/pl/wyniki/sprzedaz/mieszkanie/{CITY_PATHS['warszawa']}/{slugify(r['district'])}"
    return f"{base}?{urlencode(q, safe='[],')}"


def cmd_verify(a: argparse.Namespace) -> int:
    """Dla wierszy z pliku (portal,id) — wyszukiwanie Otodom bez filtra wieku."""
    from realestate.fetch import FetchError, PortalBlocked

    raw = Path(a.raw)
    raw.mkdir(parents=True, exist_ok=True)
    with Path(a.csv).open(encoding="utf-8") as fh:
        rows = {r["id"]: r for r in csv.DictReader(fh)}
    wanted = [x for x in Path(a.ids).read_text(encoding="utf-8").split() if x]
    with _fetcher() as f:
        for pid in wanted:
            target = raw / f"otodom-{a.portal}-{pid}.html"
            if target.exists():
                continue
            url = otodom_query(rows[pid])
            if url is None:
                print(f"{pid}: brak danych do zapytania")
                continue
            try:
                html = f.get(url, portal="otodom", expect="__NEXT_DATA__")
            except PortalBlocked as e:
                print(f"BLOKADA otodom: {e.reason} - przerwano")
                return 1
            except FetchError as e:
                print(f"{pid}: {e}")
                continue
            target.write_text(html, encoding="utf-8")
            print(f"ok {pid}")
    return 0


def verify_result(raw: Path, portal: str, r: dict) -> dict | None:
    """Wynik zapisanego wyszukiwania Otodom: najlepsze trafienie (metraż ±1, cena ±3 %)."""
    fp = raw / f"otodom-{portal}-{r['id']}.html"
    if not fp.exists():
        return None
    from realestate.portals.otodom import OtodomPortal

    page = OtodomPortal().parse_search(fp.read_text(encoding="utf-8"))
    hits = []
    for s in page.items:
        if s.area_m2 is None or s.price is None:
            continue
        if abs(s.area_m2 - float(r["area"])) > 1.0:
            continue
        if abs(s.price - float(r["price"])) / float(r["price"]) > 0.03:
            continue
        street_ok = _street_eq(r.get("street"), s.street)
        if street_ok is False:
            continue  # inna ulica — inne mieszkanie
        hits.append((street_ok is True, s))
    if not hits:
        return {"found": False, "n_results": len(page.items)}
    hits.sort(key=lambda x: (not x[0], abs(x[1].area_m2 - float(r["area"]))))
    same_street, s = hits[0]
    return {
        "found": True, "same_street": same_street, "url": s.url,
        "created": s.published_at.date().isoformat() if s.published_at else "",
        "street": s.street or "", "n_hits": len(hits),
    }  # fmt: skip


# --- pomiar ----------------------------------------------------------------------------------


def _street_key(s: str | None) -> str | None:
    if not s:
        return None
    from realestate.portals.base import split_street

    name, _ = split_street(s)
    if not name:
        return None
    k = _fold(name)
    k = re.sub(r"^(aleja|plac|osiedle|al|pl|os|ulica)\s+", "", k)
    k = re.sub(r"[^a-z0-9 ]", " ", k).split()
    return k[-1] if k else None  # nazwisko w „Jana Pawła II” itp. — ostatni człon


def _street_eq(a: str | None, b: str | None) -> bool | None:
    ka, kb = _street_key(a), _street_key(b)
    if not ka or not kb:
        return None
    n = min(len(ka), len(kb), 5)  # odmiana: „Kadrowa”/„Kadrowej”
    return ka[:n] == kb[:n]


@dataclass
class Prop:
    id: int
    facts: object
    street: str | None
    urls: list[str]
    active: bool
    published: list[str] = field(default_factory=list)
    district: str | None = None


def _load_cfg(path: Path, load_config):
    """Konfiguracja użytkownika (tylko odczyt). Klucze nowsze niż ta gałąź są pomijane."""
    from realestate.config import AppConfig, ConfigError

    try:
        return load_config(path)
    except ConfigError:
        import yaml
        from pydantic import BaseModel

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

        def strip(model: type[BaseModel], d: dict) -> dict:
            out = {}
            for k, v in d.items():
                f = model.model_fields.get(k)
                if f is None:
                    print(f"pominieto nieznany klucz konfiguracji: {k}")
                    continue
                ann = f.annotation
                if isinstance(v, dict) and isinstance(ann, type) and issubclass(ann, BaseModel):
                    v = strip(ann, v)
                out[k] = v
            return out

        return AppConfig.model_validate(strip(AppConfig, data))


def load_db(db: Path, cfg_path: Path):
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from realestate.config import load_config
    from realestate.db.models import Property, Rental
    from realestate.db.session import make_engine, session_factory
    from realestate.services import recalc
    from realestate.services.merge import _facts
    from realestate.services.properties import effective_value

    cfg = _load_cfg(cfg_path, load_config)
    eng = make_engine(f"sqlite:///{db.as_posix()}")  # kopia bazy; niczego nie zapisujemy
    s = session_factory(eng)()
    props: list[Prop] = []
    q = (
        select(Property)
        .where(Property.merged_into_id.is_(None))
        .options(selectinload(Property.listings), selectinload(Property.overrides))
    )
    for p in s.scalars(q):
        f = _facts(p)
        if f is None:
            continue
        props.append(Prop(
            id=p.id, facts=f, street=effective_value(p, "street"),
            urls=[x.url for x in p.listings], active=p.active,
            published=[x.published_at.date().isoformat() for x in p.listings if x.published_at],
            district=effective_value(p, "district"),
        ))  # fmt: skip
    groups = recalc.offer_groups(s)
    rentals = [
        (r.portal, _fold(r.district) if r.district else None, r.area_m2, r.rooms, r.rent,
         _street_key(r.street), r.portal_id)
        for r in s.scalars(select(Rental).where(Rental.ignored.is_(False)))
    ]  # fmt: skip
    return cfg, s, props, groups, rentals


def facts_for(r: dict):
    from realestate.services.merge import _Facts

    def f(x):
        return float(x) if x not in (None, "") else None

    return _Facts(
        id=-1, area=f(r["area"]), price=f(r["price"]),
        rooms=int(r["rooms"]) if r.get("rooms") not in (None, "") else None,
        floor=int(r["floor"]) if r.get("floor") not in (None, "") else None,
        # współrzędne Adresowo są przybliżone (do 440 m od budynku) — porównanie bez nich
        lat=None, lon=None,
        district=_fold(r["district"]) if r.get("district") else None,
        phones=set(), contacts=set(),
    )  # fmt: skip


def classify(r: dict, props: list[Prop], cfg) -> dict:
    """`duplikat` / `prawdopodobny duplikat` / `unikalna` + nieruchomość i powód.

    Rdzeń: `merge.compare` (DATA-07) na kopii konfiguracji bez `require_contact`. Poprawki
    z samokontroli: Adresowo podaje metraż w pełnych m² (tolerancja 1 m²); ta sama ulica
    wystarcza zamiast etykiety dzielnicy (ulice na granicy dzielnic, osiedla); zgodne co do
    złotówki cena, metraż, pokoje i piętro bez ulicy — `duplikat`."""
    from realestate.services.merge import compare

    if r.get("area") in (None, "") or r.get("price") in (None, ""):
        return {"cls": "brak danych", "reason": "brak metrażu lub ceny"}
    a = facts_for(r)
    own_district = a.district
    strict = cfg.model_copy(deep=True)
    strict.merge.require_contact = False
    if r.get("portal") == "adresowo":
        strict.merge.area_tolerance_m2 = max(strict.merge.area_tolerance_m2, 1.0)
    best: tuple | None = None
    for p in props:
        b = p.facts
        if abs(b.area - a.area) > 1.5 + 1e-9:
            continue
        st = _street_eq(r.get("street"), p.street)
        if st is False:
            continue  # inna ulica — inne mieszkanie
        a.district = b.district if st is True else own_district
        hit = compare(a, b, strict)
        a.district = own_district
        dp = abs(a.price - b.price) / max(a.price, b.price) * 100
        if hit is not None:
            score, reasons = hit
            if st is True:
                if own_district != b.district:
                    reasons = [x for x in reasons if not x.startswith("ta sama dzielnica")]
                    reasons.append(f"dzielnica {r.get('district') or '?'} / {p.district or '?'}")
                cand = (3, score + 1, p, "; ".join([*reasons, "ta sama ulica"]))
            else:
                exact = (dp < 0.5 and abs(a.area - b.area) <= 0.1 and a.rooms is not None
                         and b.rooms is not None and a.floor is not None
                         and b.floor is not None)  # fmt: skip
                tail = (
                    "zgodne co do złotówki, metraż, pokoje i piętro"
                    if exact
                    else ("ulica nieznana po jednej stronie")
                )
                cand = (3 if exact else 2, score, p, "; ".join([*reasons, tail]))
        else:
            # luźniej: zmiana ceny/metrażu, ta sama ulica, bez sprzecznych pokoi
            if st is not True or dp > 8:
                continue
            if a.rooms is not None and b.rooms is not None and a.rooms != b.rooms:
                continue
            why = (f"luźne: metraż {a.area:g}/{b.area:g} m²; cena różni się o {dp:.1f} %; "
                   "ta sama ulica")  # fmt: skip
            if a.rooms is not None and b.rooms is not None:
                why += f"; pokoje {a.rooms}"
            if a.floor is not None and b.floor is not None:
                why += f"; piętro {a.floor}/{b.floor}" + ("" if a.floor == b.floor else " (różne!)")
            cand = (1, -dp, p, why)
        if best is None or cand[:2] > best[:2]:
            best = cand
    if best is None:
        return {"cls": "unikalna", "reason": ""}
    level, _, p, why = best
    cls = "duplikat" if level == 3 else "prawdopodobny duplikat"
    otodom = next((u for u in p.urls if "otodom" in u), p.urls[0] if p.urls else "")
    olx = next((u for u in p.urls if "olx" in u), "")
    return {"cls": cls, "reason": why, "prop": p.id, "listing_url": otodom, "olx_url": olx,
            "prop_active": p.active}  # fmt: skip


PROFILE1_DISTRICTS = {"Mokotów", "Wola", "Ochota"}
WINDOW_P1 = date(2026, 12, 2)  # profil 1: 14 dni, skany 15-16.12 (dzień zapasu)
WINDOW_P2 = date(2026, 12, 14)  # profil 2: 2 dni
WINDOW_END = date(2026, 12, 15)  # ostatni skan 16.12 po południu — 16.12 poza oknem


def criteria(r: dict) -> tuple[bool, bool]:
    """(spełnia profil 1, spełnia profil 2) — kryteria bez okna czasowego."""
    try:
        area, price = float(r["area"]), float(r["price"])
    except TypeError, ValueError:
        return False, False
    rooms = int(r["rooms"]) if r.get("rooms") not in (None, "") else None
    m2 = price / area if area else 0
    base = price <= 900_000 and m2 <= 18_000
    p1 = (base and r.get("district") in PROFILE1_DISTRICTS and 35 <= area <= 70
          and (rooms is None or 2 <= rooms <= 3))  # fmt: skip
    p2 = base and m2 >= 5000 and 25 <= area <= 70 and (rooms is None or 1 <= rooms <= 4)
    return p1, p2


def in_window(r: dict) -> bool | None:
    p1, p2 = criteria(r)
    if not r.get("added") or r["added"].startswith("<"):
        return None if (p1 or p2) and not r.get("added") else False
    d = date.fromisoformat(r["added"])
    if d > WINDOW_END:
        return False
    return (p1 and d >= WINDOW_P1) or (p2 and d >= WINDOW_P2)


def opportunity(r: dict, groups, cfg) -> tuple[float | None, int]:
    from realestate.services import calc

    key = (_fold(r["district"]), r.get("market") or "secondary") if r.get("district") else None
    sample = groups.get(key, {}) if key else {}
    if len(sample) < cfg.opportunity.min_offer_samples:
        return None, len(sample)
    med = calc.median(sample.values())
    return calc.discount_pct(float(r["price"]) / float(r["area"]), med), len(sample)


def approx_roi(r: dict, rentals, cfg) -> tuple[float | None, int]:
    from realestate.services import calc

    area = float(r["area"])
    rooms = int(r["rooms"]) if r.get("rooms") not in (None, "") else None
    d = _fold(r["district"]) if r.get("district") else None
    m = cfg.rental_match
    sample = [
        rent for (_p, dist, ar, rm, rent, _s, _id) in rentals
        if dist == d and rent and ar and abs(ar - area) <= area * m.area_tolerance_pct / 100
        and (rooms is None or rm is None or abs(rm - rooms) <= m.rooms_tolerance)
    ]  # fmt: skip
    if len(sample) < m.min_samples:
        return None, len(sample)
    rent = calc.median(sample)
    res = calc.compute(calc.CalcInputs(price=float(r["price"]), area_m2=area,
                                       market=r.get("market") or None,
                                       monthly_rent=rent), cfg)  # fmt: skip
    return res.roi_pct, len(sample)


def rent_match(r: dict, rentals) -> str:
    """Najem: duplikat oferty z bazy (metraż ±0,5, najem ±3 %, pokoje, dzielnica/ulica)."""
    try:
        area, rent = float(r["area"]), float(r["price"])
    except TypeError, ValueError:
        return "brak danych"
    rooms = int(r["rooms"]) if r.get("rooms") not in (None, "") else None
    d = _fold(r["district"]) if r.get("district") else None
    sk = _street_key(r.get("street"))
    loose = False
    for _p, dist, ar, rm, rr, st, _id in rentals:
        if not ar or not rr or abs(ar - area) > 0.5 or abs(rr - rent) / max(rr, rent) > 0.03:
            continue
        if rooms is not None and rm is not None and rooms != rm:
            continue
        if sk and st:
            if sk[:5] == st[:5]:
                return "duplikat"
            continue
        if d and dist == d:
            loose = True
    return "prawdopodobny duplikat" if loose else "unikalna"


def _fmt(v, nd=0):
    if v in (None, ""):
        return ""
    v = float(v)
    return f"{v:,.{nd}f}".replace(",", " ")


def cmd_measure(a: argparse.Namespace) -> int:
    out = Path(a.out)
    cfg, _s, props, groups, rentals = load_db(Path(a.db), Path(a.config))
    rnd = random.Random(SEED)
    summary: dict = {"seed": SEED, "db_properties": len(props), "portals": {}}
    kontrola: list[str] = []
    verify_ids: dict[str, list[str]] = {}
    for portal in a.portals:
        sale_p = out / f"{portal}-sale.csv"
        if not sale_p.exists():
            continue
        rows = list(csv.DictReader(sale_p.open(encoding="utf-8")))
        meta = json.loads((out / f"{portal}-meta.json").read_text(encoding="utf-8"))
        vraw = Path(a.verify_raw)
        res_rows = []
        for r in rows:
            c = classify(r, props, cfg)
            p1, p2 = criteria(r)
            win = in_window(r)
            ok = r.get("district") and r.get("price") and r.get("area")
            disc, n_off = opportunity(r, groups, cfg) if ok else (None, 0)
            row = {**r, **c, "crit_p1": p1, "crit_p2": p2, "in_window": win,
                   "discount_pct": None if disc is None else round(disc, 1),
                   "offers_sample": n_off}  # fmt: skip
            row["pre_opportunity"] = bool(
                (p1 or p2) and disc is not None and disc >= cfg.opportunity.discount_threshold_pct
            )
            if row["pre_opportunity"] and row["cls"] == "unikalna":
                roi, n_rent = approx_roi(r, rentals, cfg)
                row["roi_approx"] = None if roi is None else round(roi, 2)
                row["rent_sample"] = n_rent
            v = verify_result(vraw, portal, r) if vraw.exists() else None
            if v is not None:
                if v["found"]:
                    created = f" (dodano {v['created']})" if v["created"] else ""
                    weak = "" if v["same_street"] else " [ulica niepotwierdzona]"
                    row["verify"] = f"na Otodom: {v['url']}{created}{weak}"
                else:
                    row["verify"] = f"brak na Otodom ({v['n_results']} wyników zapytania)"
                row["verify_found"] = v["found"]
                row["verify_strict"] = bool(v["found"] and v["same_street"])
            res_rows.append(row)
        # podpróba do weryfikacji na Otodom (stratyfikowana, ziarno SEED):
        # W — unikalne w oknie (do 15), O — unikalne w kryteriach poza oknem (do 10),
        # wszystkie unikalne wstępne okazje w oknie + do 5 poza oknem
        uniq = [x for x in res_rows if x["cls"] == "unikalna" and (x["crit_p1"] or x["crit_p2"])]
        by_row = {x["id"]: x for x in res_rows}
        u_win = [x for x in uniq if x["in_window"]]
        u_out = [x for x in uniq if not x["in_window"]]
        strata = {
            "W": {x["id"] for x in rnd.sample(u_win, min(15, len(u_win)))},
            "O": {x["id"] for x in rnd.sample(u_out, min(10, len(u_out)))},
        }
        o_win = [x for x in u_win if x["pre_opportunity"]]
        o_out = [x for x in u_out if x["pre_opportunity"]]
        strata["OW"] = {x["id"] for x in o_win}
        strata["OO"] = {x["id"] for x in rnd.sample(o_out, min(5, len(o_out)))}
        done = {x["id"] for x in uniq if "verify_found" in x}
        if done:
            # weryfikację przerwała blokada Otodom, a klasyfikacja zmieniła się po samokontroli:
            # próbą są zapisane wyniki (wylosowane wcześniej tym samym ziarnem) nadal `unikalna`
            strata["W"] = {i for i in done if by_row[i]["in_window"]}
            strata["O"] = {i for i in done if not by_row[i]["in_window"]}
            strata["OO"] = {i for i in done if by_row[i]["pre_opportunity"]} - strata["OW"]
        verify_ids[portal] = sorted(set().union(*strata.values()), key=int)
        _write_classified(out / f"{portal}-classified.csv", res_rows)
        summary["portals"][portal] = _summarize(res_rows, meta, strata)
        rent_p = out / f"{portal}-rent.csv"
        if rent_p.exists():
            rr = list(csv.DictReader(rent_p.open(encoding="utf-8")))
            cls = [rent_match(x, rentals) for x in rr]
            summary["portals"][portal]["rent"] = {
                "rows": len(rr), "counter": meta.get("rent", {}).get("counter"),
                "pages": meta.get("rent", {}).get("pages"),
                **{k: cls.count(k) for k in ("duplikat", "prawdopodobny duplikat", "unikalna",
                                             "brak danych")},
                "with_street": sum(1 for x in rr if x.get("street")),
                "with_district": sum(1 for x in rr if x.get("district")),
            }  # fmt: skip
        kontrola += _kontrola_section(portal, res_rows, rnd)
    for portal, ids in verify_ids.items():
        (out / f"{portal}-verify-ids.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
    summary["olx"] = olx_reference(Path(a.db))
    (out / "summary.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False, default=str), encoding="utf-8"
    )
    _write_kontrola(out / "kontrola.md", kontrola)
    print(f"zapisano: {out / 'summary.json'}, {out / 'kontrola.md'}, *-classified.csv")
    return 0


CLS_FIELDS = [*FIELDS, "cls", "reason", "prop", "prop_url", "listing_url", "olx_url",
                       "crit_p1", "crit_p2", "in_window", "discount_pct", "offers_sample",
                       "pre_opportunity", "roi_approx", "rent_sample", "verify"]  # fmt: skip


def _write_classified(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, CLS_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "prop_url": APP.format(id=r["prop"]) if r.get("prop") else ""})


def _rate(k: int, n: int) -> dict:
    """Odsetek z przedziałem Wilsona 95 %."""
    if n == 0:
        return {"k": k, "n": 0, "pct": None, "ci95": None}
    z, p = 1.96, k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / den
    return {"k": k, "n": n, "pct": round(100 * p, 1),
            "ci95": [round(100 * (mid - half), 1), round(100 * (mid + half), 1)]}  # fmt: skip


def _summarize(rows: list[dict], meta: dict, strata: dict[str, set[str]]) -> dict:
    crit = [r for r in rows if r["crit_p1"] or r["crit_p2"]]
    win = [r for r in crit if r["in_window"] is True]
    out: dict = {"sale": {**meta.get("sale", {})}}
    s = out["sale"]
    s["in_criteria"] = len(crit)
    s["in_window"] = len(win)
    s["no_date_in_criteria"] = sum(1 for r in crit if r["in_window"] is None)
    for name, group in (("window", win), ("criteria", crit)):
        g = {}
        for seller in ("all", "private", "agency", "developer"):
            sub = group if seller == "all" else [r for r in group if r["seller"] == seller]
            u = sum(1 for r in sub if r["cls"] == "unikalna")
            pd = sum(1 for r in sub if r["cls"] == "prawdopodobny duplikat")
            d = sum(1 for r in sub if r["cls"] == "duplikat")
            g[seller] = {"n": len(sub), "duplikat": d, "prawdopodobny": pd, "unikalna": u,
                         "unique_rate": _rate(u, len(sub))}  # fmt: skip
        s[name] = g
    by_id = {r["id"]: r for r in rows}

    def checked(ids: set[str]) -> list[dict]:
        return [by_id[i] for i in sorted(ids, key=int) if "verify_found" in by_id[i]]

    s["verify"] = {}
    fr = {}
    for key, ids in (("window", strata["W"]), ("outside", strata["O"])):
        ver = checked(ids)
        k = sum(1 for r in ver if r["verify_found"])
        ks = sum(1 for r in ver if r["verify_strict"])
        s["verify"][key] = {"sampled": len(ids), "checked": len(ver), "found_on_otodom": k,
                            "found_same_street": ks, "false_unique_rate": _rate(k, len(ver)),
                            "false_unique_rate_strict": _rate(ks, len(ver))}  # fmt: skip
        fr[key] = k / len(ver) if ver else 0.0
    win = s["window"]["all"]
    win["unique_corrected_pct"] = (
        None if not win["n"] else round(100 * win["unikalna"] * (1 - fr["window"]) / win["n"], 1)
    )
    cr = s["criteria"]["all"]
    u_w = win["unikalna"]
    cr["unique_corrected_pct"] = (
        None if not cr["n"] else round(
            100 * (u_w * (1 - fr["window"]) + (cr["unikalna"] - u_w) * (1 - fr["outside"]))
            / cr["n"], 1)
    )  # fmt: skip
    opps = [by_id[i] for i in sorted(strata["OW"] | strata["OO"], key=int)]
    s["pre_opportunities_unique"] = [
        {"id": r["id"], "url": r["url"], "district": r["district"], "street": r["street"],
         "area": r["area"], "rooms": r["rooms"], "price": r["price"], "seller": r["seller"],
         "discount_pct": r["discount_pct"], "roi_approx": r.get("roi_approx"),
         "in_window": r["in_window"], "verify": r.get("verify", "")}
        for r in opps
    ]  # fmt: skip
    s["pre_opportunities_unique_window"] = len(strata["OW"])
    s["pre_opportunities_unique_window_confirmed"] = sum(
        1 for i in strata["OW"] if by_id[i].get("verify_found") is False
    )
    s["pre_opportunities_unique_criteria"] = sum(
        1 for r in rows if r["pre_opportunity"] and r["cls"] == "unikalna"
    )
    oo = checked(strata["OO"])
    s["pre_opportunities_outside_checked"] = {
        "checked": len(oo),
        "found_on_otodom": sum(1 for r in oo if r["verify_found"]),
    }
    s["pre_opportunities_all"] = sum(1 for r in rows if r["pre_opportunity"])
    s["quality"] = {
        k: sum(1 for r in rows if r.get(k) not in (None, "")) for k in
        ("district", "street", "area", "rooms", "floor", "price", "added", "lat")
    }  # fmt: skip
    s["quality"]["rows"] = len(rows)
    s["quality"]["added_from_list"] = sum(1 for r in rows if r["date_source"] == "list")
    s["quality"]["unknown_osiedle"] = sorted({r["osiedle"] for r in rows if not r["district"]})
    s["sellers"] = {k: sum(1 for r in rows if r["seller"] == k)
                    for k in ("private", "agency", "developer", "unknown")}  # fmt: skip
    return out


def _kontrola_section(portal: str, rows: list[dict], rnd: random.Random) -> list[str]:
    by = {c: [r for r in rows if r["cls"] == c] for c in
          ("unikalna", "duplikat", "prawdopodobny duplikat")}  # fmt: skip
    pick = []
    # unikalne: najpierw te zweryfikowane na Otodom (podpróba), potem losowo
    ver = [r for r in by["unikalna"] if "verify_found" in r]
    rest = [r for r in by["unikalna"] if "verify_found" not in r]
    u = sorted(ver, key=lambda r: r["id"])[:15]
    u += rnd.sample(rest, min(15 - len(u), len(rest)))
    pick += u
    pick += rnd.sample(by["duplikat"], min(15, len(by["duplikat"])))
    pick += sorted(by["prawdopodobny duplikat"], key=lambda r: r["id"])[:15]
    lines = [f"## {portal}", "",
             f"Wybrano: {len(u)} `unikalna`, {min(15, len(by['duplikat']))} `duplikat`, "
             f"{min(15, len(by['prawdopodobny duplikat']))} `prawdopodobny duplikat`.", "",
             "| # | Klasyfikacja | Oferta | Dzielnica / ulica | m² | Pok. | Piętro | Cena | "
             "Dodano (w oknie?) | Dopasowana nieruchomość | Powód | Weryfikacja na Otodom | OK? |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for i, r in enumerate(pick, 1):
        match = ""
        if r.get("prop"):
            match = f"[{r['prop']}]({APP.format(id=r['prop'])})"
            if r.get("listing_url"):
                match += f" / [ogłoszenie]({r['listing_url']})"
            if r.get("olx_url"):
                match += f" / [OLX]({r['olx_url']})"
        loc = " / ".join(x for x in (r["district"] or r["osiedle"], r["street"]) if x)
        cells = [str(i), r["cls"], f"[{r['id']}]({r['url']})", loc, _fmt(r["area"], 1),
                 str(r["rooms"]), str(r["floor"]), _fmt(r["price"]),
                 f"{r['added']}{'~' if r['date_source'] == 'id' else ''} "
                 f"({'tak' if r['in_window'] else 'nie'})", match,
                 r.get("reason", "").replace("|", "/"),
                 r.get("verify", "").replace("|", "/"), ""]  # fmt: skip
        lines.append("| " + " | ".join(cells) + " |")
    return [*lines, ""]


def _write_kontrola(path: Path, sections: list[str]) -> None:
    head = [
        "---", "type: source", "title: Kontrola wyrywkowa dopasowania ofert Adresowo i Oferty.net",
        "date: 2026-12-16", "---", "",
        "# Kontrola wyrywkowa — Adresowo.pl i Oferty.net vs baza (2026-12-16)", "",
        f"Losowanie: `random.Random({SEED})` w `scripts/portal_coverage.py measure`. Na portal: "
        "do 15 `unikalna` (najpierw te sprawdzone wyszukiwaniem na Otodom), do 15 `duplikat`, "
        "wszystkie `prawdopodobny duplikat` (maks. 15).", "",
        "Kolumna **OK?** — do wypełnienia: `tak` (klasyfikacja poprawna) / `nie` + uwaga. "
        "Linki do nieruchomości działają przy uruchomionym `realestate serve` na tej samej "
        "bazie. Pełna klasyfikacja: `{portal}-classified.csv`.", "",
        "**Dodano** — data dodania z portalu; `~` = data szacowana z numeru ogłoszenia "
        "(Adresowo pokazuje datę tylko na stronie ogłoszenia). **W oknie** — oferta spełnia "
        "kryteria profilu i jest w oknie czasowym bazy (README).", "",
        "**Weryfikacja na Otodom** — wynik wyszukiwania Otodom bez filtra wieku (metraż +-1 m², "
        "cena +-3 %, pokoje, dzielnica); `[ulica niepotwierdzona]` — trafienie bez ulicy po "
        "stronie Otodom. Weryfikację przerwała blokada Otodom (AWS WAF) po 21 zapytaniach — "
        "oferty Oferty.net nie są zweryfikowane.", "",
    ]  # fmt: skip
    path.write_text("\n".join(head + sections), encoding="utf-8")


def olx_reference(db: Path) -> dict:
    import sqlite3

    c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    q = c.execute
    olx_props = [r[0] for r in q("select distinct property_id from listing where portal='olx'")]
    only_olx = q(
        "select count(*) from property p where p.merged_into_id is null and exists (select 1 "
        "from listing l where l.property_id=p.id and l.portal='olx') and not exists (select 1 "
        "from listing l where l.property_id=p.id and l.portal='otodom')"
    ).fetchone()[0]
    opp = q(
        "select p.id from property p join analysis a on a.property_id=p.id where "
        "a.is_opportunity and not exists (select 1 from listing l where l.property_id=p.id "
        "and l.portal='otodom') and exists (select 1 from listing l where "
        "l.property_id=p.id and l.portal='olx')"
    ).fetchall()
    active = q("select count(*) from property where active and merged_into_id is null").fetchone()[
        0
    ]
    rent = dict(q("select portal, count(*) from rental group by portal").fetchall())
    quality = q(
        "select count(*), sum(p.street is not null), sum(p.lat is not null), "
        "sum(p.floor is not null) from property p where exists (select 1 from listing l where "
        "l.property_id=p.id and l.portal='olx') and not exists (select 1 from listing l "
        "where l.property_id=p.id and l.portal='otodom')"
    ).fetchone()
    return {"listings": q("select count(*) from listing where portal='olx'").fetchone()[0],
            "properties": len(olx_props), "unique": only_olx, "active_properties": active,
            "unique_opportunities": [r[0] for r in opp], "rentals": rent,
            "unique_quality": dict(zip(("n", "street", "lat", "floor"), quality,
                                       strict=True))}  # fmt: skip


# --- CLI ---------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("portal", choices=["adresowo", "oferty-net"])
    f.add_argument("kind", choices=["sale", "rent", "detail"])
    f.add_argument("--raw", required=True)
    f.add_argument("--pages", type=int, default=1)
    f.add_argument("--first", type=int, default=1)
    f.add_argument("--urls", help="plik z URL-ami ogłoszeń (detail)")
    f.add_argument("--force", action="store_true")
    p = sub.add_parser("parse")
    p.add_argument("portal", choices=["adresowo", "oferty-net"])
    p.add_argument("--raw", required=True)
    p.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("portal", choices=["adresowo", "oferty-net"])
    v.add_argument("--csv", required=True)
    v.add_argument("--ids", required=True)
    v.add_argument("--raw", required=True)
    m = sub.add_parser("measure")
    m.add_argument("--db", required=True, help="KOPIA bazy (sqlite3 backup)")
    m.add_argument("--config", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--verify-raw", required=True)
    m.add_argument("--portals", nargs="+", default=["adresowo", "oferty-net"])
    a = ap.parse_args(argv)
    return {"fetch": cmd_fetch, "parse": cmd_parse, "verify": cmd_verify,
            "measure": cmd_measure}[a.cmd](a)  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
