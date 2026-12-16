---
type: source
title: Pokrycie portali Adresowo.pl i Oferty.net wobec bazy — jednorazowa próbka (2026-12-16)
date: 2026-12-16
method: scripts/portal_coverage.py (fetch/parse/verify/measure); httpx przez realestate.fetch.Fetcher (opóźnienia 2-5 s, zwykły User-Agent, bez Playwright); kopia bazy przez sqlite3 backup API; config.yaml użytkownika tylko odczyt
---

# Pokrycie portali — surowe wyniki (2026-12-16)

Analiza wariantu A (bez zmian w `src/`): czy Adresowo.pl i Oferty.net wnoszą oferty, których
nie ma w bazie aplikacji (Otodom + OLX). Wnioski i tabela wskaźników:
[portal-coverage.md](../../knowledge/portal-coverage.md); opisy portali:
[adresowo.md](../../knowledge/adresowo.md), [oferty-net.md](../../knowledge/oferty-net.md).

## Pliki

| Plik | Zawartość |
|---|---|
| `adresowo-classified.csv`, `oferty-net-classified.csv` | wszystkie pobrane oferty sprzedaży z klasyfikacją (`cls`), dopasowaną nieruchomością (`prop`, `prop_url`, `listing_url`), kryteriami (`crit_p1`, `crit_p2`), oknem (`in_window`), rabatem (`discount_pct`), wstępną okazją, przybliżonym ROI i wynikiem weryfikacji na Otodom (`verify`) |
| `adresowo-rent.csv`, `oferty-net-rent.csv` | pobrane oferty najmu (pola jak sprzedaż, `price` = najem miesięczny) |
| `*-meta.json` | licznik ofert portalu, liczba stron i wierszy |
| `*-verify-ids.txt` | podpróba do weryfikacji na Otodom (losowanie, ziarno 20261216) |
| `summary.json` | wskaźniki (liczebności, odsetki z przedziałem Wilsona 95 %, weryfikacja, okazje, jakość pól, OLX) |
| [kontrola.md](kontrola.md) | wyrywkowa kontrola dla użytkownika (kolumna „OK?”) |

Bez opisów ogłoszeń, nazw biur, nazwisk i telefonów. Surowe strony HTML i zapytania Otodom
zostały w scratchpadzie sesji (nie w repozytorium).

## Zapytania (wszystkie HTTP 200, chyba że zaznaczono)

| Portal | Zapytania | Co |
|---|---|---|
| Adresowo | 58 | `robots.txt`, `main.min.js`, 30 stron wyników sprzedaży (21 niepustych — strony 22–30 wracają do strony 1), 4 strony najmu, 21 stron ogłoszeń (kalibracja dat 11, samokontrola duplikatów 10) |
| Oferty.net | 40 | `robots.txt`, 4 strony rozpoznania, 28 stron sprzedaży (komplet dla filtra), 4 strony najmu, 3 strony ogłoszeń |
| Otodom | 22 | 21 wyszukiwań weryfikacyjnych, potem **HTTP 405 „Human Verification” (AWS WAF)**; 1 zapytanie diagnostyczne (ta sama strona) — przerwano wg decyzji 0005 |

Żadnej CAPTCHA ani blokady na Adresowo i Oferty.net. Na stronach Adresowo jest ukryty
`g-recaptcha` (formularz kontaktu) — `detect_block` uznałby go za CAPTCHA, dlatego pobieranie
podaje znacznik danych (`data-offer-card`, `GeoCoordinates`), jak w `Fetcher`.

## Metoda

1. **Pobranie.** Adresowo: lista `https://adresowo.pl/mieszkania/warszawa/` (+ `_l{n}`) bez
   filtrów — filtry są renderowane przez `/offer-list/ajax/`, zabronione w `robots.txt`; 21 stron
   (40 + 20 × 120 pozycji) daje 2432 z 3261 ofert licznika (75 %). Oferty.net: wyszukiwanie z
   filtrami profilu 2 dostępnymi w formularzu (cena ≤ 900 tys., 25–70 m²) i „dodane w ciągu
   7 dni”, sortowanie wg daty — 510 z 537 (95 %). Najem: 4 strony na portal.
2. **Daty.** Oferty.net: „dodano: dd-mm-rrrr / dziś / wczoraj” na liście. Adresowo: data tylko na
   stronie ogłoszenia, względna („dzisiaj”, „wczoraj”, „przedwczoraj”, „N dni temu”, dalej
   tylko „ponad tydzień/miesiąc temu”). Numery ogłoszeń rosną w czasie (~1200 dziennie w całym
   serwisie) → data pozostałych ofert z interpolacji/ekstrapolacji numeru między 5 punktami
   (`date_source = id`, w `kontrola.md` oznaczona `~`). Punkty „ponad tydzień temu” są zgodne
   z ekstrapolacją.
