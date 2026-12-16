---
type: source
title: OLX i „pokaż numer” Otodom/OLX — rozpoznanie (2026-12-16)
date: 2026-12-16
method: httpx (nagłówki zwykłej przeglądarki, opóźnienia ≥ 3 s), Playwright (bezgłowy i widoczny, profil w worktree); 4 strony wyników OLX, 3 strony ogłoszeń, 1 ogłoszenie Otodom; numery telefonów i nazwiska osób prywatnych pominięte
---

# OLX — rozpoznanie (E3.1)

## Wyszukiwanie (httpx, HTTP 200, ≈ 4,5 MB na stronę)
- `https://www.olx.pl/nieruchomosci/mieszkania/sprzedaz/warszawa/` (kategoria 14), `…/wynajem/warszawa/` (kategoria 15).
- Dane: `window.__PRERENDERED_STATE__ = "…"` — JSON zapisany jako łańcuch JS (dwukrotne `json.loads`). Ścieżka: `listing.listing{pageNumber (od 0), totalElements (maks. 1000), visibleElements, totalPages (maks. 25), ads[], metaData{promoted[], facets.district[]}, params}`.
- Zapytanie z filtrami (sprawdzone — `params` w odpowiedzi odzwierciedla wszystkie):
  `?search[order]=created_at:desc&search[filter_float_price:to]=900000&search[filter_float_m:from]=35&search[filter_float_m:to]=70&search[filter_enum_rooms][0]=two&search[filter_enum_rooms][1]=three&search[filter_float_price_per_m:to]=18000&search[district_id]=353&page=2` → 85 wyników, 3 strony, 40 pozycji na stronie 2, wszystkie z Mokotowa, w zakresie.
- Filtry kategorii 14: `filter_float_price`, `filter_float_price_per_m`, `filter_float_m`, `filter_enum_rooms` (`one`, `two`, `three`, `four` = 4 i więcej), `filter_enum_market`, `filter_enum_floor_select`, `filter_enum_builttype`, `filter_enum_furniture`, `owner_type`; sortowanie `relevance:desc`, `created_at:desc`, `filter_float_price:asc|desc`. Kategoria 15 (najem) — bez `price_per_m`; dodatkowo `filter_enum_pets`, `filter_enum_winda`, `filter_enum_parking`.
- Dzielnice (`district_id`, z `facets.district`): Śródmieście 351, Mokotów 353, Ochota 355, Włochy 357, Wola 359, Rembertów 361, Żoliborz 363, Białołęka 365, Bemowo 367, Bielany 369, Ursus 371, Ursynów 373, Wilanów 375, Targówek 377, Praga-Północ 379, Praga-Południe 381, Wawer 383, Wesoła 533.

## Pozycja `ads[]` (wyniki = strona ogłoszenia)
Klucze: `id` (liczba, stała), `url`, `title`, `description` (HTML z `<br />`, pełny — identyczny jak na stronie ogłoszenia), `createdTime`, `lastRefreshTime`, `pushupTime`, `validToTime` (ISO z offsetem), `isActive`, `status`, `isBusiness`, `isPromoted`, `promotion{top_ad,options}`, `externalUrl`, `partner{code}`, `protectPhone`, `params[]{key,name,value,normalizedValue}`, `price.regularPrice{value,negotiable}`, `location{cityName, districtName, districtId, regionName}`, `map{lat,lon,radius,show_detailed,zoom}`, `contact{name,phone,chat}`, `user{id,name,company_name,created,lastSeen,…}`, `photos[]`.

`params` (sprzedaż, strona 1, 52 pozycje): `price_per_m`, `floor_select` (`floor_0`…`floor_10`, `floor_11` = powyżej 10, `floor_17` = poddasze, `floor_-1` = suterena), `furniture`, `market` (`primary`/`secondary`), `builttype`, `m`, `rooms` (`one`…`four`), `developer_url` (5). Najem (51): `m`, `rooms`, `furniture`, `builttype`, `floor_select` (48), `rent` — „czynsz (dodatkowo)” (47; czasem równy cenie najmu — błąd ogłoszeniodawcy), `winda`, `pets`, `parking`.

Strona ogłoszenia (`/d/oferta/…-ID….html`, 2 MB): `__PRERENDERED_STATE__.ad.ad` — te same pola co pozycja wyników (bez `searchReason`), `ad.fragments` puste. **Nie trzeba jej otwierać.**

