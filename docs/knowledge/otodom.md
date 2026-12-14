---
type: concept
title: Otodom — dane i zachowanie portalu
updated: 2026-12-14
sources: [../sources/research-2026-12-14.md, ../sources/otodom-fixtures-2026-12-14.md]
---

# Otodom

Największy polski portal nieruchomości; sprzedaż i najem. Brak publicznego API — scraping. Należy do tej samej grupy co OLX; wiele ogłoszeń OLX to kopie z Otodom. Wtyczka: `src/realestate/portals/otodom.py`.

## Dostęp (zweryfikowane 2026-12-14, E1.2)

- Zwykły GET (httpx) z przeglądarkowym User-Agent i `Accept-Language: pl` → **HTTP 200**, bez wyzwania. W dwóch skanach testowych (2 × 1 strona wyników + 20 ogłoszeń, opóźnienia 2–5 s) — **żadnej blokady**.
- Playwright (bezgłowe Chromium, trwały profil): strona ładuje się z `__NEXT_DATA__`, pojawia się baner **OneTrust**; przycisk `#onetrust-accept-btn-handler` działa, po kliknięciu w profilu są ciasteczka `OptanonAlertBoxClosed`, `OptanonConsent`.
- Strony wyzwania/CAPTCHA nie widzieliśmy — znaczniki w `fetch/blocking.py` są ogólne (Cloudflare, DataDome, reCAPTCHA/hCaptcha/Turnstile, 403/429). Zwykłe strony Otodom ładują skrypty `/cdn-cgi/challenge-platform/`, dlatego strona z `__NEXT_DATA__` nigdy nie jest uznawana za blokadę (poza 403/429).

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
- `target{…}` — te same dane w innej postaci (`Floor_no: ["floor_2"]`, `Extras_types`, `Rent`).
- `location.coordinates{latitude,longitude}`, `location.address.street`, `location.reverseGeocoding` jak w wynikach.
- `agency{name,address,…}`, `owner`, `contactDetails{name,type,hasPhoneNumber,phones:[]}`.
- **Telefon nie jest w danych strony** (`phones: []`, `hasPhoneNumber: true`) — „pokaż numer” to osobne zapytanie (E3, SCAN-06).
- Pełna strona ogłoszenia ≈ 0,5 MB; snapshot `ad` (JSON) zapisywany do `paths.snapshot_dir`.

## Do ustalenia

- Endpoint „pokaż numer” (E3).
- Wygląd strony wyzwania/CAPTCHA Otodom (jeszcze nie wystąpiła).
- Ogłoszenie prywatne (pola `owner`/`contactDetails` przy `advertiserType: private`).