3. **Kryteria i okno** (profile z `config.yaml`): profil 1 — Mokotów/Wola/Ochota, ≤ 900 tys.,
   ≤ 18 tys./m², 35–70 m², 2–3 pokoje, dodane 2026-12-02…12-15; profil 2 — cała Warszawa,
   ≤ 900 tys., 5–18 tys./m², 25–70 m², 1–4 pokoje, dodane 2026-12-14…12-15. Skany bazy:
   2026-12-15 i 12-16 (ostatni 12-16 po południu, dlatego 12-16 poza oknem); dzień zapasu na
   różnicę dat między portalami. „Surowy” wskaźnik = kryteria bez okna.
4. **Dopasowanie** (`classify`): `realestate.services.merge.compare` (DATA-07) na kopii
   konfiguracji z `merge.require_contact = false`; nieruchomości z bazy (`merged_into_id IS NULL`,
   aktywne i nieaktywne) przez `merge._facts`. Bez współrzędnych (Adresowo podaje je tylko
   w ogłoszeniu i są przybliżone; Oferty.net — tylko w ogłoszeniu), więc położenie = dzielnica
   lub ulica.
   - `duplikat`: `compare` przechodzi i zgodna ulica (ulica może wtedy zastąpić etykietę
     dzielnicy — ulice graniczne, osiedla) albo — bez ulicy — cena co do 0,5 %, metraż co do
     0,1 m², zgodne pokoje i piętro;
   - `prawdopodobny duplikat`: `compare` przechodzi bez ulicy po jednej stronie albo luźno: ta
     sama ulica, metraż ±1,5 m², cena ±8 %, zgodne pokoje (różne piętro zaznaczone „różne!”);
   - `unikalna`: brak kandydata. Inna ulica wyklucza kandydata.
   - Adresowo podaje metraż w pełnych m² → tolerancja metrażu 1 m² zamiast 0,5.
   - Osiedla → dzielnice: słownik w skrypcie + dzielnica z adresu ogłoszenia (`...-warszawa-bielany-...`).
5. **Weryfikacja „unikalnych” na Otodom** (`verify`): wyszukiwanie w dzielnicy bez filtra wieku,
   metraż ±1 m², cena ±3 %, pokoje; trafienie z inną ulicą odrzucane; `[ulica niepotwierdzona]` =
   Otodom bez ulicy (słabsze trafienie). Próba stratyfikowana (ziarno 20261216): do 15 unikalnych
   w oknie, 10 w kryteriach poza oknem, wszystkie unikalne wstępne okazje w oknie, 5 poza oknem.
   **Przerwane po 21 zapytaniach (AWS WAF)** — zweryfikowano 17 ofert Adresowo (3 w oknie,
   14 poza), 0 Oferty.net. Po samokontroli klasyfikacja się zmieniła, więc próbą weryfikacji są
   zapisane wyniki ofert nadal `unikalna` (wylosowane wcześniej tym samym ziarnem).
6. **Wstępna okazja** (bez LLM i RCN): rabat ceny/m² ≥ `opportunity.discount_threshold_pct`
   (10 %) wobec mediany `recalc.offer_groups` z bazy (dzielnica, rynek; nieznany → wtórny),
   próba ≥ `opportunity.min_offer_samples`. Przybliżony ROI: `calc.compute` z medianą najmu
   z bazy w tej samej dzielnicy (`rental_match` — metraż ±20 %, pokoje ±1) — tylko informacja.
7. **Najem**: duplikat oferty z tabeli `rental` (metraż ±0,5 m², najem ±3 %, pokoje, ulica lub
   dzielnica).
8. `measure` jest deterministyczny (dwa przebiegi — identyczne pliki).

## Wyniki (summary.json)

### Sprzedaż

