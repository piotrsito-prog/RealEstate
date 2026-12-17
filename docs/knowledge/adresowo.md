---
type: concept
title: Adresowo.pl — dane i zachowanie portalu
updated: 2026-12-16
sources: [../sources/portal-coverage-2026-12/README.md]
---

# Adresowo.pl

Portal „bez pośredników” (Adresowo Sp. z o.o., Gdynia); w praktyce także biura („przez agenta”).
Rozpoznanie 2026-12-16 w analizie pokrycia (bez wtyczki w `src/`, skrypt
`scripts/portal_coverage.py`). Ocena przydatności: [portal-coverage.md](portal-coverage.md).

## Dostęp (2026-12-16)

- Zwykły GET (httpx, nagłówki przeglądarki, opóźnienia 2–5 s) → **HTTP 200**, HTML renderowany
  po stronie serwera; 58 zapytań bez blokady i bez wyzwania. Playwright niepotrzebny.
- Każda strona ma ukryty `<div class="g-recaptcha">` (formularze kontaktu) — `detect_block` bez
  znacznika danych uzna stronę za CAPTCHA; podawać `expect` (`data-offer-card` dla wyników,
  `GeoCoordinates` dla ogłoszenia).
- `robots.txt`: `Allow: /`, zabronione m.in. `/offer-list/ajax/` (renderowanie filtrów, mapa
  wyników), `/o/id/`, `/o/ajax/`, `/r/`, `/l/`, `/e/`. **Filtry ceny/metrażu są dostępne tylko
  przez zabroniony ajax** — skan musi czytać pełną listę miasta (lub dzielnicy) i filtrować
  lokalnie.
- Baner cookies: CookieYes (nie przeszkadza przy HTTP).

## Wyszukiwanie

| Adres | Znaczenie |
|---|---|
| `https://adresowo.pl/mieszkania/warszawa/` | sprzedaż, Warszawa (licznik `re.totalOffers` w skrypcie strony: 3261) |
| `…/mieszkania/warszawa/_l{n}` | strona n (strona 1: 40 pozycji, dalej 120) |
| `…/mieszkania/warszawa/{dzielnica-xx}/` | dzielnica (np. `mokotow-u/`, `wola-yq/`, `ochota-8/` — sufiks z kodu, brać z linków strony) |
| `…/mieszkania/warszawa/fp{1..6}` | liczba pokoi (6 = 6 i więcej); `fno` — nowe (rynek pierwotny) |
| `https://adresowo.pl/mieszkania-wynajem/warszawa/` | najem (licznik 1778) |

- **Stronicowanie kończy się na stronie 21** (40 + 20 × 120 = 2440 pozycji); strony dalsze
  zwracają stronę 1 (bez błędu) — koniec poznać po braku linku `pagination-next` lub po
  powtórzeniu ID. 2432 unikalne ID z 3261 licznika (75 %) — reszta niedostępna w tej liście
  (podział na dzielnice/pokoje mógłby ją pokryć).
- Kolejność: mieszanka nowych i odświeżonych (stare ID na pierwszych stronach) — nie ściśle wg daty.
- Brak sortowania i filtra daty w URL (poza ajaxem).

## Dane — karta wyników (`div[data-offer-card][data-id]`)

| Pole | Skąd |
|---|---|
| ID | `data-id` (liczba, rośnie w czasie — ~1200 dziennie w całym serwisie) |
| adres ogłoszenia | `a[href^="/o/"]` → `/o/mieszkanie-warszawa-{dzielnica}-ul-{ulica}-{n}-pokojowe-{kod}` |
| cena, metraż, pokoje | trzy `<p>`: „770 000 zł”, „51 m²” (**pełne m², zaokrąglone**), „3 pok.” |
| lokalizacja | `h2` → „Warszawa Rembertów” (dzielnica lub osiedle, np. Chrzanów, Tarchomin) + „ul. Kadrowa” (często bez numeru) |
| typ ogłoszeniodawcy | „bez pośredników” (prywatne) / „przez agenta” (biuro) |
| skrót opisu | `<p>` (ok. 300 znaków) |

Brak w karcie: daty, piętra, współrzędnych, rynku, telefonu.

## Dane — strona ogłoszenia (`/o/…`)

- JSON-LD `Offer` (cena) i `Place`: `streetAddress` („ul. Nowolipki, Warszawa Śródmieście”),
  `geo{latitude, longitude}` — **przybliżone** (w samokontroli 0–440 m od budynku z bazy),
  `name` („… - 2 pokoje - 49 m² - 4 piętro” / „- parter”), `description` (pełny opis).
- „Oferta dodana dzisiaj / wczoraj / przedwczoraj / N dni temu / ponad tydzień temu / ponad
  miesiąc temu [i zaktualizowana …]” — data **względna**, dokładna tylko do 7 dni.
- „Ogłoszenie biura nieruchomości” + nazwa biura; telefon za „Pokaż numer” (w treści opisu
  numery zamaskowane „[numer]”).
- Brak linku do Otodom/innych portali.

## Jakość próbki (2432 oferty sprzedaży)

Dzielnica 99 % (osiedla mapowane na dzielnice; 29 tylko „Warszawa” + ulica), ulica 95 %,
cena 98 %, metraż i pokoje 100 %; piętro i współrzędne — tylko ze strony ogłoszenia.

## Do ustalenia

- Czy listy dzielnic (`/mieszkania/warszawa/{dzielnica-xx}/`) pokrywają oferty poza
  21 stronami listy miasta.
- Czy „ponad tydzień temu” da się zawęzić (np. z mapy witryny) — dziś data starszych ofert
  tylko z numeru ID.
- Czy telefon („Pokaż numer”) wymaga reCAPTCHA (ukryty `g-recaptcha` sugeruje, że tak — wtedy
  decyzja 0010: numer tylko z opisu/ręcznie).
