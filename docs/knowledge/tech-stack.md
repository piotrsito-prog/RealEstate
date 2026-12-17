---
type: concept
title: Stos technologiczny
updated: 2026-12-17
---

# Stos technologiczny

| Obszar | Wybór | Dlaczego | Odrzucona alternatywa |
|---|---|---|---|
| Język | Python 3.14 | najlepszy ekosystem do scrapingu, danych geo i LLM; 3.14 już zainstalowany (zmiana z 3.12 w E1.1) | Node/TypeScript — słabsze biblioteki geo/danych |
| Środowisko / zależności | uv (`pyproject.toml` + `uv.lock`) | szybkie, plik blokady wersji, proste w Dockerze | pip + venv — brak blokady wersji |
| Baza | SQLite | jeden użytkownik, zero administracji, łatwe kopie | PostgreSQL — niepotrzebny teraz; droga otwarta dzięki SQLAlchemy |
| ORM / migracje | SQLAlchemy 2 + Alembic | przenośność bazy, wersjonowany schemat | surowe SQL — brak migracji |
| HTTP | httpx (synchronicznie) | proste testy z `MockTransport`; async możliwe później | requests — brak podstawianego transportu |
| Przeglądarka | Playwright, własne Chromium (`playwright install chromium`), tylko przy blokadzie/JS, trwały profil na portal | cookies, JS, ręczne `browser-login`; bez wtyczek „stealth” (decyzja 0005) | Selenium — cięższy; systemowy Chrome — zależność od instalacji; pełny headless dla wszystkiego — wolniej, łatwiej o blokadę |
| WWW + API | FastAPI + szablony Jinja2 | jedno źródło dla WWW i REST, automatyczny OpenAPI pod Androida | SPA (React) — więcej pracy dla jednej osoby |
| Parser HTML (E3.2) | selectolax 1.0 (silnik lexbor: `selectolax.lexbor.LexborHTMLParser`) | szybki, selektory CSS, koła dla Windows bez kompilacji; dla portali z HTML renderowanym na serwerze (Adresowo, Oferty.net) | BeautifulSoup + lxml — wolniejszy, dwie zależności; wyrażenia regularne (`scripts/portal_coverage.py`) — kruche; `html.parser` — bez selektorów |
| Czas lokalny portali (E3.3) | własna reguła CET/CEST (`portals/oferty_net.py`: ostatnia niedziela marca/października, 01:00 UTC) | daty „dziś o 13:05” w czasie Warszawy → naiwny UTC; `zoneinfo` na Windows wymaga pakietu `tzdata` (nowa zależność dla jednej strefy) | `zoneinfo` + `tzdata`; zapis czasu lokalnego bez konwersji — niespójny z `utcnow` |
| Geokodowanie | Nominatim (OSM) | darmowe, wymagane w planie | Google Geocoding — płatne |
| Geo-obliczenia | pyproj (EPSG:2180 → WGS84), haversine | RCN w układzie PL-1992 | PostGIS — przerost formy przy SQLite |
| RCN | WFS `mapy.geoportal.gov.pl/wss/service/rcn` (GML 3.2, filtr FES 2.0, ElementTree); zapas: GeoPackage (sqlite3 + własny parser WKB) | oficjalne, darmowe od 13.02.2026 | scraping portali Warszawy; GeoParquet — wymagałby pyarrow (~100 MB), te same dane |
| LLM | `claude -p` (domyślnie), Anthropic API, Google Gemini — za interfejsem | subskrypcja Claude bez kosztów za token; zapasowi dostawcy | jeden dostawca na sztywno |
| Konfiguracja | YAML (`config.yaml`) + `.env`, walidacja pydantic | czytelna dla człowieka, walidacja typów | TOML/JSON — równoważne, YAML wygodniejszy dla list profili |
| E-mail | SMTP Gmail + hasło aplikacji | proste, bez OAuth | Gmail API — więcej konfiguracji |
| CLI | Typer | mało kodu, czytelna pomoc | argparse |
| Lint / format | ruff | jedno szybkie narzędzie do lintu i formatowania | flake8 + black + isort |
| Testy | pytest, nagrane odpowiedzi (fixtures) | testy bez sieci, deterministyczne | testy na żywych portalach |
| Wdrożenie | Docker Compose, cron | powtarzalne środowisko na serwerze Linux | systemd bez kontenera |
| Harmonogram dev | Harmonogram zadań Windows | środowisko testowe | — |

## Zainstalowane wersje (uv.lock, E1.1–E1.2)

