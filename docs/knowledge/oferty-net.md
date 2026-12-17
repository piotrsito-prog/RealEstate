---
type: concept
title: Oferty.net — dane i zachowanie portalu
updated: 2026-12-17
sources: [../sources/portal-coverage-2026-12/README.md, ../sources/e33-recon-2026-12-17.md]
---

# Oferty.net

Portal Grupy **Morizon-Gratka** (informacja RODO na stronie); agregator ofert biur
(eksport z systemów CRM), deweloperów i nielicznych ogłoszeń bezpośrednich. Obrazki
i kody ofert wskazują źródła: `NET-gratka-…`, kody CRM biur (`NET-1461-MS-DIGITAL`, `NET-f-…`),
ikona „Morizon.pl” przy części pozycji. Rozpoznanie 2026-12-16 (skrypt `scripts/portal_coverage.py`)
i 2026-12-17 (krok 0 E3.3, [źródło](../sources/e33-recon-2026-12-17.md)). Wtyczka:
`src/realestate/portals/oferty_net.py` (SCAN-13, E3.3). Ocena przydatności:
[portal-coverage.md](portal-coverage.md).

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

- `ps[owner][]` — wartości łączone przez **OR** (2026-12-17: 1 → 293, 1+4 → 299); 33 z 1 daje 13
  (podzbiór agencji) — wtyczka pomija 33. `exclude_owner: [developer]` → `owner` 1, 4, 128.
- Dzielnice (2026-12-17): `ps[location][text]=Warszawa, Mokotów` albo lista
  `ps[location][text_queue][]=Warszawa, Mokotów&…=Warszawa, Wola` (formularz używa `text_queue`);
  osiedla trafiają do swoich dzielnic. Brak filtra pokoi i ceny/m² — filtr lokalny.
- Przy sortowaniu wg daty najpierw idą **wyróżnione** (`class="property highlight"`; 2026-12-17
  tylko strona 1: 12 sprzedaż, 6 najem), potem zwykłe od najnowszych (ID malejąco; data
  monotoniczna z dokładnością do dnia, godziny nie).
- Strona: **19** ofert + wiersz reklamy `tr.bb-list-slot`; `canonical` z numerem strony; ostatnia
  bez `rel="next"`. Licznik „Znaleziono **N** ofert” bywa o kilka większy od liczby wierszy
  (Warszawa, ≤ 900 tys., 25–70 m², 7 dni: 537 w 2026-12-16, 480 w 2026-12-17; całe miasto: 14 896).

## Dane — wiersz wyników (`tr#id_{ID}.property`)

| Pole | Skąd |
|---|---|
| ID | `id_1543509436` (liczba), adres `…/mieszkanie-na-sprzedaz-{ulica}-warszawa-{dzielnica}-{m2}m2-{pokoje}-{cena}-pln-{xx},{ID}` |
| dzielnica / osiedle | `td.cell_location a` („Warszawa, Służewiec”) |
| typ | sufiks adresu: `-ba,ID` biuro, `-fb,ID` bezpośrednia, `-bd,ID` deweloper; ikona `title`: „Oferta bezpośrednia”, „Oferta z rynku pierwotnego”; „Oferta na wyłączność”, „Nowość” |
| data | `dodano: dd-mm-rrrr` / `dziś o GG:MM` / `wczoraj …` — czas Warszawy; = „Data dodania” na stronie ogłoszenia (import do Oferty.net — zob. niżej) |
| ulica | `td.cell_street` (bez „ul.” lub z numerem) |
| pokoje, metraż, piętro, cena, cena/m² | `cell_rooms`, `cell_area` („63,4 m²”), `cell_floor` (liczba / parter), `cell_price`, `cell_price_m2` |
| kod źródła | koniec `alt` miniatury: `NET-gratka-<id>` (tylko prywatne), numer CRM biura (`NET-102`, `NET-OMS56148`), `NET-f-<id>` (deweloperzy) |
| konto biura | adres miniatury (base64 w ścieżce `…/thumbnail/<b64>/80/60/4/thumbnail.jpg`) → `media.domy.pl/img/zdjecia/<konto>/…/<konto>_ms_<numer>_1.jpg`; deweloperzy `/img/deweloperzy/<ID inwestycji>_…` |
| dzielnica | `alt` miniatury: „Mieszkanie na sprzedaż - Miła Muranów, Wola, Warszawa, 44 m², …” (dzielnica wprost); `cell_location` podaje osiedle; adres ogłoszenia bywa inny (Muranów → `srodmiescie`) |

