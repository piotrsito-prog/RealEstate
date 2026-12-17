---
type: concept
title: Adresowo.pl — dane i zachowanie portalu
updated: 2026-12-17
sources: [../sources/portal-coverage-2026-12/README.md, ../sources/e32-check-2026-12-17.md]
---

# Adresowo.pl

Portal „bez pośredników” (Adresowo Sp. z o.o., Gdynia); w praktyce także biura („przez agenta”).
Rozpoznanie 2026-12-16 w analizie pokrycia (`scripts/portal_coverage.py`), uzupełnione
2026-12-17 (krok 0 planu E3.2, 14 zapytań). Wtyczka: `src/realestate/portals/adresowo.py`
(SCAN-12). Ocena przydatności: [portal-coverage.md](portal-coverage.md).

## Dostęp (2026-12-16/17)

- Zwykły GET (httpx, nagłówki przeglądarki, opóźnienia 2–5 s) → **HTTP 200**, HTML renderowany
  po stronie serwera; 72 zapytania łącznie bez blokady i bez wyzwania. Playwright niepotrzebny.
- Każda strona ma ukryty `<div class="g-recaptcha">` (formularze kontaktu) — `detect_block` bez
  znacznika danych uzna stronę za CAPTCHA. Wtyczka: `page_marker = "data-offer-card"`,
  `detail_marker = "GeoCoordinates"`. Strona ogłoszenia też zawiera karty (podobne oferty),
  więc `data-offer-card` nie odróżnia jej od listy.
- `robots.txt`: `Allow: /`, zabronione m.in. `/offer-list/ajax/` (renderowanie filtrów, mapa
  wyników), `/o/id/`, `/o/ajax/`, `/r/`, `/l/`, `/e/`. **Filtry ceny/metrażu są dostępne tylko
  przez zabroniony ajax** — skan czyta listy dzielnic i filtruje lokalnie.
- Baner cookies: CookieYes (nie przeszkadza przy HTTP).

## Wyszukiwanie

| Adres | Znaczenie |
|---|---|
| `https://adresowo.pl/mieszkania/warszawa/` | sprzedaż, Warszawa (licznik `re.totalOffers`: 3228, 2026-12-17) |
| `…/mieszkania/warszawa/_l{n}` | strona n (strona 1: 40 pozycji, dalej 120) |
| `…/mieszkania/warszawa/{dzielnica-xx}/` | dzielnica; obejmuje osiedla (Mokotów: Siekierki, Stegny; Ochota: Rakowiec, Szczęśliwice) |
| `…/{dzielnica-xx}/fp{1..6}`, `…/fp2_l2` | pokoje w dzielnicy (tylko jedna wartość, bez zakresu; 6 = 6+); strona bez ukośnika |
| `…/{dzielnica-xx}/fno` | rynek pierwotny w dzielnicy (Mokotów: 26) |
| `https://adresowo.pl/mieszkania-wynajem/warszawa/` | najem (licznik 1779 → 16 stron) |

Slugi 18 dzielnic (z linków strony, 2026-12-17): `bemowo-g`, `bialoleka-U`, `bielany-5`,
`mokotow-u`, `ochota-8`, `praga-polnoc`, `praga-poludnie`, `rembertow-D`, `srodmiescie-U`,
`targowek`, `ursus`, `ursynow-Q`, `wawer`, `wesola-I`, `wilanow-K`, `wlochy-W`, `wola-yq`,
`zoliborz`. Obok linki osiedli (`kabaty/`, `tarchomin/`, `goclaw-m/`, `praga-0/`…).

Liczniki dzielnic profilu (2026-12-17): Mokotów 306 (4 strony), Wola 234 (3), Ochota 111 (2).

- **Stronicowanie kończy się na stronie 21** (40 + 20 × 120 = 2440 pozycji). Ostatnia strona nie
  ma `a[data-track="pagination-next"]`; `<link rel="canonical">` zawiera `_l{n}`. Strona poza
  zakresem zwraca **stronę 1** z `canonical` bez `_l` — wtyczka czyta numer strony z `canonical`,
  a usługa skanu kończy listę przy powtórzeniu ID.
- Lista miasta (3228) przekracza 2440 — sprzedaż bez dzielnic czytana po 18 listach dzielnic.
- Kolejność: mieszanka nowych i odświeżonych (stare ID na pierwszych stronach) — nie wg daty.
- Brak sortowania i filtra daty w URL (poza ajaxem). Odznaka „Nowe” na karcie = ID z ostatnich
  ok. 1,5 doby (zgodna z progiem ID) — nieużywana.