| Pakiet | Wersja |
|---|---|
| Python | 3.14.7 |
| uv | 0.12.23 |
| SQLAlchemy | 2.1.10 |
| Alembic | 1.20.1 |
| pydantic / pydantic-settings | 2.14.4 / 2.16.4 |
| PyYAML | 6.0.4 |
| Typer | 0.29.3 |
| pytest | 9.2.0 |
| ruff | 0.17.7 |
| httpx (E1.2) | 0.29.0 |
| Playwright (E1.2) | 1.66.0 (Chromium 160, build 1259) |
| pyproj (E2) | 3.8.0 |
| selectolax (E3.2) | 1.0.2 |

E3.2: **selectolax 1.0.2**. Od 1.0 stary silnik Modest zgłasza `ImportError` przy `from selectolax.parser import HTMLParser` — tylko `selectolax.lexbor`. Pułapka lexbor: `node.css()` / `css_first()` dopasowują także sam węzeł, więc „czy ma dziecko `span`” sprawdzać przez bezpośrednie dzieci (`node.iter()`), nie `css_first("span")` (2026-12-17).

E1.16 bez nowych zależności (czasy: `time.monotonic`; nowa tabela `scan_stat`, migracja 0016).

E3.1 bez nowych zależności: OLX przez httpx (stan strony `window.__PRERENDERED_STATE__`, parser `json`). Bezgłowe Chromium Playwright jest na OLX blokowane (403 CloudFront) — dla OLX przeglądarka nie jest zapasem; „pokaż numer” Otodom/OLX wymaga reCAPTCHA lub widocznej przeglądarki, więc telefonów z portali nie pobieramy ([decyzja 0010](../decisions/0010-telefony-bez-obchodzenia-zabezpieczen.md)).

E1.8: **Leaflet 1.9.4** (BSD-2-Clause) w `web/static/leaflet/` (z rejestru npm, SHA-1 `23fae724…` zgodny z rejestrem; bez mapy źródeł) — bez CDN, jak htmx. Kafelki mapy ładuje przeglądarka z internetu: **ÖPNVKarte** (`tile.memomaps.de`, CC-BY-SA, linie i przystanki komunikacji miejskiej) i **OpenStreetMap** (`tile.openstreetmap.org`, zasady użycia kafelków OSMF — mały ruch, atrybucja) — [decyzja 0009](../decisions/0009-kafelki-mapy-z-internetu.md). Serwer aplikacji nie łączy się z serwerami kafelków. Mapa rysuje znaczniki na canvasie (`preferCanvas`; ~700 ofert w 4 km na Woli).

E1.9 bez nowych zależności: punkty okolicy z **Overpass API** (`overpass-api.de`, dane OSM, ODbL) — zapytanie z przeglądarki (`nwr(around:…)` dla przystanków, `shop=*`, wybranych `amenity`), wynik w `sessionStorage` (decyzja 0009, uzupełnienie).

E1.7 bez nowych zależności (procesy w tle: `subprocess`, sprawdzanie PID przez `ctypes` na Windows).

E1.6: FastAPI 0.168.1 (Starlette 1.10.0), uvicorn 0.57.0, Jinja2 3.1.6, python-multipart 0.0.34; **htmx 2.0.11** (BSD-2-Clause) jako plik `web/static/htmx.min.js` — bez CDN, strona działa offline w LAN. Testy przez `fastapi.testclient` (Starlette zgłasza ostrzeżenie o przejściu na `httpx2` — do obserwacji).

E1.5 bez nowych zależności (obliczenia: `statistics.median`, własna rata annuitetowa).

E1.4 bez nowych zależności: `claude -p` przez `subprocess` (Claude Code CLI 2.1.346, model `haiku`).

E1.3 bez nowych zależności: Nominatim przez httpx (`MockTransport` w testach), odległości — własny haversine.

E2: **pyproj 3.8.0** (PROJ w kole, MIT) — przeliczenie EPSG:2180 → WGS84 punktów RCN (`geo/crs.py`, `always_xy=True`). GML WFS parsowany biblioteką standardową (`xml.etree`), GeoPackage przez `sqlite3` + `struct` (nagłówek GPKG, WKB) — bez GDAL/fiona/pyarrow.

E3.3 bez nowych zależności: Oferty.net — selectolax (jak E3.2), base64 adresów miniatur ze standardowej biblioteki, czas Warszawy bez `zoneinfo`.

FastAPI i pyproj dochodzą w krokach, które ich używają (E1.6, E2).
