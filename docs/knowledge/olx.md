---
type: concept
title: OLX — dane i zachowanie portalu
updated: 2026-12-16
sources: [../sources/research-2026-12-14.md, ../sources/olx-phones-2026-12-16.md, ../sources/e31-check-2026-12-16.md]
---

# OLX

Wtyczka `src/realestate/portals/olx.py` (E3.1, SCAN-10): sprzedaż i najem mieszkań w Warszawie. Dużo ofert prywatnych; większość ogłoszeń biur to **kopie z Otodom** (ta sama grupa).

## Dostęp (2026-12-16)

- Zwykły GET (httpx, nagłówki przeglądarki) → **HTTP 200**, bez wyzwania; strona wyników ≈ 4,5 MB, ogłoszenia ≈ 2 MB.
- **Bezgłowy Playwright → 403 CloudFront** („Request blocked”) na całym serwisie. Fallback `Fetcher` do przeglądarki nic tu nie da — po blokadzie HTTP skan OLX kończy się błędem `blocked` (SCAN-09, bez obchodzenia).
- Widoczna przeglądarka (Playwright, bez logowania) — strona działa normalnie; baner cookies OneTrust.

## Wyszukiwanie

`https://www.olx.pl/nieruchomosci/mieszkania/{sprzedaz|wynajem}/warszawa/?…`

| Parametr | Z profilu | Uwagi |
|---|---|---|
| `search[order]=created_at:desc` | | najnowsze; w sprzedaży nie ściśle wg `createdTime` (odświeżenia) |
| `search[filter_float_price:from|to]` | `price_min/max` | |
| `search[filter_float_price_per_m:from|to]` | `price_m2_min/max` | tylko sprzedaż |
| `search[filter_float_m:from|to]` | `area_min/max` | |
| `search[filter_enum_rooms][i]` | `rooms_min..rooms_max` | `one`…`four`; `four` = 4 i więcej |
| `search[district_id]` | `districts` (jedno zapytanie na dzielnicę) | 18 dzielnic — `DISTRICT_IDS` |
| `page` | 2…`max_pages` | maks. 25 stron (1000 pozycji), 40 na stronę + do 12 promowanych |

Brak filtra wieku ogłoszenia — `max_age_days` tylko lokalnie (po `createdTime`).

## Dane — `window.__PRERENDERED_STATE__`

Łańcuch JS z JSON-em (dwa `json.loads`). Wyniki: `listing.listing{pageNumber (od 0), totalPages, ads[]}`; ogłoszenie: `ad.ad`. **Pozycja wyników ma te same pola co strona ogłoszenia**, łącznie z pełnym opisem — wtyczka przekazuje je w `ListingSummary.detail`, a skan stosuje od razu (bez kolejki szczegółów, bez dodatkowych zapytań).

| Pole | Znaczenie |
|---|---|
| `id` | stałe ID (liczba) |
| `price.regularPrice.value` | cena (sprzedaż) / najem miesięczny |
| `params[]{key, normalizedValue}` | `m` (metraż), `rooms` (`one`…`four`), `floor_select` (`floor_0` parter, `floor_-1` suterena, `floor_11` > 10, `floor_17` poddasze), `market` (`primary`/`secondary`), `price_per_m`, `builttype`, `furniture`; najem: `rent` = czynsz administracyjny (bywa równy cenie najmu — wtedy pomijany) |
| `location{cityName, districtName}` | miasto, dzielnica — bez ulicy |
| `map{lat, lon, radius, show_detailed}` | `show_detailed` + `radius 0` — dokładna pinezka; inaczej przybliżona (`radius 7`, traktowany jako km) — współrzędne pomijane |
| `isBusiness`, `user{company_name, name}`, `contact{name}` | biuro: `company_name`; kopie Otodom mają w `user.name` osobę (agenta), `company_name` puste |
| `createdTime` | data publikacji (ISO z offsetem) |
| `externalUrl`, `partner.code = otodom_pl` | kopia ogłoszenia Otodom (link do oryginału) |
| `isPromoted`, `metaData.promoted` | promowane — prawdziwe ogłoszenia o stałych ID |

- Ulica: brak pola. W najmie wtyczka wyłuskuje „ul. …/al. …/pl. …” z tytułu lub opisu (forma bywa odmieniona — Nominatim może nie znaleźć, wtedy dzielnica). W sprzedaży adres ustala LLM.
- **Brak pozycji zastępczych** podobnych do Otodom (ID ≥ 9·10⁹, data 1999) — 2026-12-16.

## Kopie Otodom (SCAN-10)

`externalUrl = https://www.otodom.pl/pl/oferta/{slug}-ID{klucz}` — klucz `ID…` jest stały i taki sam jak na końcu `listing.url` Otodom w bazie. Skan: sprzedaż — ogłoszenie OLX dołączane do nieruchomości oryginału (gdy jest w bazie), inaczej pominięte; najem — zawsze pominięte. Udział kopii: sprzedaż 37/52 (strona 1 bez filtrów), Mokotów z filtrami 38/40; najem 15/51.

## Telefony (SCAN-06, decyzja 0010)

- „Pokaż numer” bez logowania: `GET /api/v1/offers/{id}/limited-phones/` (+ `POST …/phone-view/`) — działa tylko z widocznej przeglądarki; httpx dostaje **403 CloudFront**, bezgłowa przeglądarka — 403 na całym serwisie. Numeru nie ma w HTML.
- Wniosek: wtyczka **nie pobiera telefonów**; numer z opisu ogłoszenia (komórkowy) lub ręcznie.
- Kopie Otodom mają `protectPhone: true`.

## Do ustalenia

- Jednostka `map.radius` (km?) i rozrzut pinezki przybliżonej.
- Ta sama oferta najmu wystawiona osobno na OLX i Otodom liczy się dwa razy do średniej (deduplikacja najmu — poza E3.1).
- Wygląd strony blokady przy większej liczbie zapytań HTTP (dotąd tylko 200).