## Dane — strona ogłoszenia

- Pola `div.param dl` (`dt`/`dd`): „Piętro” (parter), „Liczba pięter”, „Rok budowy”, „Stan
  nieruchomości” (dowolny tekst biura: „nowo wybudowany”, „DO REMONTU”, „BARDZO WYSOKI STANDARD”),
  „Ogrzewanie” („CO miejskie”, „C.O. Z SIECI MIEJSKIEJ”), „Rynek pierwotny: Tak/Nie”, „Czynsz dla
  adm.” (rzadko), „Deweloper”, „Inwestycja” (link `/inwestycja/…,<ID>`), „Dostępne od”.
- `div.baseParam`: „Data dodania”, „Data aktualizacji”, „Numer oferty” (`NET-…`), „Link do oferty”.
  Deweloperzy — bez daty dodania.
- Opis `#description`; nagłówek `div.header` (`h1` „Warszawa, Mokotów” / „Inwestycja, Warszawa,
  Mokotów, ul. Antoniewska 6” / „mazowieckie, Warszawa, Mokotów, Sielce, Czerniakowska”; `h3`
  „Cena: …”).
- Karta oferenta: `span.propertyCompanyName` (biuro, inwestycja), `span.propertyName` (osoba),
  telefony `span.visible-contact` wprost w HTML (rozdzielone `<br>`; także oferty prywatne).
- Mapa `#property-map`: `data-lat`, `data-lng`, `data-zoom`, **`data-prc`**: 0 — punkt dokładny
  (zoom 15–16, także biuro bez ulicy); 3 — środek dzielnicy (zoom 12); −1 — prywatne z Gratki
  (zoom 11; punkt ~500 m od ulicy albo środek miasta); 2 — zoom 13 (spotkane na żywo 2026-12-17,
  [e33-check](../sources/e33-check-2026-12-17.md)); bywa brak mapy. Wtyczka przyjmuje tylko 0.
- `new Advert('<ID>', 'mieszkania', 'agencja|deweloper|dodane')` — typ oferenta. Brak linku do Otodom.

## Jakość próbki (510 ofert sprzedaży, 7 dni)

Dzielnica 99 %, ulica 87 %, piętro 100 %, data 100 % (z listy), typ ogłoszeniodawcy 100 %;
biura 303, deweloperzy 197 (72 lokale jednej inwestycji dodane jednego dnia), bezpośrednie 10.

## Semantyka „dodano” (2026-12-17)

ID Oferty.net rośnie z datą dodania. U ofert z Gratki numery Gratki nie idą w kolejności dat
(50003080 dodano 16.12, 50036962 już 15.12) — „dodano” to **data importu do Oferty.net**, nie
pierwszej publikacji. Dla biur (eksport CRM) nierozstrzygnięte: porównanie z Otodom tylko ręczne
(blokada WAF). Skutek: oferty biur mogą wyglądać na nowe; ponowny eksport pod nowym ID łapie
klucz źródła (`domy:<konto>:<numer>`, DATA-14) jako D2.

## Inwestycje hurtowe (2026-12-17)

Deweloperzy 181 z 480 ofert w 7 dniach (38 %); jedna inwestycja dodała 30+ lokali w ciągu minuty.
Profil może je pominąć: `exclude_owner: [developer]` (filtr w adresie).

## Do ustalenia

- Czy biura eksportują pod nowym ID przy aktualizacji (statystyki D2 po kilku skanach).
- Czy Gratka/Morizon (E3.5, E3.6) mają te same numery CRM biur — wtedy `domy:<konto>:<numer>`
  łączy kopie między portalami.
- Wartość `data-prc` 1 (nie wystąpiła) i dokładność 2 (jedna próbka).
