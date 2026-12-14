---
type: source
title: Otodom — zapisane strony (fixtures) i skan próbny 2026-12-14
date: 2026-12-14
method: scripts/capture_fixture.py (httpx), skan na żywo `realestate scan` w katalogu tymczasowym
---

# Otodom — fixtures i skan próbny (2026-12-14)

## Fixtures (`tests/fixtures/otodom/`)

Zapisane skryptem `uv run python scripts/capture_fixture.py URL NAZWA [--items N]`. Plik zawiera tylko `<script id="__NEXT_DATA__">` — przycięty: bez zdjęć, linków i SEO; nazwiska osób kontaktowych zastąpione „Jan Testowy”.

| Plik | Źródło | Zawartość |
|---|---|---|
| `search_mokotow.html` | `/pl/wyniki/sprzedaz/mieszkanie/mazowieckie/warszawa/warszawa/warszawa/mokotow?limit=36&priceMax=900000&areaMin=35&areaMax=70&roomsNumber=[TWO,THREE]&daysSinceCreated=14&by=LATEST&direction=DESC&page=1` | 8 pierwszych pozycji, `pagination` (183 wyniki, 6 stron) |
| `ad_4Epep.html` | `/pl/oferta/2-pokoje-na-mokotowie-gotowe-do-wprowadzenia-ID4Epep` | `ad` — biuro, rynek wtórny, 42 m², 2 pokoje, 2/10 piętro, 1968 r., czynsz 1100 zł |

Odświeżenie po zmianie struktury portalu: ponownie uruchomić skrypt i poprawić oczekiwane wartości w `tests/test_otodom.py`.

## Skan próbny

Profil: Mokotów, do 900 000 zł, do 18 000 zł/m², 35–70 m², 2–3 pokoje, do 14 dni, `max_pages: 1`, `max_details_per_run: 10`.

| Przebieg | Strony | Nowe | Zaktualizowane | Szczegóły | W kolejce | Błędy |
|---|---|---|---|---|---|---|
| 1 | 1 | 37 | 0 | 10 | 27 | 0 |
| 2 | 1 | 0 | 37 | 10 | 17 | 0 |

Baza po 1. przebiegu: ceny 549–899 tys. zł, maks. 17 974 zł/m², metraż 35–61,5 m², 2–3 pokoje, wszystkie w Mokotowie; 10/10 z opisem, współrzędnymi, liczbą pięter i agentem; 8/10 z rokiem budowy; czynsz w 25/37 (z wyników); rynki: wtórny i pierwotny.

Playwright (bezgłowo, 1 ogłoszenie): HTTP 200, `__NEXT_DATA__` obecne, baner OneTrust zaakceptowany.
