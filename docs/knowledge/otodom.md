---
type: concept
title: Otodom — dane i zachowanie portalu
updated: 2026-12-16
sources: [../sources/research-2026-12-14.md, ../sources/otodom-fixtures-2026-12-14.md, ../sources/otodom-rent-nominatim-2026-12-14.md, ../sources/olx-phones-2026-12-16.md, ../sources/portal-coverage-2026-12/README.md]
---

# Otodom

Największy polski portal nieruchomości; sprzedaż i najem. Brak publicznego API — scraping. Należy do tej samej grupy co OLX; wiele ogłoszeń OLX to kopie z Otodom (rozpoznawane po kluczu `ID…` z adresu — [olx.md](olx.md)). Wtyczka: `src/realestate/portals/otodom.py`.

## Dostęp (zweryfikowane 2026-12-14, E1.2)

- Zwykły GET (httpx) z przeglądarkowym User-Agent i `Accept-Language: pl` → **HTTP 200**, bez wyzwania. W dwóch skanach testowych (2 × 1 strona wyników + 20 ogłoszeń, opóźnienia 2–5 s) — **żadnej blokady**.
- Playwright (bezgłowe Chromium, trwały profil): strona ładuje się z `__NEXT_DATA__`, pojawia się baner **OneTrust**; przycisk `#onetrust-accept-btn-handler` działa, po kliknięciu w profilu są ciasteczka `OptanonAlertBoxClosed`, `OptanonConsent`.
- Strony wyzwania/CAPTCHA nie widzieliśmy — znaczniki w `fetch/blocking.py` są ogólne (Cloudflare, DataDome, reCAPTCHA/hCaptcha/Turnstile, 403/429). Zwykłe strony Otodom ładują skrypty `/cdn-cgi/challenge-platform/`, dlatego strona z `__NEXT_DATA__` nigdy nie jest uznawana za blokadę (poza 403/429).

- **2026-12-16 (analiza pokrycia portali):** 21 wyszukiwań z wąskimi filtrami (dzielnica,
  `areaMin/Max` ±1 m², `priceMin/Max` ±3 %, `roomsNumber`, `limit=72`, bez `daysSinceCreated`)
  w ~1,5 min (opóźnienia 2–5 s) → kolejne zapytanie: **HTTP 405, strona „Human Verification”
  (AWS WAF, `window.gokuProps`)** — zwykłym HTTP bez `__NEXT_DATA__`. `Fetcher` zgłosił to jako
  `no-data` (brak znacznika danych), nie jako CAPTCHA — znacznik `awsWafCookieDomainList` /
  „Human Verification” warto dodać do `BLOCK_MARKERS`. Pobieranie przerwano (decyzja 0005).
  Do sprawdzenia, czy blokada dotyczy też zwykłego skanu z tego samego adresu IP i jak długo trwa.

## Wyszukiwanie

`https://www.otodom.pl/pl/wyniki/{sprzedaz|wynajem}/mieszkanie/mazowieckie/warszawa/warszawa/warszawa[/{dzielnica}]?…`

| Parametr | Z profilu | Uwagi |
|---|---|---|
| `limit` | 36 | stała |
| `priceMin`, `priceMax` | `price_min/max` | |
| `pricePerMeterMin`, `pricePerMeterMax` | `price_m2_min/max` | działa (skan na żywo: maks. 17 974 zł/m² przy limicie 18 000) |
| `areaMin`, `areaMax` | `area_min/max` | |
| `roomsNumber` | `[TWO,THREE]` | słowa ONE…TEN, MORE; nawiasy bez kodowania |
| `daysSinceCreated` | najmniejsza z {1,3,7,14,30} ≥ `max_age_days` | > 30 → bez parametru (filtr lokalny) |
| `by=LATEST&direction=DESC` | | najnowsze najpierw |
| `page` | 1…`max_pages` | |

- Dzielnica jako segment ścieżki: nazwa bez polskich znaków (`Praga-Południe` → `praga-poludnie`, `Białołęka` → `bialoleka`). Jedno wyszukiwanie na dzielnicę; pusta lista = całe miasto.
- Strona 1 zwraca 36 pozycji **+ promowane** (w teście: 37 przy `limit=36`). Promowane mogą być spoza zapytania → filtr lokalny wszystkich kryteriów.
- Obsługiwane miasto: tylko Warszawa (`CITY_PATHS`).

## Dane wyników — `props.pageProps.data.searchAds`

- `pagination{itemsPerPage,totalItems,totalPages,currentPage}`.
- `items[]`: `id`, `slug` (→ `/pl/oferta/{slug}`), `title`, `totalPrice{value}`, `pricePerSquareMeter{value}`, `areaInSquareMeters`, `roomsNumber` (`TWO`), `floorNumber` (`GROUND`, `FIRST`…`TENTH`, `ABOVE_TENTH`, `CELLAR`, `GARRET`), **`rentPrice{value}` = czynsz administracyjny**, `agency{name,type}`, `isPrivateOwner`, `isPromoted`, `hidePrice`, `createdAtFirst` (ISO, `+00:00`), `dateCreated`, `developmentId` (> 0 → rynek pierwotny), `location.address.street{name,number}`, `location.reverseGeocoding.locations[]` (`locationLevel`: `voivodeship`, `city_or_village`, `district`, `residential`), `advertOwner.contacts[].name` (agent).