## Dane — karta wyników (`div[data-offer-card][data-id]`)

| Pole | Skąd |
|---|---|
| ID | `data-id` (liczba, rośnie w czasie — ok. 1500 dziennie w całym serwisie, 2026-12) |
| adres ogłoszenia | `a[href^="/o/"]` → `/o/mieszkanie-warszawa-{osiedle}-ul-{ulica}-{n}-pokojowe-{kod}` (bez numeru ID) |
| cena, metraż, pokoje | trzy `<p>`: „770 000 zł”, „51 m²” (**pełne m², zaokrąglone**), „3 pok.”; cena bywa pusta |
| lokalizacja | `h2 a > span`: „Warszawa Rembertów” (dzielnica lub osiedle) + „ul. Kadrowa” (czasem z numerem) |
| typ ogłoszeniodawcy | „bez pośredników” (prywatne) / „przez agenta” (biuro) |
| tytuł | `img[alt]`: „Mieszkanie 3-pokojowe Warszawa Mokotów, ul. Antoniewska” |

Brak w karcie: daty, piętra, współrzędnych, rynku, telefonu. Sama „Warszawa” (ok. 5 % kart) —
dzielnica z adresu ogłoszenia (`district_of_slug`), w próbie 277/278 kart z dzielnicą.

## Dane — strona ogłoszenia (`/o/…`)

- **Nagłówek `header#offer-navigation`**: cena („680 000 zł” / „5 000 zł / miesiąc” + „+ opłaty
  1000 zł”), **dokładny metraż** („38,3 m²”), pokoje, piętro („1 piętro” / „parter”), „winda”,
  rok budowy (para `span` „1959” + „rok budowy”).
- JSON-LD `Offer` (cena; **najem: `price` = 0**) i `Place`: `streetAddress` („ul. Nowolipki,
  Warszawa Śródmieście, mazowieckie”), `geo` — **przybliżone** (0–440 m od budynku; wtyczka:
  promień 600 m), `name` (metraż zaokrąglony, piętro), `description` (pełny opis).
- `li > div` z dwoma `span`: „Oferta [bezpośrednio od właściciela]” + „dodana dzisiaj / wczoraj /
  przedwczoraj / N dni temu / ponad tydzień temu / ponad miesiąc temu [i zaktualizowana …]”;
  najem: „Opłaty”, „Kaucja”.
- Biuro: link `a[href^="/biuro-nieruchomosci/firma/"]` („Estate Place”); „Ogłoszenie biura
  nieruchomości” / „Oferta bezpośrednio od właściciela”.
- Numer ID ogłoszenia nie występuje na stronie.
- Telefon: przycisk woła `re.revealContactPhone()` (zewnętrzny JS); formularze kontaktu chronione
  reCAPTCHA (`re.recaptcha.run`); oferta prywatna nie ma przycisku (rejestracja). Nie pobieramy
  (decyzja 0010); w opisach numery zamaskowane „[numer]”.

## Data dodania

Dokładna tylko do 7 dni („N dni temu”). Wtyczka zwraca `published_at` albo górną granicę
(`published_before`: 7 lub 30 dni). Przed szczegółami usługa skanu szacuje datę z ID
(`services/id_dates.py`): interpolacja po ogłoszeniach z datą dokładną, a bez nich — skala
zapasowa wtyczki (4 398 002 = 2026-12-17, 1500 ID/dobę). Pomiar 2026-12-17: 4 394 840
„przedwczoraj”, 4 398 002 „dzisiaj” → ok. 1580 ID/dobę.

## Jakość próbki (2432 oferty sprzedaży, 2026-12-16)

Dzielnica 99 %, ulica 95 %, cena 98 %, metraż i pokoje 100 %; piętro i współrzędne — tylko ze
strony ogłoszenia.

## Weryfikacja wtyczki (2026-12-17)

Skan profilu Ochota (≤ 900 tys., ≤ 18 tys./m², 25–75 m², 14 dni) na kopii bazy: 2 strony,
111 pozycji, 109 odrzuconych filtrem lokalnym (wiek z szacunku ID), 2 nowe ze szczegółami
(metraż 38,3 i 50,5 m²). Bez szacunku daty (pierwsza wersja) do bazy weszło 27 ofert, w tym
sprzed ponad roku — stąd skala zapasowa. [Szczegóły](../sources/e32-check-2026-12-17.md).

## Do ustalenia

- Czy listy 18 dzielnic łącznie pokrywają licznik miasta (3228) — nie mierzone.
- Tempo ID w dłuższym okresie (skala zapasowa traci znaczenie po pierwszych skanach).