## Kopie Otodom
`partner.code = "otodom_pl"`, `externalUrl = https://www.otodom.pl/pl/oferta/{slug}-ID{krótkie id}` (ten sam format co `listing.url` Otodom w bazie), `protectPhone: true`, zwykle `map.show_detailed: true` i `radius: 0`. Sprzedaż strona 1 (bez filtrów, sortowanie domyślne): 37/52; Mokotów z filtrami, strona 2: 38/40. Najem (`created_at:desc`) strona 1: 15/51. Strona OLX takiej kopii to zwykła strona OLX (bez przekierowania).

## Promowane i zastępcze
`metaData.promoted` = indeksy pozycji promowanych (0, 1, 2, 13, 14, 15, 26, 27, 28, 39, 40, 41 przy 52 pozycjach); to prawdziwe ogłoszenia o stałych ID, część spoza filtrów (np. inna dzielnica przy filtrze dzielnicy — nie zaobserwowano, ale możliwe) i spoza sortowania. **Brak pozycji zastępczych** podobnych do Otodom (ID ≥ 9·10⁹, data 1999). Przy wyszukiwaniu z filtrami (`created_at:desc`, strona 2) `promoted: []`.

## Mapa
`show_detailed: true`, `radius: 0` — dokładna pinezka; `show_detailed: false` — przybliżona, `radius` 7 (przy `zoom` 13; strona wyszukiwania miasta: `radius 1.5`, `zoom 12` — jednostka niepewna, traktujemy jako km). Wszystkie ogłoszenia prywatne z próby — przybliżone.

## Sortowanie
`created_at:desc` w najmie daje kolejność wg `createdTime` (z promowanymi wplecionymi); w sprzedaży z filtrami kolejność nie jest ściśle wg `createdTime` (np. 2026-07-10 przed 2026-12-01 na stronie 2) — prawdopodobnie odświeżenia.

## Blokady
- httpx: strony wyników i ogłoszeń — 200 (7 zapytań, odstęp ≥ 3 s).
- Playwright **bezgłowy** (Chromium, trwały profil, `locale=pl-PL`): strona ogłoszenia → **403 CloudFront** („The request could not be satisfied. Request blocked.”), także zaraz po udanym zapytaniu httpx.
- Playwright **widoczny** (bez logowania): strona ładuje się normalnie, baner cookies OneTrust.

## „Pokaż numer” — OLX
- Widoczna przeglądarka, bez logowania: kliknięcie `[data-testid=show-phone]` (lub `ad-contact-phone` „Zadzwoń”) pokazuje numer. Zapytania: `GET https://www.olx.pl/api/v1/offers/{id}/limited-phones/` i `POST https://www.olx.pl/api/v1/offers/{id}/phone-view/`.
- httpx `GET …/limited-phones/` (nagłówki przeglądarki, `Accept: application/json`) → **403 CloudFront** (HTML „Request blocked”).
- Ogłoszenie-kopia Otodom (`protectPhone: true`) — przycisku numeru nie udało się kliknąć (niewidoczny).
- Numer **nie występuje** w HTML strony ogłoszenia.
- Wniosek: numer z OLX tylko z widocznej przeglądarki (interakcja użytkownika) — automatycznie nie ([decyzja 0010](../decisions/0010-telefony-bez-obchodzenia-zabezpieczen.md)).

## „Pokaż numer” — Otodom
- Playwright bezgłowy, ogłoszenie biura: przycisk „Pokaż numer” (zasłonięty dymkiem „Podoba Ci się ta nieruchomość?” — kliknięcie wymuszone). Zapytanie: `POST https://www.otodom.pl/api/query`, `operationName: AdContactPhoneNumbers`, zmienne `{"id": "<ad id>", "shouldIncludeOwnerAccountPhone": true}`, nagłówki m.in. `x-captcha-token` (reCAPTCHA Enterprise, klucz witryny w `recaptcha/enterprise/reload?k=…`), `re-fp-session`.
- Odpowiedź (200): `{"errors":[{"message":"request was rejected by the captcha", "path":["ad","ownerAccount","contacts","phoneNumber"]}], "data":{"ad":{"ownerAccount":{"contacts":{"phoneNumber":""}}}}}`.
- Wniosek: numer z Otodom wymaga przejścia reCAPTCHA — automatycznie nie (decyzja 0005/0010).
