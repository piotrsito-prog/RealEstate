---
type: concept
title: Oferty.net — dane i zachowanie portalu
updated: 2026-12-16
sources: [../sources/portal-coverage-2026-12/README.md]
---

# Oferty.net

Portal Grupy **Morizon-Gratka** (informacja RODO na stronie); agregator ofert biur
(eksport z systemów CRM), deweloperów i nielicznych ogłoszeń bezpośrednich. Obrazki
i kody ofert wskazują źródła: `NET-gratka-…`, kody CRM biur (`NET-1461-MS-DIGITAL`, `NET-f-…`),
ikona „Morizon.pl” przy części pozycji. Rozpoznanie 2026-12-16 (bez wtyczki w `src/`,
skrypt `scripts/portal_coverage.py`). Ocena przydatności: [portal-coverage.md](portal-coverage.md).

## Dostęp (2026-12-16)

- Zwykły GET (httpx, opóźnienia 2–5 s) → **HTTP 200**, HTML (tabela, jQuery); 40 zapytań
  bez blokady i bez wyzwania. Playwright niepotrzebny.
- `robots.txt`: wyniki i ogłoszenia dozwolone; zabronione m.in. `/eksport`, `/kontakt/`,
  `/kontakt-z-oferentem/`, `/podbicie/`, `/requirementAdd/`.

## Wyszukiwanie

`https://www.oferty.net/mieszkania/szukaj?ps[location][type]=1&ps[location][text]=Warszawa&ps[type]=1&ps[transaction]=1&…`

| Parametr | Z profilu | Uwagi |
|---|---|---|
| `ps[transaction]` | `transaction` | 1 sprzedaż, 2 najem, 4 zamiana |
| `ps[price_from]`, `ps[price_to]` | `price_min/max` | |
| `ps[living_area_from]`, `ps[living_area_to]` | `area_min/max` | |
| `ps[date_filter]` | `max_age_days` | `added_at_1/7/30/90/180/360` („dodane w ciągu …”) |
| `ps[owner][]` | | 1 agencje, 33 agencje bez prowizji, 4 bezpośrednie, 2 deweloperzy, 128 gminy |
| `ps[sort_order]` | | `added_at_desc` (daty ↓), `price_m2_asc`, `living_area_asc` …; domyślnie `rank_asc` |
| `page` | | 20 pozycji na stronę; link `rel="next"` |

- Brak filtra liczby pokoi i ceny za m² w formularzu — filtr lokalny. Dzielnica: tekst lokalizacji
  (nie sprawdzono).
- Przy sortowaniu wg daty najpierw idą **wyróżnione** (`class="property highlight"`, kilka
  stron), potem zwykłe od najnowszych.
- Licznik: „Znaleziono **N** ofert” (Warszawa, ≤ 900 tys., 25–70 m², 7 dni: 537; bez filtra
  daty 30 dni: 1979; całe miasto bez filtrów: 14 896).

## Dane — wiersz wyników (`tr#id_{ID}.property`)

| Pole | Skąd |
|---|---|
| ID | `id_1543509436` (liczba), adres `…/mieszkanie-na-sprzedaz-{ulica}-warszawa-{dzielnica}-{m2}m2-{pokoje}-{cena}-pln-{xx},{ID}` |
| dzielnica / osiedle | `td.cell_location a` („Warszawa, Służewiec”) |
| typ | ikona `title`: „Oferta bezpośrednia”, „Oferta z rynku pierwotnego”; brak ikony = biuro; „Oferta na wyłączność”, „Nowość” |
| data | `dodano: dd-mm-rrrr` / `dziś o GG:MM` / `wczoraj …` (data dodania lub ponownego eksportu z CRM — nie sprawdzono) |
| ulica | `td.cell_street` (bez „ul.” lub z numerem) |
| pokoje, metraż, piętro, cena, cena/m² | `cell_rooms`, `cell_area` („63,4 m²”), `cell_floor` (liczba / parter), `cell_price`, `cell_price_m2` |
| kod źródła | `alt` obrazka: „…, NET-gratka-48674789” |

## Dane — strona ogłoszenia

Strukturalne pola („Piętro: parter”, „Rok budowy”, „Stan nieruchomości”, „Forma własności”,
„Czynsz dla adm.”, „Ogrzewanie”, „Rynek pierwotny: Tak/Nie”, „Deweloper”, „Inwestycja”),
pełny opis, współrzędne w atrybutach `lat="…" lng="…"` (dokładność wg ikony: powiat /
dzielnica / ulica / numer domu). Brak linku do Otodom.

## Jakość próbki (510 ofert sprzedaży, 7 dni)

Dzielnica 99 %, ulica 87 %, piętro 100 %, data 100 % (z listy), typ ogłoszeniodawcy 100 %;
biura 303, deweloperzy 197 (72 lokale jednej inwestycji dodane jednego dnia), bezpośrednie 10.

## Do ustalenia

- Czy „dodano” to data pierwszej publikacji, czy ostatniego eksportu z CRM.
- Weryfikacja unikalności na Otodom — przerwana blokadą Otodom (README źródła).
- Filtr dzielnicy (`ps[location][text]`) i numer ID źródła (`NET-gratka-…`) jako klucz scalania
  z Gratka/Morizon (E3.6/E3.7).
