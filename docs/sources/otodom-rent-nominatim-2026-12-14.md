---
type: source
title: Otodom najem i Nominatim — weryfikacja na żywo 2026-12-14
date: 2026-12-14
method: scripts (httpx) i `realestate scan --profile najem-test` w osobnej konfiguracji (katalog tymczasowy), max_pages 1
---

# Otodom najem i Nominatim — weryfikacja (2026-12-14)

## Zapytania
- Otodom: 3 strony wyników najmu (1 rozpoznawcza, 2 w skanach), 3 strony ofert (1 rozpoznawcza, 2 w skanie — lokalizacja z mapy). Opóźnienia 2–5 s, bez blokad.
- Nominatim: 4 zapytania na fixtures + 16 w skanie + 1 sprawdzenie poprawki = **21**, odstęp ≥ 1 s, User-Agent `realestate-personal-tool`.

## Wyniki najmu (cała Warszawa, `limit=36`, najnowsze)
- 7542 oferty, 210 stron; strona 1: 37 pozycji (36 + kopia oferty pod ID `9000062405`).
- `totalPrice` = najem, `rentPrice` = czynsz administracyjny (30/37 obecny, bywa `0`), ulica 34/37, numer w polu `number` 0/37 (raz w nazwie: `… 33A/18`), `mapDetails.radius`: 0, 100, 7500.
- Strona oferty bez ulicy: `ad.location.coordinates` (52.205708, 21.183372 — Międzylesie), `mapDetails.radius: 0`; `characteristics` bez czynszu, z `deposit` (kaucja).

## Fixtures
| Plik | Źródło | Zawartość |
|---|---|---|
| `otodom/search_rent.html` | strona 1 wyników najmu (powyżej) | 8 wybranych pozycji: z numerem w nazwie (lokal zmieniony na `/1`), bez ulicy, z „ul.”, czynsz 0 i brak, promień 7500 |
| `otodom/rent_ad_4Eptf.html` | `/pl/oferta/miedzylesie-spokojna-okolica-ID4Eptf` | oferta bez ulicy, współrzędne z mapy |
| `nominatim/building.json` | `street=33A Jana Kazimierza&city=Warszawa` | budynek (`house_number`) |
| `nominatim/street.json` | `street=Zajęcza&city=Warszawa` | ulica (`highway`) |
| `nominatim/empty.json` | `street=Nieistniejąca Testowa` | `[]` |
| `nominatim/district.json` | `q=Mokotów, Warszawa` | dzielnica (`suburb`) |
Fixtures z `limit=1` (przed zmianą na 5) — kształt odpowiedzi ten sam.

## Skan próbny
| Przebieg | Najem nowe / zakt. | Nominatim | Strony ofert | Zlokalizowane | W kolejce |
|---|---|---|---|---|---|
| 1 (limit 16 zapytań) | 37 / 0 | 16 | 0 | 16 (1 building, 15 street) | 21 |
| 2 (limit 0 zapytań) | 0 / 37 | 0 | 2 | 2 (pinezki, promień 0 i 100) | 19 |

Kontrola współrzędnych: wszystkie w granicach Warszawy (52,136–52,327; 20,938–21,215). Błąd: „Tadeusza Rejtana” (Mokotów) → 52,2435; 21,2152 (Wesoła). Po poprawce (wybór wyniku z dzielnicy ogłoszenia) → 52,2079; 21,0204 — właściwa ulica, 13,8 km od błędnego punktu.