## Dane ogłoszenia — `props.pageProps.ad`

- `id`, `title`, `url`, `market` (`SECONDARY`/`PRIMARY`), `advertiserType` (`business`/`private`), `createdAt`, `modifiedAt`, `status` (`active`), `description` (HTML z `<br>`, `<p>`, `<ul>`).
- `characteristics[]{key,value,localizedValue}`: `price`, `rent`, `price_per_m`, `m`, `rooms_num`, `floor_no` (`floor_2`, `ground_floor`), `building_floors_num`, `build_year`, `market`, `building_type`, `building_material`, `heating`.
- **Ogrzewanie i stan wykończenia** (E1.8, 330 migawek bazy użytkownika, 2026-12-15): `heating` — `urban` (243), `boiler_room` (4), `gas` (3), brak (80); znane też `electrical`, `tiled_stove`, `other`. `construction_status` — `to_completion` (do wykończenia: 97, w tym 79 z 82 ofert rynku pierwotnego), `ready_to_use` (92), `to_renovation` (64), brak (77). `to_completion` → `developer`, `ready_to_use` → `ready`; `to_renovation` nie rozróżnia remontu pełnego i częściowego — rozstrzyga LLM.
- `target{…}` — te same dane w innej postaci (`Floor_no: ["floor_2"]`, `Extras_types`, `Rent`).
- `location.coordinates{latitude,longitude}`, `location.address.street`, `location.reverseGeocoding` jak w wynikach.
- `agency{name,address,…}`, `owner`, `contactDetails{name,type,hasPhoneNumber,phones:[]}`.
- **Telefon nie jest w danych strony** (`phones: []`, `hasPhoneNumber: true`) — „pokaż numer” to osobne zapytanie (SCAN-06), patrz niżej.

## Telefon — „Pokaż numer” (2026-12-16, E3.1)

- GraphQL `POST https://www.otodom.pl/api/query`, `operationName: AdContactPhoneNumbers`, zmienne `{"id": "<ad.id>", "shouldIncludeOwnerAccountPhone": true}` (lub `contactIds`).
- Wymaga nagłówka **`x-captcha-token`** (reCAPTCHA Enterprise, wykonywane przez skrypt strony po kliknięciu). Z bezgłowej przeglądarki: `{"errors":[{"message":"request was rejected by the captcha"}]}`, `phoneNumber: ""`.
- Wniosek ([decyzja 0010](../decisions/0010-telefony-bez-obchodzenia-zabezpieczen.md)): **bez automatycznego pobierania**; telefon z opisu ogłoszenia lub ręcznie.
- Przycisk bywa zasłonięty dymkiem „Podoba Ci się ta nieruchomość?” (zwykłe kliknięcie Playwright kończy się przekroczeniem czasu).
- Pełna strona ogłoszenia ≈ 0,5 MB; snapshot `ad` (JSON) zapisywany do `paths.snapshot_dir`.

## Najem (zweryfikowane 2026-12-14, E1.3)

- URL jak sprzedaż, segment `wynajem`; struktura `searchAds` ta sama. Cała Warszawa: ok. 7,5 tys. ofert (210 stron po 36). Przy `max_pages: 20` skan widzi ~720 najnowszych dziennie — starsze, wciąż wystawione, po 7 dniach stają się nieaktywne, ale liczą się do średniej przez `rental.history_days` (RENT-02).
- `totalPrice{value}` = **najem miesięczny**, `rentPrice{value}` = **czynsz administracyjny** (bywa `0` albo brak).
- **Brak współrzędnych** w wynikach. `location.mapDetails.radius` — promień przybliżenia pinezki (0 = dokładna, widziane 100, 7500).
- Ulica `location.address.street.name` w ~90 %; `number` praktycznie zawsze `null`, numer i lokal bywają w nazwie (`Jana Kazimierza 33A/18`); prefiksy `ul.`, `Aleja …` — normalizacja `split_street` (`portals/base.py`).
- Na stronie 1 trafia się pozycja z ID `9000…` będąca kopią innej oferty — zapisywana jako osobna oferta (do rozważenia przy dopasowaniu).
- Strona oferty: `ad.location.coordinates{latitude,longitude}` i `ad.location.mapDetails{radius,zoom}`; `characteristics` mają `deposit` (kaucja), bez ogrzewania.

## Do ustalenia

- Wygląd strony wyzwania/CAPTCHA Otodom (jeszcze nie wystąpiła).
- Ogłoszenie prywatne (pola `owner`/`contactDetails` przy `advertiserType: private`).
- Czy pozycje z ID `9000…` w wynikach najmu to zawsze kopie (deduplikacja ofert najmu).

## Rzuty mieszkań (2026-12-16, E1.12)
- Migawka ogłoszenia: `floorPlans` — lista URL obrazków rzutu (CDN `ireland.apollo.olxcdn.com/v1/files/…/image`); `images[]` ma pole `isFloorPlan`. Rzut ma ok. 47 % aktywnych ofert 45–80 m² (136 z 289). Obrazki pobierają się zwykłym GET (`image/jpeg`). Część „rzutów” to wizualizacje 3D z meblami ([źródło](../sources/floorplan-trial-2026-12-16.md)).