| | Adresowo | Oferty.net |
|---|---|---|
| licznik portalu / pobrane | 3261 / 2432 (75 %) | 537 (7 dni, filtry) / 510 (95 %) |
| prywatne / biura / deweloperzy | 1345 / 1087 / — | 10 / 303 / 197 |
| w kryteriach / w oknie | 851 / 30 | 340 / 200 |
| okno: duplikat / prawdop. / unikalna | 16 / 6 / 8 → **26,7 %** [14,2–44,4] | 93 / 6 / 101 → **50,5 %** [43,6–57,4] |
| okno, prywatne | 3/14 = 21,4 % | 2/3 |
| okno, biura | 5/16 = 31,2 % | 25/120 = 20,8 % [14,5–28,9] |
| okno, deweloperzy | — | 74/77 (72 to jedna inwestycja, ul. M. Ćwiklińskiej 19, Białołęka, dodana 12-14) |
| okno bez tej inwestycji | — | 29/128 = 22,7 % |
| kryteria (bez okna): unikalna | 671/851 = 78,8 % | 212/340 = 62,4 % (bez inwestycji 140/268 = 52 %) |
| weryfikacja Otodom: w oknie | 2 z 3 na Otodom | — (blokada) |
| weryfikacja Otodom: poza oknem | 9 z 14 na Otodom (5 z tą samą ulicą) | — |
| razem fałszywie unikalne | 11/17 = 65 % (ściśle, z ulicą: 7/17 = 41 %) | — |
| unikalne wstępne okazje w oknie | 1 (4394892, Fundamentowa — niezweryfikowana; ta sama oferta jest na Oferty.net) | 4 (niezweryfikowane) |
| unikalne wstępne okazje w kryteriach | 99; z 6 sprawdzonych 4 na Otodom | 9 |

Daty dodania oferty na Otodom dla fałszywie unikalnych z okna Adresowo: 2026-11-27 i 12-02
(na Adresowo 12-14) — ta sama oferta trafia na Adresowo później i wtedy wygląda na „nową”.

### Najem

| | Adresowo | Oferty.net |
|---|---|---|
| licznik / pobrane (4 strony) | 1778 / 402 | 352 (7 dni) / 76 |
| duplikat / prawdop. / unikalna | 170 / 40 / 192 (48 %) | 36 / 8 / 32 (42 %) |

Unikalność najmu niezweryfikowana na Otodom; baza ma 3808 ofert Otodom + 726 OLX.

## Samokontrola (po ~10 na klasę i portal)

| Klasa | Adresowo | Oferty.net |
|---|---|---|
| `duplikat` | 10 stron ogłoszeń: 8 zgodne piętro (odległość 0–120 m; 1 przypadek 440 m — współrzędne Adresowo przybliżone), 2 z innym piętrem (Okopowa 5/2, Księcia Janusza 2/9; opis w bazie potwierdza piętro z bazy) → przeniesione do `prawdopodobny` | 10 przeglądniętych: ta sama cena co do złotówki, metraż, pokoje i piętro → 10/10 poprawne |
| `unikalna` (brakujące duplikaty z bazy) | 10 losowych: 0 nieruchomości z tą samą ulicą i metrażem ±3 m² | 10 losowych: 1 pominięty duplikat (Al. Jerozolimskie — inna etykieta dzielnicy w bazie) → poprawiona reguła (ulica zastępuje dzielnicę) |
| `unikalna` (wobec Otodom) | 11/17 jest na Otodom (starsze niż okno bazy lub poza profilem) | niezweryfikowane |
| `prawdopodobny duplikat` | 10 przeglądniętych: ~7–8 to ten sam lokal (zaokrąglony metraż, ta sama cena), 2–3 niepewne | 10 przeglądniętych: ~2 ten sam lokal, ~8 inne lokale tej samej inwestycji (różne piętro) |

Szacowane błędy: `duplikat` ≤ 10 % (Adresowo po poprawce piętra ~0/8, Oferty.net 0/10);
`unikalna` wobec bazy ≤ 10 %; `prawdopodobny` — Adresowo w większości duplikaty, Oferty.net
w większości nie. Główne źródło błędu wskaźnika nie leży w dopasowaniu, tylko w oknie czasowym
bazy (oferty istnieją na Otodom, ale baza ich nie widziała).

## Ograniczenia

- Okno Adresowo to tylko 30 ofert (portal ma ~20 nowych ofert dziennie w całej Warszawie,
  a okno profilu 2 to dwa dni) — przedziały ufności szerokie.
- Weryfikacja na Otodom: 17 ofert Adresowo, 0 Oferty.net (blokada). Dla Oferty.net korekta
  tylko zastępcza (odsetek z Adresowo).
- Daty Adresowo szacowane z numeru ogłoszenia (±1 dzień w oknie, gorzej dla starszych).
- Rabat wobec mediany ofert z bazy — baza jest filtrowana profilami (≤ 18 tys./m²), mediana
  zaniżona; RCN pominięty; okazje „wstępne”.
- Konfiguracja użytkownika ma klucze `rental_match.radius_steps_m` i `step_min_samples`
  nieznane tej gałęzi — pominięte przy wczytaniu (wpływ tylko na ROI orientacyjny).
